"""OpenWorld Qt desktop entry point."""
from __future__ import annotations

import os

from openworld.tor import chromium_proxy_flags, load_settings, proxy_listener_available


def _configure_tor_proxy():
    settings = load_settings()
    if not proxy_listener_available(settings):
        return False

    flags = chromium_proxy_flags(settings)
    existing = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").strip()
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join([existing, *flags]).strip()

    # Qt WebEngine uses the Qt application proxy configuration. Hostname
    # lookup capability requests that hostnames be resolved at the SOCKS peer.
    from PySide6.QtNetwork import QNetworkProxy

    proxy = QNetworkProxy(
        QNetworkProxy.Socks5Proxy,
        settings["host"],
        settings["port"],
    )
    try:
        proxy.setCapabilities(QNetworkProxy.HostNameLookupCapability)
    except AttributeError:
        pass
    QNetworkProxy.setApplicationProxy(proxy)
    return True


_TOR_ACTIVE = _configure_tor_proxy()

from openworld.desktop import run_desktop


if __name__ == "__main__":
    raise SystemExit(run_desktop())
