"""Evidence provenance and lightweight entity/relationship indexing for cases.

Evidence payloads are stored as compressed immutable snapshots. SHA-256 is
calculated over the original UTF-8 bytes so integrity can be verified later.
"""

from __future__ import annotations

import gzip
import hashlib
import ipaddress
import json
import re
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DOMAIN_RE = re.compile(
    r"(?<![A-Z0-9_@-])(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,63}(?![A-Z0-9_-])",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(
    r"(?<![A-Z0-9.!#$%&'*+/=?^_{|}~-])[A-Z0-9.!#$%&'*+/=?^_{|}~-]+@"
    r"[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+",
    re.IGNORECASE,
)
IPV4_RE = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])")
IPV6_RE = re.compile(r"(?<![0-9A-F:])(?:[0-9A-F]{0,4}:){2,}[0-9A-F:]{0,4}(?![0-9A-F:])", re.I)
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
SENSITIVE_QUERY_KEYS = {
    "access_token", "apikey", "api_key", "auth", "authorization", "code",
    "key", "password", "passwd", "secret", "session", "sessionid", "token",
}


SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    finding_id INTEGER NOT NULL UNIQUE,
    source_tool TEXT NOT NULL,
    source_type TEXT NOT NULL,
    target TEXT NOT NULL,
    target_key TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL,
    content_type TEXT NOT NULL,
    content_encoding TEXT NOT NULL DEFAULT 'gzip',
    content BLOB NOT NULL,
    sha256 TEXT NOT NULL,
    byte_length INTEGER NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_evidence_case_collected
    ON evidence(case_id, collected_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS change_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    source_tool TEXT NOT NULL,
    target TEXT NOT NULL,
    category TEXT NOT NULL,
    change_type TEXT NOT NULL,
    item_key TEXT NOT NULL,
    previous_value TEXT NOT NULL DEFAULT '',
    current_value TEXT NOT NULL DEFAULT '',
    previous_evidence_id INTEGER REFERENCES evidence(id) ON DELETE SET NULL,
    current_evidence_id INTEGER NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    detected_at TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_change_events_case_detected
    ON change_events(case_id, detected_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_change_events_case_tool_target
    ON change_events(case_id, source_tool, target);

CREATE TABLE IF NOT EXISTS entities (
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
CREATE INDEX IF NOT EXISTS idx_entities_case_type
    ON entities(case_id, entity_type, value);

CREATE TABLE IF NOT EXISTS entity_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    evidence_id INTEGER NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    source_tool TEXT NOT NULL,
    UNIQUE(case_id, entity_id, evidence_id)
);
CREATE INDEX IF NOT EXISTS idx_entity_observations_entity
    ON entity_observations(case_id, entity_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_entity_observations_evidence
    ON entity_observations(case_id, evidence_id);

CREATE TABLE IF NOT EXISTS relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    source_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    target_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    relationship_type TEXT NOT NULL,
    evidence_id INTEGER NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    confidence REAL NOT NULL DEFAULT 0.75,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(case_id, source_entity_id, target_entity_id, relationship_type, evidence_id),
    CHECK(source_entity_id <> target_entity_id),
    CHECK(confidence >= 0 AND confidence <= 1)
);
CREATE INDEX IF NOT EXISTS idx_relationships_case
    ON relationships(case_id, relationship_type);

CREATE TABLE IF NOT EXISTS case_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_case_events_case
    ON case_events(case_id, id DESC);
"""


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_schema(db) -> None:
    db.executescript(SCHEMA)
    columns = {row[1] for row in db.execute("PRAGMA table_info(evidence)").fetchall()}
    if "target_key" not in columns:
        db.execute("ALTER TABLE evidence ADD COLUMN target_key TEXT NOT NULL DEFAULT ''")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_evidence_case_tool_target "
        "ON evidence(case_id, source_tool, target_key, id DESC)"
    )
    _backfill_target_keys(db)
    _backfill_entity_observations(db)


def log_event(db, case_id: int, event_type: str, message: str, metadata=None) -> None:
    db.execute(
        "INSERT INTO case_events(case_id,event_type,message,created_at,metadata_json) VALUES(?,?,?,?,?)",
        (
            int(case_id),
            str(event_type)[:80],
            str(message)[:500],
            now_text(),
            json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":")),
        ),
    )



def _target_key(target: str) -> str:
    """Stable target key; retain public query parameters and redact secret values."""
    raw = str(target or "").strip()
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
            host = parsed.hostname.casefold()
            if ":" in host:
                host = f"[{host}]"
            if parsed.port:
                host += f":{parsed.port}"
            query = [
                (key, "[REDACTED]" if key.casefold() in SENSITIVE_QUERY_KEYS else value)
                for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            ]
            return urlunsplit((
                parsed.scheme.lower(), host, parsed.path or "/", urlencode(query), ""
            ))
    except ValueError:
        pass
    return raw.rstrip(".").casefold()


def _backfill_target_keys(db) -> None:
    rows = db.execute("SELECT id,target FROM evidence WHERE target_key=''").fetchall()
    for row in rows:
        db.execute("UPDATE evidence SET target_key=? WHERE id=?", (_target_key(row["target"]), int(row["id"])))


def _decode_evidence_row(row) -> str | None:
    if not _verified(row):
        return None
    try:
        payload = bytes(row["content"])
        raw = gzip.decompress(payload) if row["content_encoding"] == "gzip" else payload
        return raw.decode("utf-8", errors="replace")
    except (OSError, EOFError, TypeError, ValueError, KeyError):
        return None


def _safe_preview(value, limit: int = 1800) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…"


def _snapshot_records(tool: str, target: str, output: str):
    """Build stable comparable records from a successful collector result.

    Absence is only represented as not_observed for complete record-set sources.
    It is never treated as proof that a record was deleted.
    """
    records: dict[str, str] = {}
    absence_meaningful = False

    if tool == "dns":
        addresses = set()
        for candidate in IPV4_RE.findall(output) + IPV6_RE.findall(output):
            try:
                addresses.add(str(ipaddress.ip_address(candidate.strip("[](),;."))))
            except ValueError:
                continue
        if not addresses:
            return None
        records = {"address|" + value: value for value in addresses}
        return "DNS address", records, True

    if tool == "subdomains":
        raw = str(output or "").strip()
        if not raw or any(token in raw.casefold() for token in ("traceback", "exception:", "error:")):
            return None
        root = str(target or "").casefold().rstrip(".")
        hosts = {
            value.casefold().rstrip(".")
            for value in DOMAIN_RE.findall(raw)
            if value.casefold().rstrip(".").endswith("." + root)
        }
        records = {"subdomain|" + value: value for value in hosts}
        return "Subdomain", records, True

    if tool == "headers":
        raw = str(output or "")
        status = re.search(r"(?im)^status:\s*(\d{3})\s*$", raw)
        if not status:
            return None
        headers = {}
        for line in raw.splitlines():
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            name = name.strip().casefold()
            if not re.fullmatch(r"[a-z0-9!#$%&'*+.^_|~-]{1,100}", name):
                continue
            if name in {"set-cookie", "set-cookie2", "authorization", "proxy-authorization"}:
                value = "[REDACTED]"
            else:
                value = " ".join(value.split())
                if value.lower().startswith(("http://", "https://")):
                    value = safe_source_url(value) or "[URL]"
                elif "?" in value:
                    parsed_value = urlsplit(value)
                    safe_query = [
                        (key, "[REDACTED]" if key.casefold() in SENSITIVE_QUERY_KEYS else item)
                        for key, item in parse_qsl(parsed_value.query, keep_blank_values=True)
                    ]
                    value = urlunsplit((
                        parsed_value.scheme, parsed_value.netloc, parsed_value.path,
                        urlencode(safe_query), parsed_value.fragment,
                    ))
            headers["header|" + name] = _safe_preview(value, 1000)
        headers["response|status"] = status.group(1)
        return "HTTP header", headers, True

    if tool == "page":
        crawl = _page_payload(output)
        if not crawl or crawl.get("status") != "completed":
            return None
        pages = crawl.get("pages") if isinstance(crawl.get("pages"), list) else []
        for page in pages[:250]:
            if not isinstance(page, dict) or not page.get("url") or page.get("error"):
                continue
            page_url = str(page.get("url"))
            text_value = " ".join(str(page.get("text") or "").split())
            html_value = str(page.get("html") or "")
            links = sorted({
                str(item) for item in (page.get("links") or [])[:500]
                if isinstance(item, str) and item.startswith(("http://", "https://"))
            })
            summary = {
                "url": page_url,
                "status": int(page.get("status") or 0),
                "title": str(page.get("title") or "")[:400],
                "text_sha256": hashlib.sha256(text_value.encode("utf-8")).hexdigest(),
                "html_sha256": hashlib.sha256(html_value.encode("utf-8")).hexdigest(),
                "links_sha256": hashlib.sha256(
                    json.dumps(links, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                ).hexdigest(),
                "text_preview": _safe_preview(text_value, 700),
                "link_count": len(links),
                "truncated": bool(page.get("truncated")),
            }
            safe_page_url = safe_source_url(page_url) or page_url
            summary["url"] = safe_page_url
            records["page|" + safe_page_url] = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
        if not records:
            return None
        return "Page", records, False

    if tool == "tls":
        try:
            data = json.loads(output)
        except (TypeError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("certificate"), dict):
            return None
        certificate = data["certificate"]
        records = {
            "certificate|leaf_sha256": str(certificate.get("sha256") or ""),
            "certificate|serial_number": str(certificate.get("serial_number") or ""),
            "certificate|subject": json.dumps(certificate.get("subject") or [], sort_keys=True, ensure_ascii=False),
            "certificate|issuer": json.dumps(certificate.get("issuer") or [], sort_keys=True, ensure_ascii=False),
            "certificate|not_before": str(certificate.get("not_before") or ""),
            "certificate|not_after": str(certificate.get("not_after") or ""),
            "certificate|subject_alt_names": json.dumps(certificate.get("subject_alt_names") or [], sort_keys=True, ensure_ascii=False),
            "connection|verified": str(bool(data.get("verified"))).lower(),
            "connection|protocol": str(data.get("protocol") or ""),
            "connection|cipher": str(data.get("cipher") or ""),
        }
        return "TLS certificate", records, False

    return None


def _record_snapshot_changes(
    db, case_id: int, tool: str, target: str, target_key: str,
    output: str, evidence_id: int, detected_at: str,
) -> int:
    current = _snapshot_records(tool, target, output)
    if current is None:
        return 0
    category, current_records, absence_meaningful = current
    previous_rows = db.execute(
        """
        SELECT id,content_encoding,content,sha256,byte_length
        FROM evidence
        WHERE case_id=? AND source_tool=? AND target_key=? AND id<?
        ORDER BY id DESC LIMIT 50
        """,
        (int(case_id), str(tool), target_key, int(evidence_id)),
    ).fetchall()
    previous = None
    previous_records = None
    for candidate in previous_rows:
        previous_output = _decode_evidence_row(candidate)
        if previous_output is None:
            continue
        prior = _snapshot_records(tool, target, previous_output)
        if prior is None:
            continue
        previous = candidate
        _, previous_records, _ = prior
        break
    if previous is None or previous_records is None:
        return 0

    changes = []
    for key in sorted(set(previous_records) | set(current_records)):
        old_value = previous_records.get(key, "")
        new_value = current_records.get(key, "")
        if key not in previous_records:
            changes.append((key, "added", "", new_value))
        elif key not in current_records:
            if absence_meaningful:
                changes.append((key, "not_observed", old_value, ""))
        elif old_value != new_value:
            changes.append((key, "changed", old_value, new_value))

    count = 0
    for key, change_type, old_value, new_value in changes[:600]:
        item_key = key.split("|", 1)[-1]
        note = (
            "Present in this successful snapshot." if change_type == "added" else
            "Present in the previous snapshot but not observed in this successful snapshot; this does not confirm deletion."
            if change_type == "not_observed" else
            "The observed value differs between the two successful snapshots."
        )
        db.execute(
            """
            INSERT INTO change_events(
                case_id,source_tool,target,category,change_type,item_key,
                previous_value,current_value,previous_evidence_id,current_evidence_id,
                detected_at,note,metadata_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                int(case_id), str(tool), _safe_preview(safe_source_url(target) or target, 1000), category,
                change_type, _safe_preview(item_key, 1200),
                _safe_preview(old_value), _safe_preview(new_value),
                int(previous["id"]), int(evidence_id), detected_at, note,
                json.dumps({"source_tool": tool, "target_key": target_key}, separators=(",", ":")),
            ),
        )
        count += 1

    if count:
        log_event(
            db, case_id, "changes_detected",
            f"{count} change(s) detected in {tool} snapshot for {_safe_preview(target, 120)}.",
            {"evidence_id": evidence_id, "previous_evidence_id": int(previous["id"]), "change_count": count},
        )
    return count


def safe_source_url(value: str) -> str:
    raw = str(value or "").strip()
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return ""
        host = parsed.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        if parsed.port:
            host += f":{parsed.port}"
        query = []
        for key, item in parse_qsl(parsed.query, keep_blank_values=True):
            query.append((key, "[REDACTED]" if key.casefold() in SENSITIVE_QUERY_KEYS else item))
        return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", urlencode(query), ""))
    except ValueError:
        return ""


def _entity_key(entity_type: str, value: str) -> str:
    value = str(value or "").strip()
    if entity_type == "email":
        return value.casefold()
    if entity_type == "domain":
        return value.rstrip(".").encode("idna").decode("ascii").casefold()
    if entity_type == "ip":
        return str(ipaddress.ip_address(value.strip("[]")))
    if entity_type == "url":
        parsed = urlsplit(value)
        host = (parsed.hostname or "").casefold()
        if ":" in host:
            host = f"[{host}]"
        if parsed.port:
            host += f":{parsed.port}"
        return urlunsplit((parsed.scheme.casefold(), host, parsed.path or "/", parsed.query, ""))
    return value.casefold()


def _add_entity(found: dict, entity_type: str, value: str) -> None:
    raw = str(value or "").strip().strip(".,;()[]{}<>")
    if not raw or len(raw) > 4096:
        return
    try:
        key = _entity_key(entity_type, raw)
    except (ValueError, UnicodeError):
        return
    if key:
        found.setdefault((entity_type, key), raw)


def _add_url_and_host(found: dict, value: str) -> None:
    raw = str(value or "").strip().rstrip(".,;)]}")
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return
        if parsed.username is not None or parsed.password is not None:
            return
        _add_entity(found, "url", raw)
        host = parsed.hostname.rstrip(".").lower()
        try:
            ipaddress.ip_address(host)
            _add_entity(found, "ip", host)
        except ValueError:
            _add_entity(found, "domain", host)
    except ValueError:
        return


def _scan_text(found: dict, value: str, *, include_urls=True) -> None:
    text = str(value or "")
    if include_urls:
        for match in URL_RE.findall(text)[:150]:
            _add_url_and_host(found, match)
    for match in EMAIL_RE.findall(text)[:150]:
        _add_entity(found, "email", match)
    for match in IPV4_RE.findall(text)[:150]:
        try:
            _add_entity(found, "ip", str(ipaddress.ip_address(match)))
        except ValueError:
            pass
    for match in IPV6_RE.findall(text)[:60]:
        try:
            _add_entity(found, "ip", str(ipaddress.ip_address(match.strip("[](),;."))))
        except ValueError:
            pass
    for match in DOMAIN_RE.findall(text)[:250]:
        candidate = match.rstrip(".").lower()
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            _add_entity(found, "domain", candidate)


def _ensure_entity(db, case_id: int, entity_type: str, value: str, observed_at: str) -> int | None:
    try:
        normalized = _entity_key(entity_type, value)
    except (ValueError, UnicodeError):
        return None
    if not normalized:
        return None
    db.execute(
        """
        INSERT INTO entities(case_id,entity_type,value,normalized_value,first_seen,last_seen,observations)
        VALUES(?,?,?,?,?,?,1)
        ON CONFLICT(case_id,entity_type,normalized_value) DO UPDATE SET
            last_seen=excluded.last_seen,
            observations=entities.observations+1
        """,
        (case_id, entity_type, value, normalized, observed_at, observed_at),
    )
    row = db.execute(
        "SELECT id FROM entities WHERE case_id=? AND entity_type=? AND normalized_value=?",
        (case_id, entity_type, normalized),
    ).fetchone()
    return int(row[0]) if row else None


def _page_payload(output: str):
    try:
        value = json.loads(output)
        return value if isinstance(value, dict) else None
    except (TypeError, ValueError):
        return None


def save_finding_evidence(db, case_id: int, finding_id: int, tool: str, target: str, output: str) -> int:
    observed_at = now_text()
    raw = str(output or "").encode("utf-8", errors="replace")
    digest = hashlib.sha256(raw).hexdigest()
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    source_url = safe_source_url(target)
    source_type = (
        "url_crawl" if tool == "page" else
        "http_response" if tool == "headers" else
        "tls_certificate" if tool == "tls" else "lookup_result"
    )
    content_type = "application/json" if tool in {"page", "tls"} else "text/plain; charset=utf-8"
    metadata = {
        "collection_method": f"OpenWorld {tool} module",
        "source_tool": tool,
        "target": target,
        "source_url": source_url,
        "content_sha256": digest,
        "encoding": "UTF-8",
    }
    target_key = _target_key(str(target))
    metadata["target_key"] = target_key
    cursor = db.execute(
        """
        INSERT INTO evidence(
            case_id,finding_id,source_tool,source_type,target,target_key,source_url,collected_at,
            content_type,content_encoding,content,sha256,byte_length,metadata_json
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            case_id, finding_id, tool, source_type, str(target), target_key, source_url, observed_at,
            content_type, "gzip", compressed, digest, len(raw),
            json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
        ),
    )
    evidence_id = int(cursor.lastrowid)
    _record_snapshot_changes(
        db, case_id, str(tool), str(target), target_key, str(output),
        evidence_id, observed_at,
    )
    log_event(
        db, case_id, "evidence_collected",
        f"Evidence OW-E{evidence_id} collected from {tool}.",
        {"evidence_id": evidence_id, "finding_id": finding_id, "sha256": digest},
    )

    found: dict[tuple[str, str], str] = {}
    _add_url_and_host(found, target)
    try:
        ipaddress.ip_address(str(target).strip("[]"))
        _add_entity(found, "ip", str(target).strip("[]"))
    except ValueError:
        if "://" not in str(target) and "/" not in str(target):
            _add_entity(found, "domain", target)

    crawl = _page_payload(output) if tool == "page" else None
    if crawl:
        for page in crawl.get("pages", [])[:250]:
            if not isinstance(page, dict):
                continue
            _add_url_and_host(found, page.get("url", ""))
            _scan_text(found, page.get("text", ""), include_urls=False)
            _scan_text(found, page.get("html", ""), include_urls=True)
            for link in page.get("links", [])[:100]:
                _add_url_and_host(found, link)
        for edge in crawl.get("edges", [])[:1000]:
            if isinstance(edge, list) and len(edge) == 2:
                _add_url_and_host(found, edge[0])
                _add_url_and_host(found, edge[1])
    else:
        _scan_text(found, output)

    entity_ids: dict[tuple[str, str], int] = {}
    for (entity_type, normalized), value in list(found.items())[:600]:
        entity_id = _ensure_entity(db, case_id, entity_type, value, observed_at)
        if entity_id:
            entity_ids[(entity_type, normalized)] = entity_id

    for observed_entity_id in set(entity_ids.values()):
        db.execute(
            """
            INSERT OR IGNORE INTO entity_observations(
                case_id,entity_id,evidence_id,observed_at,source_tool
            ) VALUES(?,?,?,?,?)
            """,
            (case_id, observed_entity_id, evidence_id, observed_at, tool),
        )

    def entity_id(entity_type: str, value: str):
        try:
            key = _entity_key(entity_type, value)
        except (ValueError, UnicodeError):
            return None
        return entity_ids.get((entity_type, key))

    relations: list[tuple[str, str, str, float]] = []
    if tool == "page" and crawl:
        for page in crawl.get("pages", [])[:250]:
            if not isinstance(page, dict):
                continue
            page_url = str(page.get("url") or "")
            page_id = entity_id("url", page_url)
            try:
                host = urlsplit(page_url).hostname or ""
            except ValueError:
                host = ""
            host_id = entity_id("domain", host) or entity_id("ip", host)
            if page_id and host_id:
                relations.append((page_url, host, "hosted_on", 0.95))
            for link in page.get("links", [])[:100]:
                if page_id and entity_id("url", link):
                    relations.append((page_url, str(link), "links_to", 0.95))
            page_text = str(page.get("text") or "") + " " + str(page.get("html") or "")
            for email in EMAIL_RE.findall(page_text)[:30]:
                if page_id and entity_id("email", email):
                    relations.append((page_url, email, "mentions_email", 0.85))
        for edge in crawl.get("edges", [])[:1000]:
            if isinstance(edge, list) and len(edge) == 2:
                relations.append((str(edge[0]), str(edge[1]), "links_to", 0.95))
    elif tool == "dns":
        source_id = entity_id("domain", target) or entity_id("ip", target)
        for address in IPV4_RE.findall(output) + IPV6_RE.findall(output):
            try:
                normalized_ip = str(ipaddress.ip_address(address.strip("[](),;.")))
            except ValueError:
                continue
            if source_id and entity_id("ip", normalized_ip):
                relations.append((target, normalized_ip, "resolves_to", 0.9))
    elif tool == "subdomains":
        parent_id = entity_id("domain", target)
        root = str(target).casefold().rstrip(".")
        for candidate in DOMAIN_RE.findall(output):
            child = candidate.casefold().rstrip(".")
            if parent_id and child.endswith("." + root) and entity_id("domain", child):
                relations.append((root, child, "has_subdomain", 0.95))
    elif tool == "whois":
        source_id = entity_id("domain", target)
        for line in output.splitlines():
            if line.casefold().startswith("nameserver:"):
                for server in DOMAIN_RE.findall(line):
                    if source_id and entity_id("domain", server):
                        relations.append((target, server, "uses_nameserver", 0.9))
    elif tool == "mail":
        source_id = entity_id("domain", target)
        for line in output.splitlines():
            if "exchanger" in line.casefold():
                for server in DOMAIN_RE.findall(line):
                    if source_id and entity_id("domain", server):
                        relations.append((target, server, "has_mx", 0.9))

    for source, destination, relation_type, confidence in relations[:1500]:
        source_key = destination_key = None
        for candidate_type in ("url", "domain", "ip", "email"):
            source_key = source_key or entity_id(candidate_type, source)
            destination_key = destination_key or entity_id(candidate_type, destination)
        if not source_key or not destination_key or source_key == destination_key:
            continue
        db.execute(
            """
            INSERT OR IGNORE INTO relationships(
                case_id,source_entity_id,target_entity_id,relationship_type,
                evidence_id,confidence,created_at,metadata_json
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                case_id, source_key, destination_key, relation_type, evidence_id,
                confidence, observed_at,
                json.dumps({"evidence_id": evidence_id, "source_tool": tool}, separators=(",", ":")),
            ),
        )
    return evidence_id


def _verified(row) -> bool:
    try:
        payload = bytes(row["content"])
        raw = gzip.decompress(payload) if row["content_encoding"] == "gzip" else payload
        return len(raw) == int(row["byte_length"]) and hashlib.sha256(raw).hexdigest() == row["sha256"]
    except (OSError, EOFError, TypeError, ValueError, KeyError):
        return False


def load_case_intelligence(db, case_id: int) -> dict:
    evidence_rows = db.execute(
        """
        SELECT id,source_tool,source_type,target,source_url,collected_at,sha256,byte_length,
               content_encoding,content
        FROM evidence WHERE case_id=? ORDER BY collected_at DESC,id DESC
        """,
        (case_id,),
    ).fetchall()
    evidence = []
    for row in evidence_rows:
        evidence.append({
            "id": int(row["id"]),
            "ref": f"OW-E{int(row['id'])}",
            "source_tool": row["source_tool"],
            "source_type": row["source_type"],
            "target": row["target"],
            "source_url": row["source_url"],
            "collected_at": row["collected_at"],
            "sha256": row["sha256"],
            "byte_length": int(row["byte_length"]),
            "integrity": "verified" if _verified(row) else "failed",
        })

    entity_rows = db.execute(
        """
        SELECT e.id,e.entity_type,e.value,e.first_seen,e.last_seen,e.observations,
               (SELECT COUNT(*) FROM entity_observations eo
                WHERE eo.case_id=e.case_id AND eo.entity_id=e.id) AS evidence_count,
               (SELECT COUNT(*) FROM relationships r
                WHERE r.case_id=e.case_id
                  AND (r.source_entity_id=e.id OR r.target_entity_id=e.id)) AS relationship_count
        FROM entities e WHERE e.case_id=?
        ORDER BY e.entity_type,e.value COLLATE NOCASE
        """,
        (case_id,),
    ).fetchall()
    entities = [dict(row) for row in entity_rows]

    relation_rows = db.execute(
        """
        SELECT r.id,r.relationship_type,r.confidence,r.evidence_id,
               s.id AS source_id,s.entity_type AS source_type,s.value AS source_value,
               t.id AS target_id,t.entity_type AS target_type,t.value AS target_value,
               r.created_at
        FROM relationships r
        JOIN entities s ON s.id=r.source_entity_id
        JOIN entities t ON t.id=r.target_entity_id
        WHERE r.case_id=?
        ORDER BY r.relationship_type,s.value COLLATE NOCASE,t.value COLLATE NOCASE
        """,
        (case_id,),
    ).fetchall()
    relationships = [dict(row) for row in relation_rows]


    change_rows = db.execute(
        """
        SELECT c.id,c.source_tool,c.target,c.category,c.change_type,c.item_key,
               c.previous_value,c.current_value,c.previous_evidence_id,c.current_evidence_id,
               c.detected_at,c.note,
               CASE WHEN c.previous_evidence_id IS NULL THEN ''
                    ELSE 'OW-E' || c.previous_evidence_id END AS previous_evidence_ref,
               'OW-E' || c.current_evidence_id AS current_evidence_ref
        FROM change_events c
        WHERE c.case_id=?
        ORDER BY c.detected_at DESC,c.id DESC
        LIMIT 1000
        """,
        (case_id,),
    ).fetchall()
    changes = [dict(row) for row in change_rows]
    event_rows = db.execute(
        """
        SELECT id,event_type,message,created_at,metadata_json
        FROM case_events WHERE case_id=? ORDER BY id DESC LIMIT 60
        """,
        (case_id,),
    ).fetchall()
    events = []
    for row in event_rows:
        item = dict(row)
        try:
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        except ValueError:
            item["metadata"] = {}
            item.pop("metadata_json", None)
        events.append(item)

    return {
        "evidence": evidence,
        "entities": entities,
        "relationships": relationships,
        "events": events,
        "entity_count": len(entities),
        "relationship_count": len(relationships),
        "evidence_count": len(evidence),
        "changes": changes,
        "change_count": len(changes),
        "change_added_count": sum(1 for item in changes if item["change_type"] == "added"),
        "change_changed_count": sum(1 for item in changes if item["change_type"] == "changed"),
        "change_not_observed_count": sum(1 for item in changes if item["change_type"] == "not_observed"),
    }


def entity_detail(db, case_id: int, entity_id: int) -> dict:
    """Return an entity and the case-scoped evidence and relationships supporting it."""
    entity = db.execute(
        """
        SELECT id,case_id,entity_type,value,first_seen,last_seen,observations
        FROM entities WHERE case_id=? AND id=?
        """,
        (int(case_id), int(entity_id)),
    ).fetchone()
    if not entity:
        raise ValueError("Entity was not found in the selected case.")

    observation_rows = db.execute(
        """
        SELECT e.id,e.source_tool,e.target,e.collected_at,e.sha256,e.byte_length,
               e.content_encoding,e.content
        FROM entity_observations eo
        JOIN evidence e ON e.id=eo.evidence_id AND e.case_id=eo.case_id
        WHERE eo.case_id=? AND eo.entity_id=?
        ORDER BY e.collected_at DESC,e.id DESC
        """,
        (int(case_id), int(entity_id)),
    ).fetchall()
    evidence = [{
        "id": int(row["id"]),
        "ref": f"OW-E{int(row['id'])}",
        "source_tool": row["source_tool"],
        "target": row["target"],
        "collected_at": row["collected_at"],
        "sha256": row["sha256"],
        "byte_length": int(row["byte_length"]),
        "integrity": "verified" if _verified(row) else "failed",
    } for row in observation_rows]

    relation_rows = db.execute(
        """
        SELECT r.id,r.relationship_type,r.confidence,r.evidence_id,r.created_at,
               s.id AS source_id,s.entity_type AS source_type,s.value AS source_value,
               t.id AS target_id,t.entity_type AS target_type,t.value AS target_value
        FROM relationships r
        JOIN entities s ON s.id=r.source_entity_id
        JOIN entities t ON t.id=r.target_entity_id
        WHERE r.case_id=? AND (r.source_entity_id=? OR r.target_entity_id=?)
        ORDER BY r.created_at DESC,r.id DESC
        """,
        (int(case_id), int(entity_id), int(entity_id)),
    ).fetchall()
    return {
        "entity": dict(entity),
        "evidence": evidence,
        "relationships": [dict(row) for row in relation_rows],
    }


def _backfill_entity_observations(db) -> None:
    """Associate legacy evidence with entities already extracted before this table existed."""
    pending = db.execute(
        """
        SELECT e.id,e.case_id,e.source_tool,e.target,e.collected_at,e.content_encoding,e.content,
               e.sha256,e.byte_length
        FROM evidence e
        WHERE NOT EXISTS (
            SELECT 1 FROM entity_observations eo
            WHERE eo.case_id=e.case_id AND eo.evidence_id=e.id
        )
        ORDER BY e.id
        """
    ).fetchall()
    for evidence in pending:
        if not _verified(evidence):
            continue
        try:
            payload = bytes(evidence["content"])
            raw = gzip.decompress(payload) if evidence["content_encoding"] == "gzip" else payload
            searchable = raw.decode("utf-8", errors="replace").casefold()
        except (OSError, EOFError, TypeError, ValueError):
            continue
        target = str(evidence["target"] or "").casefold()
        entities = db.execute(
            "SELECT id,value,normalized_value FROM entities WHERE case_id=?",
            (int(evidence["case_id"]),),
        ).fetchall()
        for entity in entities:
            value = str(entity["normalized_value"] or entity["value"] or "").casefold()
            if not value:
                continue
            if value in target or value in searchable:
                db.execute(
                    """
                    INSERT OR IGNORE INTO entity_observations(
                        case_id,entity_id,evidence_id,observed_at,source_tool
                    ) VALUES(?,?,?,?,?)
                    """,
                    (
                        int(evidence["case_id"]), int(entity["id"]), int(evidence["id"]),
                        str(evidence["collected_at"]),
                        str(evidence["source_tool"]),
                    ),
                )


def evidence_detail(db, case_id: int, evidence_id: int) -> dict:
    row = db.execute(
        """
        SELECT id,source_tool,source_type,target,source_url,collected_at,content_type,
               content_encoding,content,sha256,byte_length,metadata_json
        FROM evidence WHERE case_id=? AND id=?
        """,
        (case_id, evidence_id),
    ).fetchone()
    if not row:
        raise ValueError("Evidence was not found in the selected case.")
    verified = _verified(row)
    try:
        payload = bytes(row["content"])
        raw = gzip.decompress(payload) if row["content_encoding"] == "gzip" else payload
        content = raw.decode("utf-8", errors="replace")
    except (OSError, EOFError, TypeError, ValueError):
        content = ""
        verified = False
    max_preview = 4 * 1024 * 1024
    truncated = len(content) > max_preview
    if truncated:
        content = content[:max_preview]
    try:
        metadata = json.loads(row["metadata_json"] or "{}")
    except ValueError:
        metadata = {}
    return {
        "id": int(row["id"]),
        "ref": f"OW-E{int(row['id'])}",
        "source_tool": row["source_tool"],
        "source_type": row["source_type"],
        "target": row["target"],
        "source_url": row["source_url"],
        "collected_at": row["collected_at"],
        "content_type": row["content_type"],
        "sha256": row["sha256"],
        "byte_length": int(row["byte_length"]),
        "integrity": "verified" if verified else "failed",
        "truncated": truncated,
        "metadata": metadata,
        "content": content,
    }
