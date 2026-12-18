# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import DB_PATH, SCHEMA_PATH


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path or DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection, schema_path: str | Path | None = None) -> None:
    schema = Path(schema_path or SCHEMA_PATH).read_text(encoding="utf-8")
    conn.executescript(schema)
    conn.commit()


def reset_db(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path or DB_PATH)
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    conn = connect(db_path)
    init_db(conn)
    return conn


def insert(conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    cols = list(row)
    sql = "INSERT OR REPLACE INTO %s (%s) VALUES (%s)" % (
        table,
        ",".join(cols),
        ",".join("?" for _ in cols),
    )
    conn.execute(sql, [row[c] for c in cols])


def insert_many(conn: sqlite3.Connection, table: str, rows: Iterable[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        insert(conn, table, row)
        count += 1
    return count


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
    r = conn.execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def scalar(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> Any:
    r = conn.execute(sql, tuple(params)).fetchone()
    return r[0] if r else None


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = [
        "datasets", "evidence", "entities", "signals", "needs", "tenders",
        "wealth_people", "wealth_periods", "a_share_companies", "contacts",
        "chambers", "channels", "gulf_suppliers", "tool_capabilities",
        "research_datasets", "research_sources", "research_runs",
        "analysis_artifacts", "quarantine", "data_gaps", "audit_events",
        # v3 数据中枢
        "source_registry", "crawl_runs", "announcements", "overseas_entities",
        "risk_events", "patents", "job_signals", "mdb_notices",
        "entity_aliases", "entity_links", "stage_events", "demand_scores",
    ]
    out = {}
    for t in tables:
        try:
            out[t] = int(scalar(conn, f'SELECT COUNT(*) FROM "{t}"') or 0)
        except sqlite3.Error:
            out[t] = 0
    return out


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if not r:
        return default
    value = r["value"]
    try:
        return json.loads(value)
    except Exception:
        return value
