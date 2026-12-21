from functools import cache
import os
import subprocess
import sys


def password_for(url: str) -> str | None:
    """Préférer l’environnement et réserver le Trousseau à la Livebox par défaut."""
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
