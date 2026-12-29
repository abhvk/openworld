import json
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest

from openworld.services.url_crawler import (
    _same_origin_link,
    crawl_site,
    normalize_http_url,
    parse_lookup_input,
)


def test_normalize_http_url_preserves_all_query_parameters_and_path():
    value = "https://Example.com:8443/a/b?x=1&x=2&next=%2Fhome#fragment"
    normalized = normalize_http_url(value)
    assert normalized == "https://example.com:8443/a/b?x=1&x=2&next=%2Fhome"


def test_parse_lookup_input_splits_url_for_host_and_page_tools():
    result = parse_lookup_input("http://example.com/catalog/item?id=9&sort=desc")
    assert result["host"] == "example.com"
    assert result["scheme"] == "http"
    assert result["path"] == "/catalog/item"
    assert result["query"] == "id=9&sort=desc"
    assert result["url"] == "http://example.com/catalog/item?id=9&sort=desc"


@pytest.mark.parametrize("value", [
    "",
    "ftp://example.com/a",
    "https://user:pass@example.com/a",
    "https://example.com:99999/a",
    "https://bad host/a",
    "https://example.com/" + "a" * 4100,
])
def test_normalize_http_url_rejects_invalid_targets(value):
    with pytest.raises(ValueError):
        normalize_http_url(value)


def test_same_origin_link_rejects_external_and_non_http_links():
    origin = ("https", "example.com", 443)
    assert _same_origin_link("https://example.com/a", "/b", origin) == "https://example.com/b"
    assert _same_origin_link("https://example.com/a", "https://other.example/b", origin) is None
    assert _same_origin_link("https://example.com/a", "javascript:alert(1)", origin) is None


def test_crawler_follows_links_to_depth_three_only_and_records_html():
    documents = {
        "https://example.com/": '<html><title>Root</title><body>Root page <a href="/one?x=1">One</a><a href="https://external.test/">External</a></body></html>',
        "https://example.com/one?x=1": '<html><title>One</title><body>needle here <a href="/two">Two</a></body></html>',
        "https://example.com/two": '<html><title>Two</title><body>Two page <a href="/three">Three</a></body></html>',
        "https://example.com/three": '<html><title>Three</title><body>Deep page <a href="/four">Four</a></body></html>',
    }
    visited = []

    def fake_fetch(url, cancelled):
        visited.append(url)
        return {
            "url": url,
            "status": 200,
            "content_type": "text/html",
            "body": documents[url],
            "truncated": False,
        }

    result = json.loads(crawl_site(
        "https://example.com/", Event(), fetcher=fake_fetch,
        pinned_terms=["needle"], max_depth=3, max_pages=20,
    ))
    assert visited == [
        "https://example.com/",
        "https://example.com/one?x=1",
        "https://example.com/two",
        "https://example.com/three",
    ]
    assert result["pages_crawled"] == 4
    assert result["max_depth"] == 3
    assert result["matched_pages"] == 1
    assert "needle" in result["pages"][1]["matches"]
    assert "https://example.com/four" not in visited
    assert result["pages"][0]["html"].startswith("<html>")
