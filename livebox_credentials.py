from functools import cache
import os
from pathlib import Path
import subprocess
import sys


def password_for(url: str) -> str | None:
    """An explicit file takes precedence; never fall back if it is unavailable."""
    filename = os.getenv("LIVEBOX_PASSWORD_FILE")
    if filename is not None:
        try:
            password = Path(filename).read_text(encoding="utf-8").removesuffix("\n")
        except (OSError, UnicodeError):
            raise ValueError("Impossible de lire LIVEBOX_PASSWORD_FILE.") from None
        if not password or "\n" in password or "\0" in password:
            raise ValueError("LIVEBOX_PASSWORD_FILE doit contenir un mot de passe sur une seule ligne.")
        return password
    password = os.getenv("LIVEBOX_PASSWORD")
    if password:
        return password
    if (sys.platform != "darwin" or os.getenv("LIVEBOX_KEYCHAIN") != "1"
            or url not in ("http://192.168.1.1", "http://192.168.1.1/")):
        return None

    try:
        return _keychain_password()
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError, ValueError):
        return None


@cache
def _keychain_password() -> str:
    """One successful approval per server process. Never cache cancellations."""
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", "livebox-mcp:192.168.1.1", "-a", "admin", "-w"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=180,
    )
    password = result.stdout.removesuffix(b"\n").decode("utf-8")
    if not password:
        raise ValueError("Entrée vide.")
    return password
