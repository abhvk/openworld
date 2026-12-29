def test_native_browser_and_desktop_bridge_imports_without_starting_gui():
    from openworld.desktop import BRIDGE_API_METHODS
    from openworld.native_browser import INSPECT_SCRIPT, NativeBrowserWidget, OpenWorldBrowserPage

    assert NativeBrowserWidget is not None
    assert OpenWorldBrowserPage is not None
    assert "forms_detail" in INSPECT_SCRIPT
    assert "visible_inputs" in INSPECT_SCRIPT
    assert "submit_job" in BRIDGE_API_METHODS
    assert "case" in BRIDGE_API_METHODS
    assert "browser_interact" not in BRIDGE_API_METHODS
    assert "browser_click" not in BRIDGE_API_METHODS


def test_qt_socks5_proxy_keeps_remote_hostname_lookup_enabled():
    from PySide6.QtNetwork import QNetworkProxy

    proxy = QNetworkProxy(QNetworkProxy.Socks5Proxy, "127.0.0.1", 9050)
    assert proxy.capabilities() & QNetworkProxy.HostNameLookupCapability


def test_qt_webengine_tab_and_download_api_types_are_available():
    from PySide6.QtWebEngineCore import (
        QWebEngineDownloadRequest,
        QWebEngineNewWindowRequest,
        QWebEngineSettings,
    )

    assert QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls is not None
    assert QWebEngineNewWindowRequest.DestinationType.InNewBackgroundTab is not None
    assert QWebEngineDownloadRequest.DownloadState.DownloadCompleted is not None


def test_playwright_sql_inspector_uses_a_separate_profile():
    from openworld.config import DATA_DIR
    from openworld.services.browser import PlaywrightBrowser

    browser = PlaywrightBrowser()
    try:
        assert browser._profile_dir == DATA_DIR / "sqli-playwright-profile"
        assert browser._profile_dir != DATA_DIR / "browser-profile"
    finally:
        browser.shutdown()
