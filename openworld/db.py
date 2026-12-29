"""SQLite persistence for jobs, investigations, entities and observations."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _loads(value: str | None, fallback: Any = None) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 30000")
        return con

    def initialize(self) -> None:
        with self.connect() as con:
            con.execute("PRAGMA journal_mode = WAL")
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    worker TEXT NOT NULL DEFAULT 'io',
                    status TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT 'Queued',
                    payload_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    investigation_id TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    FOREIGN KEY(investigation_id) REFERENCES investigations(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS investigations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS entities (
                    id TEXT PRIMARY KEY,
                    investigation_id TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    value TEXT NOT NULL,
                    normalized_value TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    UNIQUE(investigation_id, entity_type, normalized_value),
                    FOREIGN KEY(investigation_id) REFERENCES investigations(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS observations (
                    id TEXT PRIMARY KEY,
                    investigation_id TEXT NOT NULL,
                    entity_id TEXT,
                    job_id TEXT,
                    source TEXT NOT NULL,
                    source_url TEXT,
                    collected_at TEXT NOT NULL,
                    confidence TEXT NOT NULL DEFAULT 'unrated',
                    data_json TEXT NOT NULL,
                    FOREIGN KEY(investigation_id) REFERENCES investigations(id) ON DELETE CASCADE,
                    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE SET NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS relationships (
                    id TEXT PRIMARY KEY,
                    investigation_id TEXT NOT NULL,
                    source_entity_id TEXT NOT NULL,
                    target_entity_id TEXT NOT NULL,
                    relationship_type TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    UNIQUE(investigation_id, source_entity_id, target_entity_id, relationship_type),
                    FOREIGN KEY(investigation_id) REFERENCES investigations(id) ON DELETE CASCADE,
                    FOREIGN KEY(source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(target_entity_id) REFERENCES entities(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_entities_investigation ON entities(investigation_id, entity_type);
                CREATE INDEX IF NOT EXISTS idx_observations_investigation ON observations(investigation_id, collected_at DESC);
                CREATE INDEX IF NOT EXISTS idx_relationships_investigation ON relationships(investigation_id);
                """
            )
            # Resolve the circular reference in jobs -> investigations after both tables exist.
            con.execute("PRAGMA user_version = 1")

    # ---------- Jobs ----------
    def create_job(self, kind: str, worker: str, payload: dict, investigation_id: str | None) -> str:
        job_id = str(uuid.uuid4())
        now = utc_now()
        with self.connect() as con:
            con.execute(
                """INSERT INTO jobs
                   (id, kind, worker, status, progress, message, payload_json, investigation_id, created_at)
                   VALUES (?, ?, ?, 'queued', 0, 'Queued', ?, ?, ?)""",
                (job_id, kind, worker, _json(payload), investigation_id, now),
            )
            # Keep a bounded local job history without deleting queued/running jobs.
            con.execute(
                """DELETE FROM jobs WHERE status IN ('completed','failed','cancelled')
                   AND id NOT IN (SELECT id FROM jobs WHERE status IN ('completed','failed','cancelled')
                                  ORDER BY created_at DESC LIMIT 250)"""
            )
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {"status", "progress", "message", "result_json", "error", "started_at", "finished_at", "cancel_requested"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        if "progress" in updates:
            updates["progress"] = max(0.0, min(100.0, float(updates["progress"])))
        sql = ", ".join(f"{key} = ?" for key in updates)
        with self.connect() as con:
            con.execute(f"UPDATE jobs SET {sql} WHERE id = ?", (*updates.values(), job_id))

    def get_job(self, job_id: str) -> dict | None:
        with self.connect() as con:
            row = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job_dict(row) if row else None

    def list_jobs(self, limit: int = 100) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 250)),)).fetchall()
        return [self._job_dict(row) for row in rows]

    def queued_jobs(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC").fetchall()
        return [self._job_dict(row) for row in rows]

    @staticmethod
    def _job_dict(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["payload"] = _loads(data.pop("payload_json", None), {})
        data["result"] = _loads(data.pop("result_json", None), None)
        data["cancel_requested"] = bool(data.get("cancel_requested"))
        return data

    # ---------- Investigations ----------
    def create_investigation(self, title: str, summary: str = "") -> dict:
        investigation_id = str(uuid.uuid4())
        now = utc_now()
        with self.connect() as con:
            con.execute(
                "INSERT INTO investigations(id, title, summary, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (investigation_id, title.strip(), summary.strip(), now, now),
            )
        return self.get_investigation(investigation_id)  # type: ignore[return-value]

    def list_investigations(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute(
                """SELECT i.*,
                          (SELECT COUNT(*) FROM entities e WHERE e.investigation_id=i.id) AS entity_count,
                          (SELECT COUNT(*) FROM observations o WHERE o.investigation_id=i.id) AS observation_count
                   FROM investigations i ORDER BY i.updated_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_investigation(self, investigation_id: str) -> dict | None:
        with self.connect() as con:
            inv = con.execute("SELECT * FROM investigations WHERE id=?", (investigation_id,)).fetchone()
            if not inv:
                return None
            entities = con.execute("SELECT * FROM entities WHERE investigation_id=? ORDER BY entity_type, value", (investigation_id,)).fetchall()
            observations = con.execute("SELECT * FROM observations WHERE investigation_id=? ORDER BY collected_at DESC", (investigation_id,)).fetchall()
            relationships = con.execute("SELECT * FROM relationships WHERE investigation_id=? ORDER BY created_at DESC", (investigation_id,)).fetchall()
        return {
            **dict(inv),
            "entities": [{**dict(row), "metadata": _loads(row["metadata_json"], {})} for row in entities],
            "observations": [{**dict(row), "data": _loads(row["data_json"], {})} for row in observations],
            "relationships": [{**dict(row), "metadata": _loads(row["metadata_json"], {})} for row in relationships],
        }

    def delete_investigation(self, investigation_id: str) -> bool:
        with self.connect() as con:
            cur = con.execute("DELETE FROM investigations WHERE id=?", (investigation_id,))
        return cur.rowcount > 0

    # ---------- Evidence ingestion ----------
    def ingest_job_result(self, job_id: str, investigation_id: str, kind: str, result: dict) -> None:
        now = utc_now()
        source = kind
        source_urls = result.get("source_urls") or []
        source_url = result.get("source_url") or result.get("primary_source") or (source_urls[0] if source_urls else None)
        entity_ids: dict[tuple[str, str], str] = {}
        with self.connect() as con:
            for entity in result.get("entities", []):
                entity_type = str(entity.get("type", "unknown"))[:80]
                value = str(entity.get("value", "")).strip()[:1000]
                if not value:
                    continue
                normalized = value.lower()
                entity_id = str(uuid.uuid4())
                con.execute(
                    """INSERT INTO entities(id, investigation_id, entity_type, value, normalized_value, metadata_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(investigation_id, entity_type, normalized_value) DO UPDATE SET
                         metadata_json=excluded.metadata_json""",
                    (entity_id, investigation_id, entity_type, value, normalized, _json(entity.get("metadata", {})), now),
                )
                row = con.execute(
                    "SELECT id FROM entities WHERE investigation_id=? AND entity_type=? AND normalized_value=?",
                    (investigation_id, entity_type, normalized),
                ).fetchone()
                if row:
                    entity_ids[(entity_type, normalized)] = row["id"]

            primary = result.get("primary_entity") or {}
            primary_key = (str(primary.get("type", "")).lower(), str(primary.get("value", "")).lower())
            entity_id = entity_ids.get(primary_key)
            con.execute(
                """INSERT INTO observations(id, investigation_id, entity_id, job_id, source, source_url,
                       collected_at, confidence, data_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), investigation_id, entity_id, job_id, source, source_url, now,
                 str(result.get("confidence", "unrated")), _json(result)),
            )

            for relation in result.get("relationships", []):
                left = (str(relation.get("source_type", "")).lower(), str(relation.get("source", "")).lower())
                right = (str(relation.get("target_type", "")).lower(), str(relation.get("target", "")).lower())
                left_id, right_id = entity_ids.get(left), entity_ids.get(right)
                if left_id and right_id and left_id != right_id:
                    con.execute(
                        """INSERT OR IGNORE INTO relationships
                           (id, investigation_id, source_entity_id, target_entity_id, relationship_type, metadata_json, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), investigation_id, left_id, right_id,
                         str(relation.get("type", "related"))[:100], _json(relation.get("metadata", {})), now),
                    )
            con.execute("UPDATE investigations SET updated_at=? WHERE id=?", (now, investigation_id))

    def dashboard_stats(self) -> dict:
        with self.connect() as con:
            jobs = con.execute("SELECT COUNT(*) AS total, SUM(status='running') AS running, SUM(status='queued') AS queued, SUM(status='failed') AS failed FROM jobs").fetchone()
            investigations = con.execute("SELECT COUNT(*) FROM investigations").fetchone()[0]
            entities = con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            observations = con.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        return {
            "jobs_total": jobs["total"] or 0,
            "jobs_running": jobs["running"] or 0,
            "jobs_queued": jobs["queued"] or 0,
            "jobs_failed": jobs["failed"] or 0,
            "investigations": investigations,
            "entities": entities,
            "observations": observations,
        }

    def export_investigation(self, investigation_id: str) -> dict | None:
        investigation = self.get_investigation(investigation_id)
        if not investigation:
            return None
        investigation["exported_at"] = utc_now()
        investigation["application"] = "OpenWorld"
        investigation["schema_version"] = 1
        return investigation
