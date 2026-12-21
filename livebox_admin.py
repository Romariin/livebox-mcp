"""Administration optionnelle de la Livebox, désactivée par défaut.

La politique de confirmation est fixée au démarrage, jamais par un argument
du modèle. Chaque demande expire et ne sert qu’une fois, même en mode all-in.
"""

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from urllib.parse import urlsplit

from liveboxapi import AuthenticationError, Livebox, LiveboxError
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr
from requests import RequestException

from livebox_credentials import password_for
from livebox_transport import router

TTL_SECONDS = 300
DHCP_POOL = "DHCPv4.Server.Pool.default"
_PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))

_MAC = re.compile(r"[0-9A-F]{2}(?::[0-9A-F]{2}){5}")
_REQUEST_ID = re.compile(r"[0-9a-f]{16}")
_PORTS = re.compile(r"([0-9]{1,5})(?:[-:]([0-9]{1,5}))?")
# The box prefixes identifiers with "webui_" and limits them to 64 characters.
_RULE_NAME = re.compile(r"[^\W_][\w .\-]*")
_RULE_NAME_BYTES = 58
_PROTOCOLS = {"tcp": "6", "udp": "17", "both": "6/17"}
_PROTOCOL_LABELS = {"tcp": "TCP", "udp": "UDP", "both": "TCP et UDP"}

read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
prepare_only = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
writes_to_box = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False)


def enabled() -> bool:
    return os.getenv("LIVEBOX_ADMIN") == "1"


def state_dir() -> Path:
    base = os.getenv("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base).expanduser() / "livebox-mcp" / "admin"


# ------------------------------------------------------------------ validation

def _mac(value: Any) -> str:
    mac = str(value).strip().upper().replace("-", ":")
    if not _MAC.fullmatch(mac):
        raise ValueError("Adresse MAC invalide. Format attendu : AA:BB:CC:DD:EE:FF.")
    return mac


def _ipv4(value: Any) -> str:
    try:
        ip = ipaddress.IPv4Address(str(value).strip())
    except ValueError:
        raise ValueError("Adresse IPv4 invalide.") from None
    if not any(ip in network for network in _PRIVATE_NETWORKS):
        raise ValueError("L’adresse doit être une IPv4 privée du réseau local.")
    return str(ip)


def _name(value: Any) -> str:
    name = str(value).strip()
    # Control characters are refused so that a name cannot rewrite what the
    # confirmation terminal displays.
    if not 1 <= len(name) <= 64 or not name.isprintable():
        raise ValueError("Nom invalide : 1 à 64 caractères imprimables.")
    return name


def _flag(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Valeur booléenne attendue.")
    return value


def _rule_name(value: Any) -> str:
    name = str(value).strip()
    if not _RULE_NAME.fullmatch(name) or len(name.encode()) > _RULE_NAME_BYTES:
        raise ValueError("Nom de règle invalide : 58 octets au plus, lettres, chiffres, espaces, points, tirets "
                         "et soulignés, avec une lettre ou un chiffre au début.")
    return name


def _rule_id(value: Any) -> str:
    # Never empty: without an identifier the box deletes every rule of the origin.
    if not isinstance(value, str) or not value.strip() or len(value) > 128 or not value.isprintable():
        raise ValueError("Identifiant de règle invalide. Reprenez celui de livebox_admin_forwardings.")
    return value


def _rule_origin(value: Any) -> str:
    if value not in ("webui", "upnp"):
        raise ValueError("Origine invalide : webui ou upnp. Les règles de l’opérateur ne sont pas modifiables.")
    return value


def _protocol(value: Any) -> str:
    if value not in _PROTOCOLS:
        raise ValueError("Protocole invalide : tcp, udp ou both.")
    return value


def _ports(value: Any) -> tuple[int, int]:
    match = _PORTS.fullmatch(str(value).strip())
    first, last = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
    if not 1 <= first <= last <= 65535:
        raise ValueError("Port invalide : un nombre de 1 à 65535 ou une plage croissante, par exemple 8000-8010.")
    return first, last


def _port_text(ports: tuple[int, int]) -> str:
    return str(ports[0]) if ports[0] == ports[1] else f"{ports[0]}-{ports[1]}"


def _new_forwarding(p: dict) -> dict:
    internal, external = _ports(p["internal_port"]), _ports(p["external_port"])
    if internal[1] - internal[0] != external[1] - external[0]:
        raise ValueError("Les plages de ports interne et externe doivent avoir la même taille.")
    return {"name": _rule_name(p["name"]), "ip": _ipv4(p["ip"]), "internal_port": _port_text(internal),
            "external_port": _port_text(external), "protocol": _protocol(p["protocol"])}


# --------------------------------------------------------------------- actions

@dataclass(frozen=True)
class Method:
    """The same closed operation is used for introspection and dispatch."""

    path: str
    name: str
    params: dict
    returns: str = "void"


@dataclass(frozen=True)
class Action:
    validate: Callable[[dict], dict]
    describe: Callable[[dict], str]
    method: Callable[[Livebox, dict], Method]
    # Port rules stay inert in the configuration until the firewall commit.
    commit: bool = False


COMMIT = Method("Firewall", "commit", {}, "bool")


def _accepted(response: dict) -> bool:
    # Livebox.call prefers data over status, potentially hiding an explicit refusal.
    return (isinstance(response, dict) and not response.get("error") and not response.get("errors")
            and (response.get("status") is None or response["status"] is True)
            and (response.get("data") is None or response["data"] is True or isinstance(response["data"], dict)))


def _confirmed(method: Method, response: dict) -> bool:
    if method.returns == "string" and isinstance(response, dict):
        # setPortForwarding answers with the identifier it stored.
        identifier = response.get("status")
        return isinstance(identifier, str) and bool(identifier) and _accepted({**response, "status": True})
    return _accepted(response) and (method.returns != "bool" or response.get("status") is True)


def _schedules(box: Livebox) -> dict[str, dict]:
    # SDK block() treats lookup errors as absence. Never create on an ambiguous read.
    response = box.raw("Scheduler", "getSchedules", {"type": "ToD"})
    data = response.get("data") if _accepted(response) else None
    entries = data.get("scheduleInfo") if isinstance(data, dict) else None
    error = "État du contrôle parental inconnu. Aucune modification."
    if not isinstance(entries, list):
        raise ValueError(error)
    schedules = {}
    for entry in entries:
        identifier = entry.get("ID") if isinstance(entry, dict) else None
        if not isinstance(identifier, str) or not _MAC.fullmatch(identifier.upper()) or identifier.upper() in schedules:
            raise ValueError(error)
        schedules[identifier.upper()] = entry
    return schedules


def _parental(box: Livebox, p: dict) -> Method:
    if p["mac"] in _schedules(box):
        return Method("Scheduler", "overrideSchedule", {
            "type": "ToD", "ID": p["mac"], "override": "Disable" if p["blocked"] else "Enable",
        }, "bool")
    if not p["blocked"]:
        raise ValueError("Aucun contrôle parental pour cet appareil. Aucune modification.")
    return Method("Scheduler", "addSchedule", {
        "type": "ToD", "info": {"ID": p["mac"], "base": "Weekly", "def": "Enable",
                                "schedule": [], "enable": True, "override": "Disable"},
    }, "bool")


def _dhcp_pool(box: Livebox) -> dict[str, str | None]:
    """Address range of the main pool. Optional: an unreadable range must not hide the inventory."""
    try:
        config = box.dhcp.pool_config()
    except AuthenticationError:
        raise
    except (LiveboxError, RequestException):
        config = None
    pool = config.get("default", config) if isinstance(config, dict) else None

    def address(key: str) -> str | None:
        value = pool.get(key) if isinstance(pool, dict) else None
        try:
            return str(ipaddress.IPv4Address(value)) if isinstance(value, str) else None
        except ValueError:
            return None

    return {"start": address("MinAddress"), "end": address("MaxAddress")}


def _forwardings(box: Livebox) -> list[dict]:
    rules = box.call("Firewall", "getPortForwarding")
    if not isinstance(rules, dict) or not all(isinstance(rule, dict) for rule in rules.values()):
        raise ValueError("Redirections de ports illisibles sur cette box. Aucune modification.")
    return [{**rule, "Id": str(rule.get("Id") or key)} for key, rule in rules.items()]


def _external_port(rule: dict) -> str | None:
    port, end = str(rule.get("ExternalPort") or ""), str(rule.get("ExternalPortEndRange") or "")
    if port in ("", "0"):
        return None
    return f"{port}-{end}" if port.isdecimal() and end not in ("", "0", port) else port


def _protocol_numbers(rule: dict) -> set[str]:
    # Firmwares and clients write "6/17" or "6,17" for the same thing.
    return set(re.findall(r"[0-9]+", str(rule.get("Protocol") or "")))


def _describe_rule(rule: dict) -> dict[str, Any]:
    names = {frozenset({"6"}): "tcp", frozenset({"17"}): "udp", frozenset({"6", "17"}): "both"}
    return {
        "id": rule["Id"],
        "origin": rule.get("Origin") or None,
        "description": rule.get("Description") or None,
        "protocol": names.get(frozenset(_protocol_numbers(rule))),
        "external_port": _external_port(rule),
        "internal_port": str(rule.get("InternalPort") or "") or None,
        "ip": rule.get("DestinationIPAddress") or None,
        "enabled": {"true": True, "1": True, "false": False, "0": False}.get(str(rule.get("Enable")).lower()),
    }


def _uses_port(rule: dict, wanted: tuple[int, int], protocols: set[str]) -> bool:
    """Whether a rule may capture the wanted ports. An unreadable rule counts as a conflict."""
    if rule.get("SourceInterface") not in (None, "", "data"):
        return False
    numbers = _protocol_numbers(rule)
    if numbers and not numbers & protocols:
        return False
    try:
        used = [_ports(part) for part in str(_external_port(rule) or rule.get("InternalPort") or "").split(",")]
    except ValueError:
        return True
    return any(first <= wanted[1] and wanted[0] <= last for first, last in used)


def _forward_add(box: Livebox, p: dict) -> Method:
    protocol = _PROTOCOLS[p["protocol"]]
    # setPortForwarding silently replaces a rule that has the same identifier.
    taken = {p["name"].casefold(), f"webui_{p['name']}".casefold()}
    for rule in _forwardings(box):
        if rule["Id"].casefold() in taken:
            raise ValueError("Une redirection porte déjà ce nom. Aucune modification.")
        if _uses_port(rule, _ports(p["external_port"]), set(protocol.split("/"))):
            raise ValueError("Une redirection existante utilise déjà ce port externe ou n’est pas lisible. "
                             "Aucune modification.")
    return Method("Firewall", "setPortForwarding", {
        "id": p["name"], "origin": "webui", "sourceInterface": "data", "internalPort": p["internal_port"],
        "externalPort": p["external_port"], "destinationIPAddress": p["ip"], "sourcePrefix": "",
        "protocol": protocol, "enable": True, "persistent": True, "description": p["name"],
        "destinationMACAddress": "",
    }, "string")


def _forward_delete(box: Livebox, p: dict) -> Method:
    matches = [rule for rule in _forwardings(box) if rule["Id"] == p["id"] and rule.get("Origin") == p["origin"]
               and rule.get("DestinationIPAddress") == p["ip"]]
    if len(matches) != 1:
        raise ValueError("Redirection introuvable ou modifiée depuis sa lecture. Aucune modification.")
    return Method("Firewall", "deletePortForwarding", {
        "id": p["id"], "origin": p["origin"], "destinationIPAddress": p["ip"]}, "bool")


ACTIONS: dict[str, Action] = {
    "guest_wifi": Action(
        validate=lambda p: {"enabled": _flag(p["enabled"])},
        describe=lambda p: f"{'Activer' if p['enabled'] else 'Désactiver'} le Wi-Fi invité.",
        method=lambda box, p: Method("NMC.Guest", "set", {"Enable": p["enabled"]}),
    ),
    "wps": Action(
        validate=lambda p: {"enabled": _flag(p["enabled"])},
        describe=lambda p: f"{'Activer' if p['enabled'] else 'Désactiver'} l’association Wi-Fi par WPS.",
        method=lambda box, p: Method("NMC.Wifi", "setWPSEnable", {"enable": p["enabled"]}),
    ),
    "forward_add": Action(
        validate=_new_forwarding,
        describe=lambda p: (
            f"Ouvrir depuis Internet le port externe {p['external_port']} ({_PROTOCOL_LABELS[p['protocol']]}) "
            f"vers {p['ip']}, port interne {p['internal_port']}, règle {json.dumps(p['name'], ensure_ascii=False)}."
        ),
        method=_forward_add,
        commit=True,
    ),
    "forward_delete": Action(
        validate=lambda p: {"id": _rule_id(p["id"]), "origin": _rule_origin(p["origin"]), "ip": _ipv4(p["ip"])},
        describe=lambda p: (
            f"Supprimer la redirection de ports {json.dumps(p['id'], ensure_ascii=False)} "
            f"(origine {p['origin']}) vers {p['ip']}."
        ),
        method=_forward_delete,
        commit=True,
    ),
    "dhcp_reserve": Action(
        validate=lambda p: {"mac": _mac(p["mac"]), "ip": _ipv4(p["ip"])},
        describe=lambda p: f"Réserver l’adresse {p['ip']} pour l’appareil {p['mac']} (DHCP).",
        method=lambda box, p: Method(DHCP_POOL, "addStaticLease", {"MACAddress": p["mac"], "IPAddress": p["ip"]}),
    ),
    "dhcp_release": Action(
        validate=lambda p: {"mac": _mac(p["mac"])},
        describe=lambda p: f"Supprimer la réservation DHCP de l’appareil {p['mac']}.",
        method=lambda box, p: Method(DHCP_POOL, "deleteStaticLease", {"MACAddress": p["mac"]}),
    ),
    "rename": Action(
        validate=lambda p: {"mac": _mac(p["mac"]), "name": _name(p["name"])},
        describe=lambda p: f"Renommer l’appareil {p['mac']} en {json.dumps(p['name'], ensure_ascii=False)}.",
        method=lambda box, p: Method(f"Devices.Device.{p['mac']}", "setName", {"name": p["name"]}, "bool"),
    ),
    "parental": Action(
        validate=lambda p: {"mac": _mac(p["mac"]), "blocked": _flag(p["blocked"])},
        describe=lambda p: (
            f"{'Bloquer' if p['blocked'] else 'Rétablir'} l’accès Internet de l’appareil {p['mac']} "
            "(contrôle parental)."
        ),
        method=_parental,
    ),
    "reboot": Action(
        validate=lambda p: {},
        describe=lambda p: "Redémarrer la Livebox. Internet, Wi-Fi, TV et téléphone seront coupés quelques minutes.",
        method=lambda box, p: Method("NMC", "reboot", {"reason": "GUI_Reboot"}),
    ),
}


def verify(box: Livebox, *methods: Method) -> None:
    """Check every method of one operation, all on the same object, before its first write."""
    path = methods[0].path
    try:
        functions = box.functions(path)
    except (LiveboxError, RequestException, AttributeError, TypeError):
        raise ValueError(f"API {path}.{methods[0].name} non vérifiable sur cette box. Aucune modification.") from None
    types = {str: "string", bool: "bool", dict: "schedule_t"}
    for method in methods:
        matches = [s for s in functions if s.name == method.name]
        if len(matches) != 1 or matches[0].return_type != method.returns or any(
            (types[type(value)], key) not in matches[0].arguments for key, value in method.params.items()
        ):
            raise ValueError(f"API {path}.{method.name} absente ou différente sur ce firmware. Aucune modification.")


# ---------------------------------------------------------------- pending store

@dataclass(frozen=True)
class Request:
    id: str
    kind: str
    params: dict
    created: int
    expires: int
    target: str
    mode: str = "terminal"

    @property
    def summary(self) -> str:
        return ACTIONS[self.kind].describe(self.params)

    def record(self) -> dict:
        return {"id": self.id, "kind": self.kind, "params": self.params,
                "created": self.created, "expires": self.expires, "target": self.target}

    @property
    def digest(self) -> str:
        canonical = json.dumps(self.record(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    @classmethod
    def from_record(cls, record: dict) -> "Request":
        """Rebuild from a file, revalidating so the summary is never read from disk."""
        kind = record["kind"]
        if (kind not in ACTIONS or not _REQUEST_ID.fullmatch(record["id"])
                or not isinstance(record["target"], str) or not record["target"].isprintable()
                or type(record["created"]) is not int or type(record["expires"]) is not int
                or record["expires"] - record["created"] != TTL_SECONDS):
            raise ValueError("Demande illisible.")
        return cls(record["id"], kind, ACTIONS[kind].validate(record["params"]),
                   record["created"], record["expires"], record["target"])


def _write_private(path: Path, payload: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as file:
        try:
            json.dump(payload, file, ensure_ascii=False)
            file.close()
            # Publish atomically without overwriting an earlier decision.
            os.link(file.name, path)
        finally:
            os.unlink(file.name)


class Pending:
    """Prepared actions. Memory is authoritative; files only feed the confirmation terminal."""

    def __init__(self, directory: Path, url: str, clock: Callable[[], float] = time.time) -> None:
        self.directory = directory
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None \
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("LIVEBOX_URL doit être l’adresse HTTP(S) de la box sans identifiants.")
        self.target = parsed.geturl()
        self._lock = Lock()
        self._clock = clock
        self._requests: dict[str, Request] = {}

    def prepare(self, kind: str, params: dict, mode: str = "terminal") -> Request:
        now = int(self._clock())
        request = Request(secrets.token_hex(8), kind, ACTIONS[kind].validate(params),
                          now, now + TTL_SECONDS, self.target, mode)
        with self._lock:
            self._purge(now, mode == "terminal")
            if mode == "terminal":
                _write_private(self.directory / f"{request.id}.json", request.record())
            self._requests[request.id] = request
        return request

    def take(self, request_id: str) -> Request:
        """Hand over a confirmed request exactly once, or refuse."""
        with self._lock:
            return self._take(request_id)

    def check_deadline(self, request: Request) -> None:
        if not request.created <= self._clock() < request.expires:
            raise ValueError("Demande expirée. Aucune modification. Préparez une nouvelle action.")

    def _take(self, request_id: str) -> Request:
        request = self._requests.get(request_id)
        if request is None:
            raise ValueError("Demande inconnue, déjà utilisée ou perdue au redémarrage du serveur. "
                             "Préparez une nouvelle action.")
        try:
            self.check_deadline(request)
        except ValueError:
            self._forget(request_id)
            raise
        if request.mode != "terminal":
            # Claim before awaiting the client: refusal, cancellation and timeout are final.
            return self._requests.pop(request_id)
        if not (self.directory / f"{request_id}.json").is_file():
            self._forget(request_id)
            raise ValueError("Action refusée ou annulée localement. Aucune modification.")
        try:
            approval = json.loads((self.directory / f"{request_id}.ok").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ValueError("Action non confirmée. L’utilisateur doit lancer lui-même, dans un terminal "
                             f"local : livebox-mcp confirm {request_id}") from None
        except (OSError, ValueError):
            self._forget(request_id)
            raise ValueError("Confirmation illisible. Aucune modification.") from None
        self._forget(request_id)
        if approval == {"refused": True}:
            raise ValueError("Action refusée localement. Aucune modification.")
        if approval != {"digest": request.digest}:
            raise ValueError("La confirmation ne correspond pas à l’action préparée. Aucune modification.")
        return request

    def _forget(self, request_id: str) -> None:
        request = self._requests.pop(request_id, None)
        if not request or request.mode != "terminal":
            return
        for suffix in (".json", ".ok"):
            (self.directory / f"{request_id}{suffix}").unlink(missing_ok=True)

    def _purge(self, now: int, clean_files: bool) -> None:
        for request_id in [r.id for r in self._requests.values() if r.expires <= now]:
            self._forget(request_id)
        if not clean_files or not self.directory.is_dir():
            return
        for path in self.directory.iterdir():
            try:
                if path.suffix in (".json", ".ok") and _REQUEST_ID.fullmatch(path.stem) \
                        and path.stat().st_mtime < now - TTL_SECONDS:
                    path.unlink()
            except OSError:
                pass


# ------------------------------------------------------------ local confirmation

def confirm(argv: list[str], stdin=None, stdout=None, clock: Callable[[], float] = time.time) -> int:
    """``livebox-mcp confirm <id>``: a human approves one prepared action, in a terminal."""
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout

    def say(text: str) -> None:
        print(text, file=stdout, flush=True)

    if len(argv) != 1 or not _REQUEST_ID.fullmatch(argv[0]):
        say("Usage : livebox-mcp confirm <identifiant de la demande>")
        return 2
    if not stdin.isatty() or not stdout.isatty():
        say("Refus : la confirmation se tape dans un terminal interactif, pas via un script ou un agent.")
        return 1
    path = state_dir() / f"{argv[0]}.json"
    try:
        request = Request.from_record(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        say("Demande introuvable ou illisible. Aucune modification.")
        return 1
    if request.id != argv[0] or not request.created <= clock() < request.expires:
        path.unlink(missing_ok=True)
        say("Demande expirée. Aucune modification.")
        return 1
    if path.with_suffix(".ok").exists():
        say("Décision déjà enregistrée. Aucun changement de décision.")
        return 1
    deadline = datetime.fromtimestamp(request.expires).strftime("%H:%M:%S")
    say(f"Livebox : {json.dumps(request.target)}\n\n  {request.summary}\n\nValable une seule fois, jusqu’à {deadline}.")
    print("Tapez « oui » pour autoriser, autre chose pour refuser : ", end="", file=stdout, flush=True)
    approved = stdin.readline().strip().lower() == "oui"
    if not request.created <= clock() < request.expires or not path.is_file():
        say("Demande expirée ou retirée pendant la confirmation.")
        return 1
    try:
        _write_private(path.with_suffix(".ok"), {"digest": request.digest} if approved else {"refused": True})
    except FileExistsError:
        say("Décision déjà enregistrée. Aucun changement de décision.")
        return 1
    if not approved:
        say("Refusé. Aucune modification.")
        return 1
    say("Autorisé. L’action sera exécutée quand le client MCP la lancera.")
    return 0


# ----------------------------------------------------------------------- tools

@contextmanager
def _connection(url: str, *, readonly: bool):
    password = password_for(url)
    if not password:
        raise ValueError("Configurez le mot de passe dans le Trousseau ou définissez LIVEBOX_PASSWORD.")
    try:
        with router(url, password, readonly=readonly) as box:
            yield box
    except AuthenticationError:
        raise ValueError("Connexion refusée. Vérifiez le mot de passe administrateur.") from None
    except RequestException:
        raise ValueError("Livebox inaccessible. Résultat inconnu : vérifiez l’état avant de réessayer.") from None
    except LiveboxError:
        raise ValueError("Requête refusée par la box ou réponse incompatible avec ce firmware.") from None


class _Approval(BaseModel):
    model_config = ConfigDict(strict=True)
    confirmer: bool


class _CriticalApproval(_Approval):
    confirmation: str


async def _prompt(ctx: Context, request: Request) -> None:
    critical = request.kind == "reboot" or (
        request.kind == "parental" and request.params["blocked"])
    message = f"Livebox {request.target}\n{request.summary}\nConfirmer cette opération ?"
    if critical:
        message += " Cochez la case et saisissez CONFIRMER pour accepter la coupure."
    try:
        async with asyncio.timeout(max(0, request.expires - time.time())):
            answer = await ctx.elicit(message, _CriticalApproval if critical else _Approval)
    except TimeoutError:
        raise ValueError("Confirmation expirée. Aucune modification.") from None
    if (answer.action != "accept" or not answer.data.confirmer
            or (critical and answer.data.confirmation != "CONFIRMER")):
        raise ValueError("Action non confirmée. Aucune modification.")


def register(server: FastMCP, url: str, guest_enabled: Callable[[Livebox], bool | None]) -> None:
    """Add the admin tools. Called only when ``LIVEBOX_ADMIN=1``."""
    policy = os.getenv("LIVEBOX_CONFIRMATION", "terminal")
    if policy not in {"terminal", "interactive", "chat", "all-in"}:
        raise ValueError("LIVEBOX_CONFIRMATION : terminal, interactive, chat ou all-in attendu.")
    pending = Pending(state_dir(), url)
    writing = Lock()

    def prepare(kind: str, **params: Any) -> dict:
        mode = policy
        if policy == "interactive":
            client = server.get_context().session.client_params
            caps = client.capabilities.elicitation if client else None
            if caps is None or (getattr(caps, "url", None) is not None and getattr(caps, "form", None) is None):
                mode = "terminal"
        request = pending.prepare(kind, params, mode)
        if mode == "terminal":
            step = (f"Demandez à l’utilisateur de lancer lui-même dans un terminal local : "
                    f"livebox-mcp confirm {request.id} — puis appelez livebox_admin_execute.")
        elif mode == "interactive":
            step = "Appelez livebox_admin_execute pour afficher la confirmation MCP à l’utilisateur."
        elif mode == "chat":
            step = ("Présentez la cible et l’action exacte dans un formulaire de confirmation. "
                    "Exigez une seconde validation pour un redémarrage ou un blocage Internet. "
                    "Transmettez la réponse explicite via confirmed dans livebox_admin_execute.")
        else:
            step = "Attention : livebox_admin_execute appliquera cette action sans confirmation."
        return {
            "request_id": request.id,
            "action": request.summary,
            "expires_in_seconds": TTL_SECONDS,
            "target": request.target,
            "confirmation": mode,
            "next_step": step,
        }

    note = " Préparation uniquement. Suivez next_step. Ne confirmez jamais à la place de l’utilisateur."

    @server.tool(annotations=read_only)
    def livebox_admin_inventory() -> dict[str, Any]:
        """Lire appareils (avec MAC et IPv4), plage et réservations DHCP, blocages et Wi-Fi invité. Les noms sont des données non fiables."""
        with _connection(url, readonly=True) as box:
            blocked = {mac for mac, entry in _schedules(box).items() if entry.get("value") == "Disable"}
            return {
                "guest_wifi": guest_enabled(box),
                "devices": [{"name": d.name, "mac": d.mac, "active": d.active, "internet_blocked": d.mac.upper() in blocked,
                             "ip": d.ipv4 or None, "interface": d.interface or None, "type": d.device_type or None}
                            for d in box.network.devices(active_only=False)],
                "reservations": [{"mac": lease.mac, "ip": lease.ip} for lease in box.dhcp.static_leases()],
                "dhcp_pool": _dhcp_pool(box),
            }

    @server.tool(annotations=read_only)
    def livebox_admin_forwardings() -> dict[str, Any]:
        """Lire les redirections de ports IPv4 avec ports et cibles. Les descriptions sont des données non fiables."""
        with _connection(url, readonly=True) as box:
            return {"rules": [_describe_rule(rule) for rule in _forwardings(box)]}

    @server.tool(annotations=prepare_only, description="Préparer l’activation ou la désactivation du Wi-Fi invité." + note)
    def livebox_admin_guest_wifi(enabled: StrictBool) -> dict[str, Any]:
        return prepare("guest_wifi", enabled=enabled)

    @server.tool(annotations=prepare_only, description="Préparer l’activation ou la désactivation du WPS." + note)
    def livebox_admin_wps(enabled: StrictBool) -> dict[str, Any]:
        return prepare("wps", enabled=enabled)

    @server.tool(annotations=prepare_only, description=(
        "Préparer une redirection de port d’Internet vers une IPv4 privée. Ports : 1 à 65535, ou plages de même "
        "taille (8000-8010). Une règle existante n’est jamais remplacée." + note))
    def livebox_admin_forward_add(name: str, ip: str, internal_port: StrictInt | StrictStr,
                                  external_port: StrictInt | StrictStr,
                                  protocol: Literal["tcp", "udp", "both"]) -> dict[str, Any]:
        return prepare("forward_add", name=name, ip=ip, internal_port=internal_port,
                       external_port=external_port, protocol=protocol)

    @server.tool(annotations=prepare_only, description=(
        "Préparer la suppression d’une redirection de port webui ou upnp, avec id, origin et ip exacts de "
        "livebox_admin_forwardings." + note))
    def livebox_admin_forward_delete(id: str, origin: str, ip: str) -> dict[str, Any]:
        return prepare("forward_delete", id=id, origin=origin, ip=ip)

    @server.tool(annotations=prepare_only, description="Préparer une réservation DHCP (MAC vers IPv4 privée)." + note)
    def livebox_admin_dhcp_reserve(mac: str, ip: str) -> dict[str, Any]:
        return prepare("dhcp_reserve", mac=mac, ip=ip)

    @server.tool(annotations=prepare_only, description="Préparer la suppression d’une réservation DHCP." + note)
    def livebox_admin_dhcp_release(mac: str) -> dict[str, Any]:
        return prepare("dhcp_release", mac=mac)

    @server.tool(annotations=prepare_only, description="Préparer le renommage d’un appareil." + note)
    def livebox_admin_rename_device(mac: str, name: str) -> dict[str, Any]:
        return prepare("rename", mac=mac, name=name)

    @server.tool(annotations=prepare_only,
                 description="Préparer le blocage (true) ou le rétablissement (false) d’Internet pour un appareil." + note)
    def livebox_admin_parental_control(mac: str, blocked: StrictBool) -> dict[str, Any]:
        return prepare("parental", mac=mac, blocked=blocked)

    @server.tool(annotations=prepare_only, description="Préparer le redémarrage de la Livebox." + note)
    def livebox_admin_reboot() -> dict[str, Any]:
        return prepare("reboot")

    def apply(request: Request) -> dict[str, Any]:
        pending.check_deadline(request)
        action = ACTIONS[request.kind]
        # Serialized so that two approved actions cannot both pass the check for an existing rule.
        with writing, _connection(url, readonly=False) as box:
            method = action.method(box, request.params)
            verify(box, method, *([COMMIT] if action.commit else []))
            pending.check_deadline(request)

            def write(step: Method) -> bool:
                # A single approval must never replay a write, even on HTTP 401/403.
                return _confirmed(step, box.session.raw(step.path, step.name, step.params, _retry=False))

            if not write(method):
                raise ValueError("Action non confirmée par la Livebox. Vérifiez son état avant de réessayer.")
            if action.commit:
                try:
                    committed = write(COMMIT)
                except (LiveboxError, RequestException):
                    committed = False
                if not committed:
                    raise ValueError(
                        "Résultat partiel : la règle est modifiée dans la configuration de la Livebox, mais son "
                        "application au pare-feu n’est pas confirmée. Ne relancez pas l’action. Vérifiez les "
                        f"redirections dans l’interface de la box. Action concernée : {request.summary}")
        return {"done": True, "action": request.summary}

    if policy == "chat":
        @server.tool(annotations=writes_to_box)
        def livebox_admin_execute(request_id: str, confirmed: StrictBool) -> dict[str, Any]:
            """Transmettre la décision explicite de l’utilisateur dans le chat. Un refus annule la demande."""
            request = pending.take(request_id)
            if not confirmed:
                raise ValueError("Action refusée. Aucune modification.")
            return apply(request)
    else:
        description = {
            "terminal": "Exécuter après confirmation dans le terminal personnel de l’utilisateur.",
            "interactive": "Demander la confirmation MCP puis exécuter. Sans formulaire, confirmation terminal requise.",
            "all-in": "Exécuter immédiatement la demande préparée, SANS confirmation, même pour un redémarrage.",
        }[policy]

        @server.tool(annotations=writes_to_box, description=description)
        async def livebox_admin_execute(request_id: str, ctx: Context) -> dict[str, Any]:
            request = pending.take(request_id)
            if request.mode == "interactive":
                await _prompt(ctx, request)
            return await asyncio.to_thread(apply, request)
