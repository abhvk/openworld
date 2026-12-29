import json
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest

from openworld.services.sqli import (
    _boolean_signal,
    _error_signatures,
    _replace_parameter,
    redact_url,
    scan_sql_injection,
    validate_scan_url,
)


@pytest.mark.parametrize("value", [
    "https://example.com/products?id=10",
    "http://127.0.0.1:8080/item?id=1&lang=en",
    "http://localhost:8000/search?q=widget",
])
def test_validate_scan_url_accepts_http_get_endpoint(value):
    assert validate_scan_url(value) == value


@pytest.mark.parametrize("value", [
    "",
    "example.com?id=1",
    "ftp://example.com/item?id=1",
    "https://example.com/item",
    "https://user:pass@example.com/item?id=1",
    "https://example.com/item?id=1#section",
    "https://bad host/item?id=1",
    "https://example.com:99999/item?id=1",
    "https://example.com/item?" + "&".join(f"p{i}=x" for i in range(6)),
])
def test_validate_scan_url_rejects_unsafe_or_unbounded_targets(value):
    with pytest.raises(ValueError):
        validate_scan_url(value)


def test_probe_replaces_only_selected_query_parameter():
    url = "https://example.com/item?id=10&lang=en"
    changed = _replace_parameter(url, 0, "10 AND 1=1")
    query = parse_qs(urlsplit(changed).query)
    assert query == {"id": ["10 AND 1=1"], "lang": ["en"]}


def test_redact_url_masks_query_values():
    assert redact_url("https://example.com/item?id=10&token=secret") == (
        "https://example.com/item?id=%5Bredacted%5D&token=%5Bredacted%5D"
    )


def test_database_error_signatures_are_recognized():
    assert "MySQL" in _error_signatures("You have an error in your SQL syntax; check MySQL manual")
    assert "SQLite" in _error_signatures("sqlite3.OperationalError: near 'x': syntax error")
    assert not _error_signatures("The requested record was not found.")


def test_boolean_differential_requires_true_to_match_baseline():
    baseline = {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>"}
    same = {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>"}
    different = {"status": 200, "body": "<html><body>No matching records were returned for this item.</body></html>"}
    signal, true_ratio, false_ratio = _boolean_signal(baseline, same, different)
    assert signal
    assert true_ratio >= 0.96
    assert false_ratio <= 0.82


def test_scan_stays_within_three_requests_per_parameter():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        if len(calls) == 1:
            return {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>", "truncated": False}
        return {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>", "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))
    assert len(calls) == 4
    assert payload["parameters_tested"] == 1
    assert payload["status"] == "no_indicators"
