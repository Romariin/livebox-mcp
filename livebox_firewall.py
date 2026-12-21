"""Configuration entrante, sans sonde réseau ni détail des destinations."""
from typing import Any


def _result(unavailable, **sections):
    if all(value is None for value in sections.values()):
        raise ValueError("Aucune donnée exploitable pour ce diagnostic du pare-feu.")
    sections["unavailable"] = unavailable
    return sections


def _level(value):
    if value in ("High", "Medium", "Low", "Custom"):
        return value
    return None


def register(server, connection, read_only, partial, flag):
    def ping_settings(settings):
        ipv4 = flag(settings.get("enableIPv4"))
        ipv6 = flag(settings.get("enableIPv6"))
        if ipv4 is None and ipv6 is None:
            return None
        return {"ipv4": ipv4, "ipv6": ipv6}

    # Les modèles de liveboxapi 0.1.1 confondent certains états absents et désactivés.
    def counts(rules):
        if not isinstance(rules, dict):
            return None
        enabled = disabled = 0
        for rule in rules.values():
            state = flag(rule.get("Enable"))
            if state is True:
                enabled += 1
            elif state is False:
                disabled += 1
        return {"total": len(rules), "enabled": enabled, "disabled": disabled,
                "unknown": len(rules) - enabled - disabled}

    def dmz_enabled(rules):
        stats = counts(rules)
        if stats is None or (not stats["enabled"] and stats["unknown"]):
            return None
        return stats["enabled"] > 0

    @server.tool(annotations=read_only)
    def livebox_firewall() -> dict[str, Any]:
        """Lire les niveaux du pare-feu IPv4 et IPv6 et la réponse au ping configurée, sans envoyer de ping."""
        unavailable = {}
        with connection() as box:
            return _result(
                unavailable,
                ipv4_level=partial(unavailable, "ipv4_level", lambda: _level(box.firewall.level())),
                ipv6_level=partial(unavailable, "ipv6_level", lambda: _level(box.firewall.ipv6_level())),
                ping=partial(unavailable, "ping", lambda: ping_settings(box.firewall.respond_to_ping())),
            )

    @server.tool(annotations=read_only)
    def livebox_exposure() -> dict[str, Any]:
        """Lire l’activation d’UPnP, de l’administration à distance et de la DMZ, sans indiquer de cible."""
        unavailable = {}
        with connection() as box:
            return _result(
                unavailable,
                upnp_enabled=partial(unavailable, "upnp", lambda: flag(box.call("UPnP-IGD", "get").get("Enable"))),
                remote_admin_enabled=partial(unavailable, "remote_admin",
                                             lambda: flag(box.firewall.remote_access().get("Enable"))),
                dmz_enabled=partial(unavailable, "dmz", lambda: dmz_enabled(box.call("Firewall", "getDMZ"))),
            )

    @server.tool(annotations=read_only)
    def livebox_forwardings() -> dict[str, Any]:
        """Compter les redirections NAT et les ouvertures IPv6 par état, sans révéler les ports ni les cibles."""
        unavailable = {}
        with connection() as box:
            return _result(
                unavailable,
                nat=partial(unavailable, "nat", lambda: counts(box.call("Firewall", "getPortForwarding"))),
                pinholes=partial(unavailable, "pinholes", lambda: counts(box.call("Firewall", "getPinhole"))),
            )
