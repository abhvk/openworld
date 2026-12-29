
import json

import cases as case_module
from cases import Cases


def make_store(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    return store, store.new_case("Change tracking")


def test_dns_snapshot_diff_records_added_and_not_observed(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.10\n192.0.2.11")
    assert store.case(case_id)["changes"] == []

    store.save(case_id, "dns", "example.com", "192.0.2.11\n192.0.2.12")
    changes = store.case(case_id)["changes"]
    pairs = {(item["change_type"], item["item_key"]) for item in changes}
    assert pairs == {
        ("added", "192.0.2.12"),
        ("not_observed", "192.0.2.10"),
    }
    absence = next(item for item in changes if item["change_type"] == "not_observed")
    assert "does not confirm deletion" in absence["note"]
    assert absence["previous_evidence_id"] < absence["current_evidence_id"]

    store.save(case_id, "dns", "example.com", "192.0.2.11\n192.0.2.12")
    assert store.case(case_id)["change_count"] == 2


def test_subdomain_snapshot_uses_not_observed_instead_of_deleted(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "subdomains", "example.com", "www.example.com\napi.example.com")
    store.save(case_id, "subdomains", "example.com", "www.example.com")

    changes = store.case(case_id)["changes"]
    api_change = next(item for item in changes if item["item_key"] == "api.example.com")
    assert api_change["change_type"] == "not_observed"
    assert api_change["current_value"] == ""


def test_http_header_changes_compare_values_and_hide_sensitive_headers(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    first = (
        "status: 200\nfinal URL: https://example.com/\n"
        "Server: nginx\nETag: one\nSet-Cookie: session=secret-one\n"
    )
    second = (
        "status: 301\nfinal URL: https://example.com/new\n"
        "Server: nginx\nETag: two\nSet-Cookie: session=secret-two\n"
    )
    store.save(case_id, "headers", "https://example.com/", first)
    store.save(case_id, "headers", "https://example.com/", second)

    changes = store.case(case_id)["changes"]
    changed_keys = {item["item_key"] for item in changes if item["change_type"] == "changed"}
    assert {"etag", "status"} <= changed_keys
    assert not any("secret-one" in item["previous_value"] or "secret-two" in item["current_value"] for item in changes)


def test_page_crawl_compares_content_without_claiming_missing_page_deleted(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    first = {
        "status": "completed",
        "pages": [
            {"url": "https://example.com/", "status": 200, "title": "Home", "text": "Old copy", "html": "<p>Old copy</p>", "links": []},
            {"url": "https://example.com/about", "status": 200, "title": "About", "text": "About us", "html": "<p>About us</p>", "links": []},
        ],
    }
    second = {
        "status": "completed",
        "pages": [
            {"url": "https://example.com/", "status": 200, "title": "Home", "text": "New copy", "html": "<p>New copy</p>", "links": []},
        ],
    }
    store.save(case_id, "page", "https://example.com/", json.dumps(first))
    store.save(case_id, "page", "https://example.com/", json.dumps(second))

    changes = store.case(case_id)["changes"]
    assert any(item["change_type"] == "changed" and item["item_key"] == "https://example.com/" for item in changes)
    assert not any(item["item_key"] == "https://example.com/about" and item["change_type"] == "not_observed" for item in changes)


def test_tls_certificate_rotation_is_detected_as_change(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    def payload(fingerprint, serial, expiry):
        return json.dumps({
            "verified": True,
            "protocol": "TLSv1.3",
            "cipher": "TLS_AES_256_GCM_SHA384",
            "certificate": {
                "sha256": fingerprint,
                "serial_number": serial,
                "subject": [["commonName", "example.com"]],
                "issuer": [["commonName", "Example CA"]],
                "not_before": "Jan 1 00:00:00 2026 GMT",
                "not_after": expiry,
                "subject_alt_names": [["DNS", "example.com"]],
            },
        })
    store.save(case_id, "tls", "example.com", payload("fingerprint-a", "100", "Jan 1 00:00:00 2027 GMT"))
    store.save(case_id, "tls", "example.com", payload("fingerprint-b", "101", "Jan 1 00:00:00 2028 GMT"))

    changes = store.case(case_id)["changes"]
    assert any(item["item_key"] == "leaf_sha256" and item["change_type"] == "changed" for item in changes)
    assert any(item["item_key"] == "not_after" and item["change_type"] == "changed" for item in changes)


def test_target_grouping_ignores_query_values_and_change_target_redacts_tokens(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(
        case_id, "headers",
        "https://example.com/search?token=first-secret&q=public",
        "status: 200\nETag: first\n",
    )
    store.save(
        case_id, "headers",
        "https://example.com/search?token=second-secret&q=public",
        "status: 200\nETag: second\n",
    )

    changes = store.case(case_id)["changes"]
    etag = next(item for item in changes if item["item_key"] == "etag")
    assert etag["change_type"] == "changed"
    assert "first-secret" not in etag["target"]
    assert "second-secret" not in etag["target"]


def test_existing_evidence_target_keys_are_migrated_before_comparison(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.20")
    with case_module._database() as db:
        db.execute("UPDATE evidence SET target_key=''")
    store.save(case_id, "dns", "example.com", "192.0.2.21")
    changes = store.case(case_id)["changes"]
    assert any(item["change_type"] == "added" and item["item_key"] == "192.0.2.21" for item in changes)


def test_incomplete_snapshot_is_skipped_as_a_future_baseline(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.30")
    store.save(case_id, "dns", "example.com", "Temporary resolver response without an address")
    store.save(case_id, "dns", "example.com", "192.0.2.31")

    changes = store.case(case_id)["changes"]
    assert any(
        item["change_type"] == "added" and item["item_key"] == "192.0.2.31"
        for item in changes
    )
    assert any(
        item["change_type"] == "not_observed" and item["item_key"] == "192.0.2.30"
        for item in changes
    )


def test_tls_collector_returns_verified_certificate_metadata(monkeypatch):
    import backend as backend_module

    class FakeTlsSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getpeercert(self, binary_form=False):
            if binary_form:
                return b"certificate-der"
            return {
                "subject": ((("commonName", "example.com"),),),
                "issuer": ((("commonName", "Example CA"),),),
                "serialNumber": "1234",
                "notBefore": "Jan 1 00:00:00 2026 GMT",
                "notAfter": "Jan 1 00:00:00 2027 GMT",
                "subjectAltName": (("DNS", "example.com"),),
            }

        def version(self):
            return "TLSv1.3"

        def cipher(self):
            return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)

    class FakeRawSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeContext:
        def wrap_socket(self, raw, server_hostname):
            assert server_hostname == "example.com"
            return FakeTlsSocket()

    monkeypatch.setattr(backend_module.ssl, "create_default_context", lambda: FakeContext())
    monkeypatch.setattr(backend_module.socket, "create_connection", lambda address, timeout: FakeRawSocket())

    output = backend_module.Api.tls(object(), "example.com")
    result = json.loads(output)
    assert result["verified"] is True
    assert result["protocol"] == "TLSv1.3"
    assert result["certificate"]["serial_number"] == "1234"
    assert len(result["certificate"]["sha256"]) == 64
