# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

from 数据分析模块.core.db import insert
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, sha256_file
from .common import register_dataset, source_meta


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("gulf_sourcing")
    path = src["path"]
    register_dataset(conn, "gulf_sourcing", rows=0, sheet="candidate_pool + audit_event",
                     fields=["supplier_name", "country", "category", "source_url", "verification_state"])
    gulf = sqlite3.connect(path)
    gulf.row_factory = sqlite3.Row
    candidates = gulf.execute("SELECT * FROM candidate_pool ORDER BY id").fetchall()
    for r in candidates:
        item = dict(r)
        evidence_id = writer.add(
            "gulf_sourcing", source_file=path, sheet="candidate_pool", row_no=item.get("id"),
            url=clean_text(item.get("source_url")), captured_at=src["captured_at"],
            reliability=clean_text(item.get("evidence")),
            excerpt=f"{item.get('supplier_name')} · {item.get('country')} · {item.get('category')} · {item.get('verification_state')}",
            raw=item,
        )
        insert(conn, "gulf_suppliers", {
            "supplier_id": "gulf_%s" % item.get("id"),
            "name": clean_text(item.get("supplier_name")),
            "name_en": clean_text(item.get("supplier_name_en")),
            "country": clean_text(item.get("country")),
            "category": clean_text(item.get("category")),
            "hs_code_cn10": clean_text(item.get("hs_code_cn10")),
            "hs_code_sa12": clean_text(item.get("hs_code_sa12")),
            "source_kind": clean_text(item.get("source_kind")),
            "source_url": clean_text(item.get("source_url")),
            "verification_state": clean_text(item.get("verification_state")),
            "is_aeo": clean_text(item.get("is_aeo")),
            "notes": clean_text(item.get("notes"))[:1000],
            "fetched_at": clean_text(item.get("source_fetched_at")),
            "evidence_id": evidence_id,
        })
    audit_count = int(gulf.execute("SELECT COUNT(*) FROM audit_event").fetchone()[0])
    refusal_count = int(gulf.execute("SELECT COUNT(*) FROM refusal_record").fetchone()[0])
    certified = int(gulf.execute("SELECT COUNT(*) FROM cert_status").fetchone()[0])
    quote_count = int(gulf.execute("SELECT COUNT(*) FROM quote_compare").fetchone()[0])
    gulf.close()
    stats = {
        "rows": len(candidates),
        "candidate_pool": len(candidates),
        "audit_events": audit_count,
        "refusals": refusal_count,
        "cert_status": certified,
        "quote_compare": quote_count,
    }
    seal_dataset(conn, writer, "gulf_sourcing", stats)
    return stats
