"""Optional local Tor SOCKS proxy configuration for the native browser.

OpenWorld does not bundle or start Tor. The user must run a local Tor client.
Only loopback SOCKS listeners are accepted so the proxy is not exposed over a LAN.
"""
from __future__ import annotations

import json
import socket
from pathlib import Path

from openworld.config import DATA_DIR


DEFAULTS = {"enabled": False, "host": "127.0.0.1", "port": 9050}


def validate_settings(enabled=False, host="127.0.0.1", port=9050):
    host = str(host or "").strip().lower()
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("For safety, the Tor SOCKS proxy must be on this computer (127.0.0.1 or localhost).")
    try:
        port = int(port)
    except (TypeError, ValueError) as error:
        raise ValueError("Enter a valid Tor SOCKS port.") from error
    if not 1 <= port <= 65535:
        raise ValueError("The Tor SOCKS port must be between 1 and 65535.")
    return {"enabled": bool(enabled), "host": host, "port": port}


def load_settings(path=None):
    path = Path(path) if path else DATA_DIR / "tor-settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, ValueError, TypeError):
        raw = {}
    try:
        return validate_settings(
            raw.get("enabled", DEFAULTS["enabled"]),
            raw.get("host", DEFAULTS["host"]),
            raw.get("port", DEFAULTS["port"]),
        )
    except ValueError:
        return dict(DEFAULTS)


def save_settings(settings, path=None):
    path = Path(path) if path else DATA_DIR / "tor-settings.json"
    clean = validate_settings(
        settings.get("enabled", False),
        settings.get("host", "127.0.0.1"),
        settings.get("port", 9050),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    temporary.replace(path)
    return clean


def proxy_listener_available(settings, timeout=0.8):
    """Verify a local SOCKS5 no-auth handshake (not Tor bootstrap status)."""
    try:
        clean = validate_settings(
            settings.get("enabled", False),
            settings.get("host", "127.0.0.1"),
            settings.get("port", 9050),
        )
        if not clean["enabled"]:
            return False
        with socket.create_connection((clean["host"], clean["port"]), timeout=timeout) as connection:
            connection.settimeout(timeout)
            connection.sendall(b"\\x05\\x01\\x00")
            response = connection.recv(2)
            return response == b"\\x05\\x00"
    except (OSError, ValueError, TypeError):
        return False


def is_onion_host(host):
    return str(host or "").rstrip(".").lower().endswith(".onion")


def chromium_proxy_flags(settings):
    """Chromium flags applied before Qt WebEngine starts."""
    clean = validate_settings(
        settings.get("enabled", False),
        settings.get("host", "127.0.0.1"),
        settings.get("port", 9050),
    )
    if not clean["enabled"]:
        return []
    proxy = f"socks5://{clean['host']}:{clean['port']}"
    return [
        f"--proxy-server={proxy}",
        '--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"',
        "--dns-prefetch-disable",
        "--disable-quic",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    ]
