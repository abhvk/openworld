import html, json, re, shutil, sqlite3, subprocess, urllib.parse, urllib.request
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock

from openworld.config import DATA_DIR
from openworld.case_intelligence import (
    ensure_schema, evidence_detail as read_evidence_detail, entity_detail as read_entity_detail,
    load_case_intelligence, log_event, save_finding_evidence,
    update_entity_verification, update_relationship_review, set_relationship_active,
    create_manual_relationship, merge_entities as merge_case_entities,
    undo_entity_merge as undo_case_entity_merge,
)

DB = DATA_DIR / "cases.sqlite3"
LEGACY_DB = Path(__file__).resolve().parent / "cases.sqlite3"
_MIGRATION_LOCK = Lock()
NAME = re.compile(r"\b(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[a-z0-9-]+\.)+[a-z]{2,})\b", re.I)


def _prepare_database():
    database = Path(DB)
    database.parent.mkdir(parents=True, exist_ok=True)
    with _MIGRATION_LOCK:
        legacy = Path(LEGACY_DB)
        if database.exists():
            with sqlite3.connect(database, timeout=15) as check:
                result = check.execute("PRAGMA quick_check").fetchone()
            if not result or result[0] != "ok":
                raise sqlite3.DatabaseError("The persistent case database failed its integrity check.")
            return
        if not legacy.is_file() or legacy.resolve() == database.resolve():
            return
        temporary = database.with_suffix(database.suffix + ".migrating")
        shutil.copy2(legacy, temporary)
        try:
            with sqlite3.connect(temporary, timeout=15) as check:
                result = check.execute("PRAGMA quick_check").fetchone()
            if not result or result[0] != "ok":
                raise sqlite3.DatabaseError("The existing case database failed its integrity check.")
            temporary.replace(database)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise


@contextmanager
def _database():
    _prepare_database()
    with closing(sqlite3.connect(DB, timeout=20)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=20000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY, case_id INT, tool TEXT, target TEXT, output TEXT, found TEXT)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS case_terms("
            "id INTEGER PRIMARY KEY, case_id INT NOT NULL, term TEXT NOT NULL, "
            "term_key TEXT NOT NULL, pinned TEXT NOT NULL, UNIQUE(case_id, term_key))"
        )
        ensure_schema(db)
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise


def query(sql, args=()):
    with _database() as db:
        return db.execute(sql, args).fetchall()


def related(tool, target, output):
    if tool in ("dns", "subdomains"):
        lines = output.splitlines()
    elif tool == "whois":
        lines = [line for line in output.splitlines() if line.startswith("nameserver:")]
    elif tool == "mail":
        lines = [line for line in output.splitlines() if "exchanger" in line.lower()]
    else:
        return []
    found = {match.lower() for line in lines for match in NAME.findall(line)}
    if tool == "dns":
        found |= {line.strip() for line in lines if ":" in line}
    return sorted(found - {target.lower()})[:40]


def _highlight_text(value, terms):
    value = str(value or "")
    active = [str(term) for term in terms if str(term)]
    if not value or not active:
        return html.escape(value)
    pattern = re.compile("|".join(re.escape(term) for term in sorted(active, key=len, reverse=True)), re.I)
    pieces, cursor = [], 0
    for match in pattern.finditer(value):
        pieces.append(html.escape(value[cursor:match.start()]))
        pieces.append("<mark>" + html.escape(match.group(0)) + "</mark>")
        cursor = match.end()
    pieces.append(html.escape(value[cursor:]))
    return "".join(pieces)


class Cases:
    def subdomains(self, target):
        from backend import clean
        domain = clean(target)
        url = "https://crt.sh/?output=json&q=" + urllib.parse.quote("%." + domain)
        request = urllib.request.Request(url, headers={"User-Agent": "OpenWorld/0.3"})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
        names = {name.lower().removeprefix("*.") for row in data for name in row.get("name_value", "").split("\n")}
        return "\n".join(sorted(name for name in names if name.endswith("." + domain))) or "None found"

    def mail(self, target):
        from backend import clean
        domain, out = clean(target), []
        for kind, name in (("mx", domain), ("txt", domain), ("txt", "_dmarc." + domain)):
            done = subprocess.run(
                ["nslookup", f"-type={kind}", name], capture_output=True, encoding="oem",
                errors="replace", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (done.stdout or "") + (done.stderr or "")
            out.append(f"--- {kind.upper()} {name} ---\n{output.strip()}")
        return "\n\n".join(out)

    def cases(self):
        return [{"id": row[0], "name": row[1]} for row in query("SELECT id, name FROM cases ORDER BY name")]

    def new_case(self, name):
        name = str(name or "").strip()[:80]
        if not name:
            raise ValueError("Enter a case name")
        query("INSERT OR IGNORE INTO cases(name) VALUES (?)", (name,))
        case_id = query("SELECT id FROM cases WHERE name=?", (name,))[0][0]
        with _database() as db:
            log_event(db, case_id, "case_created", f"Investigation case '{name}' created.")
        return case_id

    def save(self, case_id, tool, target, output):
        if not int(case_id or 0):
            return None
        found_at = datetime.now().isoformat(sep=" ", timespec="seconds")
        with _database() as db:
            cursor = db.execute(
                "INSERT INTO findings(case_id, tool, target, output, found) VALUES (?,?,?,?,?)",
                (int(case_id), tool, target, str(output), found_at),
            )
            finding_id = int(cursor.lastrowid)
            evidence_id = save_finding_evidence(
                db, int(case_id), finding_id, str(tool), str(target), str(output)
            )
        return {"finding_id": finding_id, "evidence_id": evidence_id}

    def pinned_terms(self, case_id):
        case_id = int(case_id or 0)
        if not case_id:
            return []
        return [row[0] for row in query(
            "SELECT term FROM case_terms WHERE case_id=? ORDER BY term_key", (case_id,)
        )]

    def pin_term(self, case_id, term):
        case_id = int(case_id or 0)
        value = str(term or "").strip()
        if not case_id:
            raise ValueError("Select an investigation case before pinning a word.")
        if not value or len(value) > 80 or any(ord(char) < 32 for char in value):
            raise ValueError("Enter a word or phrase between 1 and 80 characters.")
        if not query("SELECT id FROM cases WHERE id=?", (case_id,)):
            raise ValueError("The selected case no longer exists.")
        before = query("SELECT id FROM case_terms WHERE case_id=? AND term_key=?", (case_id, value.casefold()))
        query(
            "INSERT OR IGNORE INTO case_terms(case_id, term, term_key, pinned) VALUES (?,?,?,?)",
            (case_id, value, value.casefold(), datetime.now().isoformat(sep=" ", timespec="seconds")),
        )
        if not before:
            with _database() as db:
                log_event(db, case_id, "watchword_added", f"Pinned investigation term: {value}")
        return self.pinned_terms(case_id)

    def unpin_term(self, case_id, term):
        case_id = int(case_id or 0)
        value = str(term or "").strip()
        if not case_id or not value:
            return self.pinned_terms(case_id)
        removed = query("DELETE FROM case_terms WHERE case_id=? AND term_key=?", (case_id, value.casefold()))
        if removed:
            with _database() as db:
                log_event(db, case_id, "watchword_removed", f"Removed investigation term: {value}")
        return self.pinned_terms(case_id)

    def case(self, case_id):
        case_id = int(case_id or 0)
        rows = query("SELECT tool, target, output, found FROM findings WHERE case_id=? ORDER BY id DESC", (case_id,))
        terms = self.pinned_terms(case_id)
        links = {
            (target.lower(), related_target)
            for tool, target, output, _ in rows
            for related_target in related(tool, target, output)
        }
        pages_by_url = {}
        for tool, _, output, _ in rows:
            if tool != "page":
                continue
            try:
                crawl = json.loads(output)
            except (TypeError, ValueError):
                continue
            if not isinstance(crawl, dict):
                continue
            for edge in crawl.get("edges", []):
                if isinstance(edge, list) and len(edge) == 2:
                    links.add((str(edge[0]), str(edge[1])))
            for page in crawl.get("pages", []):
                if not isinstance(page, dict) or not page.get("url"):
                    continue
                searchable = (str(page.get("text") or "") + " " + str(page.get("html") or "")).casefold()
                item = dict(page)
                item["matches"] = [term for term in terms if term.casefold() in searchable]
                if item["url"] not in pages_by_url:
                    pages_by_url[item["url"]] = item

        pages = sorted(pages_by_url.values(), key=lambda item: (int(item.get("depth") or 0), item.get("url", "")))
        with _database() as db:
            intelligence = load_case_intelligence(db, case_id)
        links.update(
            (str(item["source_value"]), str(item["target_value"]))
            for item in intelligence["relationships"]
        )
        findings = []
        for tool, target, output, found in rows:
            item = dict(zip(("tool", "target", "output", "found"), (tool, target, output, found)))
            if tool == "page":
                try:
                    crawl = json.loads(output)
                    item["pages_crawled"] = int(crawl.get("pages_crawled", 0))
                    item["max_depth"] = int(crawl.get("max_depth", 3))
                    item["output"] = f"{item['pages_crawled']} page(s) collected through depth {item['max_depth']}."
                except (TypeError, ValueError, AttributeError):
                    item["pages_crawled"] = 0
                    item["max_depth"] = 3
                    item["output"] = "URL crawl result could not be parsed."
            findings.append(item)
        return {
            "findings": findings,
            "links": sorted(links)[:500],
            "pinned_terms": terms,
            "pages": pages,
            "matched_pages": sum(1 for page in pages if page.get("matches")),
            **intelligence,
        }

    def evidence_detail(self, case_id, evidence_id):
        case_id = int(case_id or 0)
        evidence_id = int(evidence_id or 0)
        if not case_id or not evidence_id:
            raise ValueError("Select a case and evidence item.")
        with _database() as db:
            return read_evidence_detail(db, case_id, evidence_id)

    def entity_detail(self, case_id, entity_id):
        case_id = int(case_id or 0)
        entity_id = int(entity_id or 0)
        if not case_id or not entity_id:
            raise ValueError("Select a case and entity.")
        with _database() as db:
            return read_entity_detail(db, case_id, entity_id)


    def set_entity_verification(self, case_id, entity_id, status, note=""):
        case_id = int(case_id or 0)
        entity_id = int(entity_id or 0)
        if not case_id or not entity_id:
            raise ValueError("Select a case and entity.")
        with _database() as db:
            return update_entity_verification(db, case_id, entity_id, status, note)

    def set_relationship_verification(self, case_id, relationship_id, status, note=""):
        case_id = int(case_id or 0)
        relationship_id = int(relationship_id or 0)
        if not case_id or not relationship_id:
            raise ValueError("Select a case and relationship.")
        with _database() as db:
            return update_relationship_review(db, case_id, relationship_id, status, note)

    def set_relationship_active(self, case_id, relationship_id, active):
        case_id = int(case_id or 0)
        relationship_id = int(relationship_id or 0)
        if not case_id or not relationship_id:
            raise ValueError("Select a case and relationship.")
        with _database() as db:
            return set_relationship_active(db, case_id, relationship_id, bool(active))

    def create_manual_relationship(self, case_id, source_entity_id, target_entity_id,
                                   relationship_type, evidence_id, note=""):
        case_id = int(case_id or 0)
        if not case_id:
            raise ValueError("Select an investigation case.")
        with _database() as db:
            return create_manual_relationship(
                db, case_id, source_entity_id, target_entity_id,
                relationship_type, evidence_id, note,
            )

    def merge_entities(self, case_id, source_entity_id, target_entity_id):
        case_id = int(case_id or 0)
        if not case_id:
            raise ValueError("Select an investigation case.")
        with _database() as db:
            return merge_case_entities(db, case_id, source_entity_id, target_entity_id)

    def undo_entity_merge(self, case_id, merge_id):
        case_id = int(case_id or 0)
        merge_id = int(merge_id or 0)
        if not case_id or not merge_id:
            raise ValueError("Select a merge history record.")
        with _database() as db:
            return undo_case_entity_merge(db, case_id, merge_id)

    def export(self, case_id):
        found = query("SELECT name FROM cases WHERE id=?", (case_id,))
        if not found:
            raise ValueError("The selected case no longer exists.")
        name = found[0][0]
        data = self.case(case_id)
        terms = data["pinned_terms"]
        body = []
        body.append("<h2>Pinned words and phrases</h2><p>" +
                    (", ".join(html.escape(term) for term in terms) if terms else "None") + "</p>")
        for item in data["findings"]:
            if item["tool"] == "page":
                count = int(item.get("pages_crawled", 0))
                depth = int(item.get("max_depth", 3))
                body.append(
                    f"<h2>URL crawl: {html.escape(item['target'])}</h2>"
                    f"<p>{count} page(s) collected through depth {depth} · {html.escape(item['found'])}</p>"
                )
            else:
                body.append(
                    f"<h2>{html.escape(item['tool'])}: {html.escape(item['target'])}</h2>"
                    f"<p>{html.escape(item['found'])}</p><pre>{html.escape(item['output'])}</pre>"
                )
        body.append(f"<h2>Evidence vault · {len(data.get('evidence', []))}</h2><table border='1' cellpadding='6' cellspacing='0'><tr><th>Reference</th><th>Source</th><th>Target</th><th>Collected</th><th>SHA-256</th><th>Integrity</th></tr>")
        for item in data.get("evidence", []):
            body.append(
                "<tr><td>" + html.escape(item["ref"]) + "</td><td>" +
                html.escape(item["source_tool"]) + "</td><td>" +
                html.escape(item["target"]) + "</td><td>" +
                html.escape(item["collected_at"]) + "</td><td><code>" +
                html.escape(item["sha256"]) + "</code></td><td>" +
                html.escape(item["integrity"]) + "</td></tr>"
            )
        body.append("</table>")
        body.append(f"<h2>Entity register · {len(data.get('entities', []))}</h2><table border='1' cellpadding='6' cellspacing='0'><tr><th>Type</th><th>Entity</th><th>Review status</th><th>Review note</th><th>Merged into</th><th>Observations</th><th>First seen</th><th>Last seen</th></tr>")
        for item in data.get("entities", []):
            body.append(
                "<tr><td>" + html.escape(item["entity_type"]) + "</td><td>" +
                html.escape(item["value"]) + "</td><td>" +
                html.escape(item.get("verification_status", "unverified")) + "</td><td>" +
                html.escape(item.get("verification_note", "")) + "</td><td>" +
                html.escape(item.get("merged_into_value") or "") + "</td><td>" +
                str(item["observations"]) + "</td><td>" +
                html.escape(item["first_seen"]) + "</td><td>" +
                html.escape(item["last_seen"]) + "</td></tr>"
            )
        body.append("</table>")
        body.append(f"<h2>Relationships · {len(data.get('relationships', []))}</h2><table border='1' cellpadding='6' cellspacing='0'><tr><th>Source</th><th>Relationship</th><th>Target</th><th>Evidence</th><th>Confidence</th><th>Review status</th><th>Origin</th><th>Active</th></tr>")
        for item in data.get("relationships", []):
            body.append(
                "<tr><td>" + html.escape(item["source_value"]) + "</td><td>" +
                html.escape(item["relationship_type"]) + "</td><td>" +
                html.escape(item["target_value"]) + "</td><td>OW-E" +
                str(item["evidence_id"]) + "</td><td>" +
                f"{float(item['confidence']):.0%}" + "</td><td>" +
                html.escape(item.get("verification_status", "unverified")) + "</td><td>" +
                html.escape(item.get("origin", "inferred")) + "</td><td>" +
                ("Yes" if item.get("is_active") else "No") + "</td></tr>"
            )
        body.append("</table>")

        body.append(f"<h2>Entity merge audit · {len(data.get('merge_history', []))}</h2><table border='1' cellpadding='6' cellspacing='0'><tr><th>Source alias</th><th>Canonical entity</th><th>Merged at</th><th>Undone at</th><th>Status</th></tr>")
        for item in data.get("merge_history", []):
            body.append(
                "<tr><td>" + html.escape(item["source_value"]) + "</td><td>" +
                html.escape(item["target_value"]) + "</td><td>" +
                html.escape(item["merged_at"]) + "</td><td>" +
                html.escape(item.get("undone_at") or "") + "</td><td>" +
                ("Undone" if item.get("undone_at") else "Active") + "</td></tr>"
            )
        body.append("</table>")
        body.append(f"<h2>Crawled pages · {len(data['pages'])}</h2>")
        for page in data["pages"]:
            title = html.escape(str(page.get("title") or page.get("url") or "Untitled page"))
            url = str(page.get("url") or "")
            safe_url = html.escape(url, quote=True)
            hits = ", ".join(html.escape(term) for term in page.get("matches", [])) or "No pinned-word match"
            body.append(
                f"<article><h3>{title}</h3><p><a href=\"{safe_url}\">{html.escape(url)}</a></p>"
                f"<p>Depth {int(page.get('depth') or 0)} · HTTP {int(page.get('status') or 0)} · "
                f"Matches: {hits}</p><h4>Extracted text</h4>"
                f"<pre>{_highlight_text(page.get('text', ''), terms)}</pre>"
                f"<details><summary>Collected HTML source</summary>"
                f"<pre>{_highlight_text(page.get('html', ''), terms)}</pre></details></article>"
            )
        folder = Path.home() / "Downloads"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"OpenWorld-case-{case_id}-{datetime.now():%Y%m%d-%H%M%S}.html"
        path.write_text(
            "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<title>{html.escape(name)}</title><h1>{html.escape(name)}</h1>{''.join(body)}",
            encoding="utf-8"
        )
        return str(path)
