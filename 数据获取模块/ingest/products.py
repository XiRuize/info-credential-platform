# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

from 数据分析模块.core.db import insert
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, stable_id
from .common import register_dataset, source_meta


def ingest_channels(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("existing_channels")
    path = src["path"]
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    register_dataset(conn, "existing_channels", rows=0, sheet="channels.json",
                     fields=["name", "line", "group", "category", "detail", "sources", "verification", "role"])
    rows = 0
    for role, key in (("channel", "channels"), ("excluded", "excluded")):
        for item in data.get(key, []):
            evidence_id = writer.add(
                "existing_channels", source_file=path, sheet=key, row_no=None,
                captured_at=src["captured_at"], reliability=clean_text(item.get("verification")),
                excerpt=f"{item.get('name')} · {item.get('line')} · {clean_text(item.get('verification'))}",
                raw=item,
            )
            insert(conn, "channels", {
                "channel_id": stable_id("chn", role, item.get("id") or item.get("name"), length=12),
                "name": clean_text(item.get("name")),
                "line": clean_text(item.get("line")),
                "group_name": clean_text(item.get("group")),
                "category": clean_text(item.get("category")),
                "detail": clean_text(item.get("detail"))[:2000],
                "scale": clean_text(item.get("scale"))[:1000],
                "qualification": clean_text(item.get("qualification"))[:1000],
                "overseas": clean_text(item.get("overseas"))[:1000],
                "finance": clean_text(item.get("finance"))[:1000],
                "contact": clean_text(item.get("contact"))[:800],
                "sources_json": json.dumps(item.get("sources") or [], ensure_ascii=False),
                "verification": clean_text(item.get("verification")),
                "role": role, "reason": clean_text(item.get("reason"))[:1500],
                "notes": clean_text(item.get("notes"))[:1000], "evidence_id": evidence_id,
            })
            rows += 1
    stats = {
        "rows": rows,
        "channels": int(conn.execute("SELECT COUNT(*) FROM channels WHERE role='channel'").fetchone()[0]),
        "excluded": int(conn.execute("SELECT COUNT(*) FROM channels WHERE role='excluded'").fetchone()[0]),
    }
    seal_dataset(conn, writer, "existing_channels", stats)
    return stats
