import json
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest

from openworld.services.sqli import (
    _baseline_stability,
    _boolean_signal,
    _error_signatures,
    _normalise_response_body,
    _response_comparison,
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
    "https://user:pass@example.com/item?id=1",
    "https://example.com/item?id=1#section",
    "https://bad host/item?id=1",
    "https://example.com:99999/item?id=1",
    "https://example.com/item?" + "&".join(f"p{i}=x" for i in range(6)),
])
def test_validate_scan_url_rejects_unsafe_or_unbounded_targets(value):
    with pytest.raises(ValueError):
        validate_scan_url(value)



def test_validate_scan_url_accepts_page_without_query_parameters():
    assert validate_scan_url("https://example.com/search") == "https://example.com/search"


def test_scan_without_parameters_performs_only_baseline_request():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        return {"status": 200, "body": "<html><body>Search page loaded successfully.</body></html>", "truncated": False}

    payload = json.loads(scan_sql_injection("https://example.com/search", Event(), fetcher=fake_fetch))

    assert len(calls) == 1
    assert payload["status"] == "no_indicators"
    assert payload["parameters_tested"] == 0
    assert payload["requests_planned_max"] == 1
    assert "baseline-only" in payload["observations"][0]


def test_scan_excludes_sensitive_query_parameters_by_name():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        return {"status": 200, "body": "<html><body>Stable normal page content for this endpoint.</body></html>", "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/search?id=10&session_token=abc", Event(), fetcher=fake_fetch
    ))

    assert len(calls) == 5
    assert payload["parameters_tested"] == 1
    assert payload["requests_planned_max"] == 5
    assert payload["baseline"]["stable"] is True
    assert "Sensitive parameter names were excluded" in payload["observations"][0]
    assert "session_token" in payload["observations"][0]


def test_scan_only_tests_selected_form_parameter_indexes():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        return {"status": 200, "body": "<html><body>Stable search response for this page.</body></html>", "truncated": False}

    url = "https://example.com/search?q=OpenWorldProbe&page=1"
    payload = json.loads(scan_sql_injection(
        url, Event(), fetcher=fake_fetch, parameter_indexes=[0]
    ))

    assert len(calls) == 5
    assert payload["parameters_tested"] == 1
    assert payload["requests_planned_max"] == 5
    assert payload["baseline"]["stable"] is True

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


def test_scan_stays_within_three_test_requests_plus_baseline_calibration():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        if len(calls) == 1:
            return {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>", "truncated": False}
        return {"status": 200, "body": "<html><body>Item 10: Widget details available</body></html>", "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))
    assert len(calls) == 5
    assert payload["parameters_tested"] == 1
    assert payload["requests_planned_max"] == 5
    assert payload["status"] == "no_indicators"



def test_response_normalization_removes_common_dynamic_tokens_and_timestamps():
    first = (
        '<html><!-- first request --><input name="csrf_token" value="alpha">'
        '<span>Generated 2026-12-29T12:30:45Z</span><p>Product record 42</p></html>'
    )
    second = (
        '<html><!-- second request --><input name="csrf_token" value="beta">'
        '<span>Generated 2026-12-29T12:31:55Z</span><p>Product record 42</p></html>'
    )
    assert _normalise_response_body(first, "text/html") == _normalise_response_body(second, "text/html")


def test_json_response_normalization_is_key_order_independent_and_masks_tokens():
    first = '{"csrf_token":"alpha","product":{"id":42,"name":"Widget"},"time":"2026-12-29T12:30:45Z"}'
    second = '{"time":"2026-12-29T12:31:45Z","product":{"name":"Widget","id":42},"csrf_token":"beta"}'
    assert _normalise_response_body(first, "application/json") == _normalise_response_body(
        second, "application/json"
    )


def test_baseline_stability_requires_status_content_type_and_normalized_similarity():
    first = {
        "status": 200,
        "content_type": "text/html; charset=utf-8",
        "body": '<main><p>Welcome</p><input name="nonce" value="one"></main>',
    }
    repeat = {
        "status": 200,
        "content_type": "text/html",
        "body": '<main><p>Welcome</p><input name="nonce" value="two"></main>',
    }
    assert _baseline_stability(first, repeat)["stable"] is True

    changed = {**repeat, "status": 503}
    assert _baseline_stability(first, changed)["stable"] is False

    changed_type = {**repeat, "content_type": "application/json"}
    assert _baseline_stability(first, changed_type)["stable"] is False


def test_truncated_responses_are_not_considered_stable_or_boolean_evidence():
    first = {"status": 200, "body": "A stable body that is long enough to compare meaningfully.", "truncated": True}
    repeat = {"status": 200, "body": "A stable body that is long enough to compare meaningfully."}
    assert _baseline_stability(first, repeat)["stable"] is False
    assert _boolean_signal(first, repeat, repeat)[0] is False


def test_scan_suppresses_boolean_differentials_when_repeat_baseline_is_unstable():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        if len(calls) == 1:
            body = "<html><body>First baseline response with enough content to compare.</body></html>"
        elif len(calls) == 2:
            body = "<html><body>Completely different baseline response with enough other content.</body></html>"
        else:
            body = "<html><body>Stable response for all parameter variations.</body></html>"
        return {"status": 200, "content_type": "text/html", "body": body, "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))
    assert len(calls) == 5
    assert payload["baseline"]["stable"] is False
    assert payload["findings"] == []
    assert any("baseline instability" in item for item in payload["observations"])
    assert payload["comparisons"][0]["baseline_stable"] is False


def test_response_comparison_reports_metadata_and_hashes_without_body_content():
    left = {"status": 200, "content_type": "application/json", "body": '{"id":1,"name":"Widget"}'}
    right = {"status": 200, "content_type": "application/json", "body": '{"name":"Widget","id":1}'}
    comparison = _response_comparison(left, right)
    assert comparison["status_match"] is True
    assert comparison["content_type_match"] is True
    assert comparison["normalized_equal"] is True
    assert comparison["similarity"] == 1.0
    assert len(comparison["reference_sha256"]) == 64
    assert len(comparison["candidate_sha256"]) == 64
    assert "Widget" not in json.dumps(comparison)



def test_database_error_indicator_is_verified_only_when_the_same_signature_repeats():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        stable = "<html><body>Product lookup returns a stable item record and detailed description.</body></html>"
        error = "<html><body>You have an error in your SQL syntax; check the MySQL manual.</body></html>"
        body = error if len(calls) in (3, 4) else stable
        return {"status": 200, "content_type": "text/html", "body": body, "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))

    assert len(calls) == 6
    finding = next(item for item in payload["findings"] if item["type"] == "Database error disclosure")
    assert finding["verification"]["state"] == "verified_indicator"
    assert finding["verification"]["samples"] == 2
    assert finding["verification"]["matching_signatures"] == ["MySQL"]
    assert finding["confidence"] == "Medium"
    assert payload["requests_sent"] == 6
    assert payload["requests_planned_max"] == 6


def test_database_error_candidate_is_inconclusive_when_repeat_does_not_match():
    calls = []

    def fake_fetch(url, cancelled):
        calls.append(url)
        stable = "<html><body>Product lookup returns a stable item record and detailed description.</body></html>"
        error = "<html><body>You have an error in your SQL syntax; check the MySQL manual.</body></html>"
        body = error if len(calls) == 3 else stable
        return {"status": 200, "content_type": "text/html", "body": body, "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))

    finding = next(item for item in payload["findings"] if item["type"] == "Database error disclosure")
    assert finding["verification"]["state"] == "inconclusive"
    assert finding["confidence"] == "Low"
    assert "did not reproduce" in " ".join(payload["observations"])


def test_boolean_indicator_requires_a_consistent_second_true_false_pair():
    calls = []
    baseline = "<html><body>Item 10: Widget details available with stock and product information.</body></html>"
    false_body = "<html><body>No matching records were returned for this search; revise your product filters and try again.</body></html>"

    def fake_fetch(url, cancelled):
        calls.append(url)
        if len(calls) in (1, 2, 4, 6):
            body = baseline
        elif len(calls) in (5, 7):
            body = false_body
        else:
            body = baseline
        return {"status": 200, "content_type": "text/html", "body": body, "truncated": False}

    payload = json.loads(scan_sql_injection(
        "https://example.com/item?id=10", Event(), fetcher=fake_fetch
    ))

    assert len(calls) == 7
    finding = next(item for item in payload["findings"] if item["type"] == "Boolean response differential")
    assert finding["verification"]["state"] == "verified_indicator"
    assert finding["verification"]["corroborating_pairs"] == 2
    assert finding["verification"]["samples"] == 4
    assert finding["confidence"] == "Medium"
    assert payload["requests_sent"] == 7
    assert payload["requests_planned_max"] == 7
