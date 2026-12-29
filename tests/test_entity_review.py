
import pytest

import cases as case_module
from cases import Cases


def make_store(tmp_path, monkeypatch):
    monkeypatch.setattr(case_module, "DB", tmp_path / "cases.sqlite3")
    monkeypatch.setattr(case_module, "LEGACY_DB", tmp_path / "missing-legacy.sqlite3")
    store = Cases()
    return store, store.new_case("Entity review")


def test_entities_start_unverified_and_review_is_case_scoped(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.10")
    entity = next(item for item in store.case(case_id)["entities"] if item["value"] == "example.com")
    assert entity["verification_status"] == "unverified"

    reviewed = store.set_entity_verification(case_id, entity["id"], "confirmed", "Owner verified from case evidence.")
    assert reviewed["verification_status"] == "confirmed"
    data = store.case(case_id)
    assert data["verified_entity_count"] == 1
    assert next(item for item in data["entities"] if item["id"] == entity["id"])["verification_note"] == "Owner verified from case evidence."

    second_case = store.new_case("Separate review")
    with pytest.raises(ValueError, match="not found"):
        store.set_entity_verification(second_case, entity["id"], "confirmed", "Should not cross cases.")
    with pytest.raises(ValueError, match="Unverified"):
        store.set_entity_verification(case_id, entity["id"], "approved", "")


def test_relationships_can_be_confirmed_disputed_removed_and_restored(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.10")
    relation = store.case(case_id)["relationships"][0]
    reviewed = store.set_relationship_verification(case_id, relation["id"], "confirmed", "Verified against the saved DNS response.")
    assert reviewed["verification_status"] == "confirmed"

    reviewed = store.set_relationship_verification(case_id, relation["id"], "disputed", "The record is stale.")
    assert reviewed["verification_status"] == "disputed"

    store.set_relationship_active(case_id, relation["id"], False)
    data = store.case(case_id)
    assert data["relationship_count"] == 0
    removed = next(item for item in data["relationships"] if item["id"] == relation["id"])
    assert removed["is_active"] == 0

    store.set_relationship_active(case_id, relation["id"], True)
    restored = next(item for item in store.case(case_id)["relationships"] if item["id"] == relation["id"])
    assert restored["is_active"] == 1
    assert restored["verification_status"] == "disputed"
    assert restored["verification_note"] == "The record is stale."


def test_manual_relationship_requires_case_evidence_and_is_confirmed(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    evidence_id = data["evidence"][0]["id"]

    created = store.create_manual_relationship(
        case_id, source["id"], target["id"], "managed_by",
        evidence_id, "The case evidence supports this relationship.",
    )
    relationship = next(item for item in store.case(case_id)["relationships"] if item["id"] == created["relationship_id"])
    assert relationship["verification_status"] == "confirmed"
    assert relationship["origin"] == "manual"
    assert relationship["evidence_id"] == evidence_id

    second_case = store.new_case("Other case")
    with pytest.raises(ValueError, match="selected case"):
        store.create_manual_relationship(second_case, source["id"], target["id"], "managed_by", evidence_id)


def test_duplicate_suggestions_are_review_only_and_type_scoped(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    with case_module._database() as db:
        from openworld.case_intelligence import _ensure_entity, now_text
        observed = now_text()
        first = _ensure_entity(db, case_id, "domain", "acmeinternationalgroup.example.com", observed)
        second = _ensure_entity(db, case_id, "domain", "acmeinternationagroup.example.com", observed)
        third = _ensure_entity(db, case_id, "email", "admin@differentdomain.com", observed)
    suggestions = store.case(case_id)["duplicate_suggestions"]
    assert any(
        {item["entity_a_id"], item["entity_b_id"]} == {first, second}
        for item in suggestions
    )
    assert all(item["entity_a_type"] == "domain" for item in suggestions)
    assert not any(third in {item["entity_a_id"], item["entity_b_id"]} for item in suggestions)


def test_merge_retains_source_provenance_rewires_links_and_can_be_undone(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    source_relationship = next(
        item for item in data["relationships"]
        if item["source_id"] == source["id"] and item["relationship_type"] == "resolves_to"
    )
    store.set_entity_verification(case_id, source["id"], "confirmed", "Reviewed alias.")

    merged = store.merge_entities(case_id, source["id"], target["id"])
    after = store.case(case_id)
    alias = next(item for item in after["entities"] if item["id"] == source["id"])
    canonical = next(item for item in after["entities"] if item["id"] == target["id"])
    assert alias["merged_into_id"] == target["id"]
    assert canonical["evidence_count"] == 2
    assert next(item for item in after["relationships"] if item["id"] == source_relationship["id"])["is_active"] == 0
    assert any(
        item["source_id"] == target["id"] and item["target_value"] == "192.0.2.10" and item["is_active"] == 1
        for item in after["relationships"]
    )
    assert any(item["id"] == merged["merge_id"] for item in after["merge_history"])

    undone = store.undo_entity_merge(case_id, merged["merge_id"])
    restored = store.case(case_id)
    restored_source = next(item for item in restored["entities"] if item["id"] == source["id"])
    restored_target = next(item for item in restored["entities"] if item["id"] == target["id"])
    assert restored_source["merged_into_id"] is None
    assert restored_source["verification_status"] == "confirmed"
    assert restored_target["evidence_count"] == 1
    assert next(item for item in restored["relationships"] if item["id"] == source_relationship["id"])["is_active"] == 1
    assert next(item for item in restored["merge_history"] if item["id"] == merged["merge_id"])["can_undo"] is False
    with pytest.raises(ValueError, match="already been undone"):
        store.undo_entity_merge(case_id, merged["merge_id"])


def test_merge_coalesces_duplicate_relationships_and_undo_restores_both_records(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    ip_entity = next(item for item in data["entities"] if item["value"] == "192.0.2.10")
    source_link = next(item for item in data["relationships"] if item["source_id"] == source["id"])
    source_evidence = next(item for item in data["evidence"] if item["target"] == "alpha.example.com")
    target_link = store.create_manual_relationship(
        case_id, target["id"], ip_entity["id"], "resolves_to",
        source_evidence["id"], "Pre-existing canonical edge",
    )
    store.set_relationship_verification(case_id, source_link["id"], "disputed", "Contradictory observation.")

    merged = store.merge_entities(case_id, source["id"], target["id"])
    merged_link = next(item for item in store.case(case_id)["relationships"] if item["id"] == target_link["relationship_id"])
    assert merged_link["is_active"] == 1
    assert merged_link["verification_status"] == "disputed"

    store.undo_entity_merge(case_id, merged["merge_id"])
    restored = store.case(case_id)["relationships"]
    assert next(item for item in restored if item["id"] == source_link["id"])["is_active"] == 1
    restored_target_link = next(item for item in restored if item["id"] == target_link["relationship_id"])
    assert restored_target_link["verification_status"] == "confirmed"
    assert restored_target_link["is_active"] == 1
    assert restored_target_link["verification_note"] == "Pre-existing canonical edge"


def test_merge_rejects_different_types_and_cross_case_entities(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "example.com", "192.0.2.10")
    data = store.case(case_id)
    domain = next(item for item in data["entities"] if item["entity_type"] == "domain")
    ip_entity = next(item for item in data["entities"] if item["entity_type"] == "ip")
    other_case = store.new_case("Other case")

    with pytest.raises(ValueError, match="same type"):
        store.merge_entities(case_id, domain["id"], ip_entity["id"])
    with pytest.raises(ValueError, match="Both entities"):
        store.merge_entities(other_case, domain["id"], ip_entity["id"])


def test_relationship_status_and_merge_operations_are_audited(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    store.set_entity_verification(case_id, source["id"], "disputed", "Needs review.")
    store.set_relationship_verification(case_id, data["relationships"][0]["id"], "confirmed", "Checked.")
    store.merge_entities(case_id, source["id"], target["id"])
    events = store.case(case_id)["events"]
    kinds = {item["event_type"] for item in events}
    assert {"entity_reviewed", "relationship_reviewed", "entities_merged"} <= kinds


def test_legacy_entity_and_relationship_tables_receive_review_columns(tmp_path):
    import sqlite3
    from openworld.case_intelligence import ensure_schema

    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as db:
        db.executescript("""
            CREATE TABLE entities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                entity_type TEXT NOT NULL,
                value TEXT NOT NULL,
                normalized_value TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                observations INTEGER NOT NULL DEFAULT 1,
                attributes_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE(case_id, entity_type, normalized_value)
            );
            CREATE TABLE relationships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                source_entity_id INTEGER NOT NULL,
                target_entity_id INTEGER NOT NULL,
                relationship_type TEXT NOT NULL,
                evidence_id INTEGER NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.75,
                created_at TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE(case_id,source_entity_id,target_entity_id,relationship_type,evidence_id)
            );
        """)
        ensure_schema(db)
        entity_columns = {row[1] for row in db.execute("PRAGMA table_info(entities)")}
        relation_columns = {row[1] for row in db.execute("PRAGMA table_info(relationships)")}
        assert {"verification_status", "verification_note", "verification_updated_at", "merged_into_id"} <= entity_columns
        assert {"verification_status", "verification_note", "verification_updated_at", "is_active", "removed_at", "origin"} <= relation_columns
        indexes = {row[1] for row in db.execute("PRAGMA index_list(relationships)")}
        assert "idx_relationships_case_active" in indexes


def test_new_observations_for_a_merged_alias_attach_to_canonical_entity(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    original_source_count = source["observations"]
    store.merge_entities(case_id, source["id"], target["id"])

    store.save(case_id, "dns", "alpha.example.com", "192.0.2.12")
    refreshed = store.case(case_id)
    alias = next(item for item in refreshed["entities"] if item["id"] == source["id"])
    canonical = next(item for item in refreshed["entities"] if item["id"] == target["id"])
    assert alias["observations"] == original_source_count
    assert canonical["observations"] == 3
    assert canonical["evidence_count"] == 3


def test_canonical_entity_with_existing_aliases_cannot_be_merged_away(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    store.save(case_id, "dns", "gamma.example.com", "192.0.2.12")
    data = store.case(case_id)
    entities = {item["value"]: item for item in data["entities"]}
    store.merge_entities(case_id, entities["alpha.example.com"]["id"], entities["beta.example.com"]["id"])
    with pytest.raises(ValueError, match="already has merged aliases"):
        store.merge_entities(case_id, entities["beta.example.com"]["id"], entities["gamma.example.com"]["id"])


def test_merge_undo_preserves_relationship_review_changes_made_after_merge(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    ip_entity = next(item for item in data["entities"] if item["value"] == "192.0.2.10")
    source_relation = next(item for item in data["relationships"] if item["source_id"] == source["id"])
    source_evidence = next(item for item in data["evidence"] if item["target"] == "alpha.example.com")
    target_relation = store.create_manual_relationship(
        case_id, target["id"], ip_entity["id"], "resolves_to",
        source_evidence["id"], "Existing canonical link",
    )
    merge = store.merge_entities(case_id, source["id"], target["id"])

    store.set_relationship_verification(
        case_id, target_relation["relationship_id"], "disputed", "New review after merge."
    )
    store.undo_entity_merge(case_id, merge["merge_id"])
    relationships = store.case(case_id)["relationships"]
    restored_source = next(item for item in relationships if item["id"] == source_relation["id"])
    preserved_target = next(item for item in relationships if item["id"] == target_relation["relationship_id"])
    assert restored_source["verification_status"] == "disputed"
    assert restored_source["verification_note"] == "New review after merge."
    assert restored_source["is_active"] == 1
    assert preserved_target["verification_status"] == "disputed"
    assert preserved_target["verification_note"] == "New review after merge."


def test_undoing_a_merge_is_blocked_until_newer_merge_is_undone(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    for domain, ip in (
        ("alpha.example.com", "192.0.2.10"),
        ("beta.example.com", "192.0.2.11"),
        ("gamma.example.com", "192.0.2.12"),
    ):
        store.save(case_id, "dns", domain, ip)
    entities = {item["value"]: item for item in store.case(case_id)["entities"]}
    first = store.merge_entities(case_id, entities["alpha.example.com"]["id"], entities["beta.example.com"]["id"])
    second = store.merge_entities(case_id, entities["gamma.example.com"]["id"], entities["beta.example.com"]["id"])

    with pytest.raises(ValueError, match="Undo newer merges"):
        store.undo_entity_merge(case_id, first["merge_id"])
    store.undo_entity_merge(case_id, second["merge_id"])
    store.undo_entity_merge(case_id, first["merge_id"])


def test_merge_undo_preserves_post_merge_review_on_rewired_relationship(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    original = next(item for item in data["relationships"] if item["source_id"] == source["id"])
    merge = store.merge_entities(case_id, source["id"], target["id"])

    after = store.case(case_id)
    clone = next(
        item for item in after["relationships"]
        if item["source_id"] == target["id"] and item["target_value"] == "192.0.2.10"
    )
    store.set_relationship_verification(case_id, clone["id"], "disputed", "Review of rewired edge.")
    store.undo_entity_merge(case_id, merge["merge_id"])

    restored = store.case(case_id)["relationships"]
    original_after = next(item for item in restored if item["id"] == original["id"])
    clone_after = next(item for item in restored if item["id"] == clone["id"])
    assert original_after["verification_status"] == "disputed"
    assert original_after["verification_note"] == "Review of rewired edge."
    assert original_after["is_active"] == 1
    assert clone_after["is_active"] == 0


def test_manual_relationship_rejects_tampered_evidence(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    evidence_id = data["evidence"][0]["id"]
    with case_module._database() as db:
        db.execute("UPDATE evidence SET content=? WHERE id=?", (b"tampered", evidence_id))

    with pytest.raises(ValueError, match="intact, verified evidence"):
        store.create_manual_relationship(case_id, source["id"], target["id"], "managed_by", evidence_id)


def test_removed_relationship_cannot_be_restored_while_endpoint_is_a_merged_alias(tmp_path, monkeypatch):
    store, case_id = make_store(tmp_path, monkeypatch)
    store.save(case_id, "dns", "alpha.example.com", "192.0.2.10")
    store.save(case_id, "dns", "beta.example.com", "192.0.2.11")
    data = store.case(case_id)
    source = next(item for item in data["entities"] if item["value"] == "alpha.example.com")
    target = next(item for item in data["entities"] if item["value"] == "beta.example.com")
    relation = next(item for item in data["relationships"] if item["source_id"] == source["id"])
    merge = store.merge_entities(case_id, source["id"], target["id"])

    with pytest.raises(ValueError, match="Undo the entity merge"):
        store.set_relationship_active(case_id, relation["id"], True)
    store.undo_entity_merge(case_id, merge["merge_id"])
    restored = next(item for item in store.case(case_id)["relationships"] if item["id"] == relation["id"])
    assert restored["is_active"] == 1
