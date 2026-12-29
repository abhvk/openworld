import json

from openworld.services.sqli_discovery import (
    _body_parameter_names,
    build_parameter_inventory,
    observed_request_metadata,
)


def test_query_discovery_keeps_names_but_never_query_values():
    rows = build_parameter_inventory(
        "https://example.test/search?q=private-value&page=2"
    )
    assert len(rows) == 1
    assert rows[0]["eligible"] is True
    assert [item["name"] for item in rows[0]["parameters"]] == ["q", "page"]
    assert "private-value" not in json.dumps(rows)
    assert "OpenWorldProbe" in rows[0]["candidate_url"]
    assert "private-value" not in rows[0]["candidate_url"]


def test_sensitive_query_parameters_are_excluded_from_candidate_url():
    rows = build_parameter_inventory(
        "https://example.test/search?q=widget&session_token=do-not-retain"
    )
    row = rows[0]
    assert row["sensitive_count"] == 1
    assert row["eligible"] is True
    assert "q=OpenWorldProbe" in row["candidate_url"]
    assert "session_token" not in row["candidate_url"]
    assert "do-not-retain" not in json.dumps(row)


def test_cross_origin_links_are_not_added():
    rows = build_parameter_inventory(
        "https://example.test/",
        links=[
            {"href": "https://example.test/item?id=1"},
            {"href": "https://outside.test/item?id=2"},
        ],
    )
    assert len(rows) == 1
    assert rows[0]["endpoint"] == "https://example.test/item"


def test_get_form_fields_are_distinct_from_query_parameters():
    rows = build_parameter_inventory(
        "https://example.test/search",
        forms=[{
            "index": 0,
            "method": "GET",
            "action": "https://example.test/results",
            "fields": [
                {"name": "term", "field_index": 0, "testable": True},
                {"name": "hidden_flag", "field_index": 1, "testable": False},
            ],
        }],
    )
    row = next(item for item in rows if item["endpoint"].endswith("/results"))
    assert row["eligible"] is True
    assert row["candidate_url"] == ""
    assert row["eligible_fields"] == [{"form_index": 0, "field_index": 0}]
    assert {item["name"] for item in row["parameters"]} == {"term", "hidden_flag"}


def test_post_form_and_observed_json_body_are_inventory_only():
    metadata = observed_request_metadata(
        "https://example.test/api/search?mode=quick",
        "POST",
        "application/json",
        '{"filters":{"category":"secret-category","page":3},"api_token":"secret-token"}',
        "https://example.test/",
    )
    assert metadata is not None
    assert metadata["query_parameters"] == ["mode"]
    assert "category" in metadata["body_parameters"]
    assert "api_token" in metadata["body_parameters"]
    assert "secret-category" not in json.dumps(metadata)
    assert "secret-token" not in json.dumps(metadata)

    rows = build_parameter_inventory(
        "https://example.test/",
        observed_requests=[metadata],
    )
    row = next(item for item in rows if item["method"] == "POST")
    assert row["eligible"] is False
    assert "Inventory only" in row["reason"]
    assert "secret-token" not in json.dumps(rows)


def test_observed_request_rejects_cross_origin_and_unparseable_urls():
    assert observed_request_metadata(
        "https://outside.test/api?q=1", "GET", scope_url="https://example.test/"
    ) is None
    assert observed_request_metadata(
        "javascript:alert(1)", "GET", scope_url="https://example.test/"
    ) is None


def test_form_encoded_body_names_are_extracted_without_values():
    names = _body_parameter_names(
        "application/x-www-form-urlencoded",
        "search=private-search&category=hardware&csrf_token=private-token",
    )
    assert names == ["search", "category", "csrf_token"]
    assert "private-search" not in json.dumps(names)



def test_cookie_and_custom_header_names_are_inventory_only():
    request = observed_request_metadata(
        "https://example.test/api/profile",
        "GET",
        scope_url="https://example.test/",
        header_names=["Accept", "X-Tenant", "X-Api-Key", "Authorization", "X-Trace-Id"],
    )
    rows = build_parameter_inventory(
        "https://example.test/",
        observed_requests=[request],
        cookie_names=["ow_session", "theme", "csrf_token"],
    )
    cookie_row = next(item for item in rows if item["method"] == "COOKIE")
    header_row = next(item for item in rows if item["method"] == "HEADER")
    assert {item["name"] for item in cookie_row["parameters"]} == {
        "ow_session", "theme", "csrf_token"
    }
    assert {item["name"] for item in header_row["parameters"]} == {
        "X-Tenant", "X-Api-Key", "X-Trace-Id"
    }
    assert cookie_row["eligible"] is False
    assert header_row["eligible"] is False
    assert "Accept" not in json.dumps(rows)
    assert "Authorization" not in json.dumps(rows)
