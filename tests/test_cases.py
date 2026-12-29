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
