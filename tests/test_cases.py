import json

import cases as case_module
from cases import Cases


def test_case_pinned_terms_match_existing_and_new_url_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    store = Cases()
    case_id = store.new_case("URL review")

    store.save(case_id, "page", "https://example.com/",
               json.dumps({
                   "pages_crawled": 1,
                   "max_depth": 3,
                   "edges": [["https://example.com/", "https://example.com/about"]],
                   "pages": [{
                       "url": "https://example.com/about",
                       "depth": 1,
                       "status": 200,
                       "title": "About",
                       "text": "The Acme project contact is available.",
                       "html": "<html><body><p>Acme project</p></body></html>",
                       "links": [],
                   }],
               }))

    # Pinning after the crawl must re-evaluate already stored HTML and text.
    assert store.pin_term(case_id, "Acme") == ["Acme"]
    data = store.case(case_id)
    assert data["matched_pages"] == 1
    assert data["pages"][0]["matches"] == ["Acme"]
    assert ("https://example.com/", "https://example.com/about") in data["links"]

    # Case terms are case-insensitive and duplicates are not added.
    assert store.pin_term(case_id, "acme") == ["Acme"]
    assert store.unpin_term(case_id, "ACME") == []
    assert store.case(case_id)["matched_pages"] == 0


def test_case_watchwords_are_isolated_per_case(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    store = Cases()
    first = store.new_case("First")
    second = store.new_case("Second")
    store.pin_term(first, "Confidential")
    assert store.pinned_terms(first) == ["Confidential"]
    assert store.pinned_terms(second) == []


def test_saved_findings_create_verifiable_evidence_and_dns_relationships(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "user-data" / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("DNS investigation")

    store.save(case_id, "dns", "example.com", "93.184.216.34\\n2606:2800:220:1:248:1893:25c8:1946")

    data = store.case(case_id)
    assert data["evidence_count"] == 1
    evidence = data["evidence"][0]
    assert evidence["ref"].startswith("OW-E")
    assert evidence["integrity"] == "verified"
    assert evidence["byte_length"] > 0
    assert len(evidence["sha256"]) == 64

    entities = {(item["entity_type"], item["value"]) for item in data["entities"]}
    assert ("domain", "example.com") in entities
    assert ("ip", "93.184.216.34") in entities
    assert any(item["relationship_type"] == "resolves_to" for item in data["relationships"])

    detail = store.evidence_detail(case_id, evidence["id"])
    assert detail["integrity"] == "verified"
    assert "93.184.216.34" in detail["content"]


def test_page_evidence_indexes_urls_domains_emails_and_links(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("Page intelligence")
    crawl = {
        "pages_crawled": 2,
        "max_depth": 1,
        "edges": [["https://example.com/", "https://example.com/about"]],
        "pages": [
            {
                "url": "https://example.com/",
                "depth": 0,
                "status": 200,
                "title": "Home",
                "text": "Contact analyst@example.org for information.",
                "html": "<a href='https://example.com/about'>About</a>",
                "links": ["https://example.com/about"],
            },
            {
                "url": "https://example.com/about",
                "depth": 1,
                "status": 200,
                "title": "About",
                "text": "The Example project.",
                "html": "",
                "links": [],
            },
        ],
    }
    store.save(case_id, "page", "https://example.com/", json.dumps(crawl))

    data = store.case(case_id)
    entities = {(item["entity_type"], item["value"]) for item in data["entities"]}
    assert ("url", "https://example.com/") in entities
    assert ("url", "https://example.com/about") in entities
    assert ("domain", "example.com") in entities
    assert ("email", "analyst@example.org") in entities
    kinds = {item["relationship_type"] for item in data["relationships"]}
    assert "links_to" in kinds
    assert "hosted_on" in kinds
    assert "mentions_email" in kinds


def test_evidence_integrity_failure_is_reported_without_hiding_record(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("Integrity review")
    store.save(case_id, "dns", "example.com", "192.0.2.10")
    evidence_id = store.case(case_id)["evidence"][0]["id"]

    with case_module._database() as db:
        db.execute("UPDATE evidence SET content=? WHERE id=?", (b"tampered", evidence_id))

    data = store.case(case_id)
    assert data["evidence"][0]["integrity"] == "failed"
    assert store.evidence_detail(case_id, evidence_id)["integrity"] == "failed"


def test_evidence_is_scoped_to_its_case(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    first = store.new_case("First")
    second = store.new_case("Second")
    store.save(first, "dns", "example.com", "192.0.2.1")
    evidence_id = store.case(first)["evidence"][0]["id"]

    import pytest
    with pytest.raises(ValueError, match="not found"):
        store.evidence_detail(second, evidence_id)


def test_sensitive_query_values_are_redacted_from_evidence_source_url(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("URL provenance")
    store.save(case_id, "headers", "https://example.com/search?token=secret-value&q=public", "HTTP 200")

    evidence = store.case(case_id)["evidence"][0]
    assert "secret-value" not in evidence["source_url"]
    assert "%5BREDACTED%5D" in evidence["source_url"]


def test_legacy_case_database_is_copied_to_user_data_location(tmp_path, monkeypatch):
    legacy = tmp_path / "old-app" / "cases.sqlite3"
    legacy.parent.mkdir()
    import sqlite3
    with sqlite3.connect(legacy) as db:
        db.execute("CREATE TABLE cases(id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        db.execute("INSERT INTO cases(name) VALUES('Existing investigation')")

    destination = tmp_path / "user-data" / "cases.sqlite3"
    monkeypatch.setattr(case_module, "DB", destination)
    monkeypatch.setattr(case_module, "LEGACY_DB", legacy)

    assert Cases().cases() == [{"id": 1, "name": "Existing investigation"}]
    assert destination.is_file()
    assert legacy.is_file()


def test_entity_detail_maps_entities_to_supporting_evidence_and_relations(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("Entity provenance")
    store.save(case_id, "dns", "example.com", "93.184.216.34")
    snapshot = store.case(case_id)
    ip_entity = next(item for item in snapshot["entities"] if item["value"] == "93.184.216.34")
    domain_entity = next(item for item in snapshot["entities"] if item["value"] == "example.com")
    evidence_id = snapshot["evidence"][0]["id"]

    assert ip_entity["evidence_count"] == 1
    assert ip_entity["relationship_count"] == 1
    detail = store.entity_detail(case_id, ip_entity["id"])
    assert detail["entity"]["id"] == ip_entity["id"]
    assert [item["id"] for item in detail["evidence"]] == [evidence_id]
    assert detail["evidence"][0]["integrity"] == "verified"
    assert detail["relationships"][0]["evidence_id"] == evidence_id
    assert detail["relationships"][0]["source_id"] == domain_entity["id"]

    import pytest
    with pytest.raises(ValueError, match="not found"):
        store.entity_detail(case_id + 1000, ip_entity["id"])


def test_entity_observation_backfill_restores_provenance_for_existing_records(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    case_id = store.new_case("Legacy entity links")
    store.save(case_id, "dns", "example.com", "93.184.216.34")

    with case_module._database() as db:
        db.execute("DELETE FROM entity_observations")

    refreshed = store.case(case_id)
    entity = next(item for item in refreshed["entities"] if item["value"] == "93.184.216.34")
    assert entity["evidence_count"] == 1
    detail = store.entity_detail(case_id, entity["id"])
    assert len(detail["evidence"]) == 1
    assert detail["evidence"][0]["integrity"] == "verified"
