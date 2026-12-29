def test_native_browser_and_desktop_bridge_imports_without_starting_gui():
    from openworld.desktop import BRIDGE_API_METHODS, Qt
    from openworld.native_browser import INSPECT_SCRIPT, NativeBrowserWidget, OpenWorldBrowserPage

    assert Qt.Orientation.Horizontal is not None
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


def test_address_bar_uses_the_selected_search_engine():
    from openworld.native_browser import resolve_browser_input

    assert resolve_browser_input("open source osint platform", "Google") == (
        "https://www.google.com/search?q=open%20source%20osint%20platform"
    )
    assert resolve_browser_input("open source osint platform", "Brave") == (
        "https://search.brave.com/search?q=open%20source%20osint%20platform"
    )


def test_address_bar_keeps_web_addresses_and_onion_scheme():
    from openworld.native_browser import resolve_browser_input

    assert resolve_browser_input("example.com/reports") == "https://example.com/reports"
    assert resolve_browser_input("examplev3.onion") == "http://examplev3.onion"
    assert resolve_browser_input("https://example.com/a") == "https://example.com/a"


def test_browser_search_settings_have_bounded_defaults():
    from openworld.native_browser import BROWSER_SETTINGS_DEFAULTS, SEARCH_ENGINES

    assert BROWSER_SETTINGS_DEFAULTS["same_host_only"] is True
    assert BROWSER_SETTINGS_DEFAULTS["parallel_link_search"] is False
    assert BROWSER_SETTINGS_DEFAULTS["max_link_pages"] == 100
    assert 1 <= BROWSER_SETTINGS_DEFAULTS["link_concurrency"] <= 8
    assert {"Google", "DuckDuckGo", "Bing", "Brave", "Startpage"} <= set(SEARCH_ENGINES)


def test_address_bar_uses_the_selected_search_engine():
    from openworld.native_browser import resolve_browser_input

    assert resolve_browser_input("open source osint platform", "Google") == (
        "https://www.google.com/search?q=open%20source%20osint%20platform"
    )
    assert resolve_browser_input("open source osint platform", "Brave") == (
        "https://search.brave.com/search?q=open%20source%20osint%20platform"
    )


def test_address_bar_keeps_web_addresses_and_onion_scheme():
    from openworld.native_browser import resolve_browser_input

    assert resolve_browser_input("example.com/reports") == "https://example.com/reports"
    assert resolve_browser_input("examplev3.onion") == "http://examplev3.onion"
    assert resolve_browser_input("https://example.com/a") == "https://example.com/a"


def test_browser_search_settings_have_bounded_defaults():
    from openworld.native_browser import BROWSER_SETTINGS_DEFAULTS, SEARCH_ENGINES

    assert BROWSER_SETTINGS_DEFAULTS["same_host_only"] is True
    assert BROWSER_SETTINGS_DEFAULTS["parallel_link_search"] is False
    assert BROWSER_SETTINGS_DEFAULTS["max_link_pages"] == 100
    assert 1 <= BROWSER_SETTINGS_DEFAULTS["link_concurrency"] <= 8
    assert {"Google", "DuckDuckGo", "Bing", "Brave", "Startpage"} <= set(SEARCH_ENGINES)


def test_link_filters_and_sorting_apply_to_visible_page_links():
    from openworld.native_browser import filter_sort_browser_links

    links = [
        {"url": "https://example.com/z", "display": "Z"},
        {"url": "https://outside.example/a", "display": "External"},
        {"url": "https://example.com/a", "display": "A"},
    ]
    filtered = filter_sort_browser_links(
        links,
        "https://example.com/home",
        {"same_host_only": True, "link_sort": "URL A–Z"},
    )
    assert [item["url"] for item in filtered] == [
        "https://example.com/a",
        "https://example.com/z",
    ]

    all_hosts = filter_sort_browser_links(
        links,
        "https://example.com/home",
        {"same_host_only": False, "link_sort": "Host A–Z"},
    )
    assert len(all_hosts) == 3
    assert [item["url"] for item in all_hosts] == [
        "https://example.com/a",
        "https://example.com/z",
        "https://outside.example/a",
    ]
