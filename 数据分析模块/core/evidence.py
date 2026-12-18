# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .config import CAPTURE_TIME
from .db import utc_now
from .normalize import canonical_json, clean_text, sha256_text


class EvidenceWriter:
    """Append-only evidence writer plus a tamper-evident hash chain."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def add(
        self,
        dataset_id: str,
        *,
        source_file: str,
        sheet: str = "",
        row_no: int | None = None,
        url: str = "",
        captured_at: str | None = None,
        excerpt: str = "",
        raw: Any = None,
        reliability: str = "",
    ) -> str:
        raw_text = raw if isinstance(raw, str) else canonical_json(raw)
        content_hash = sha256_text(raw_text)
        evidence_id = "EV_%s_%s" % (dataset_id.replace("_", "")[:12], content_hash[:14])
        self.conn.execute(
            """
            INSERT OR IGNORE INTO evidence(evidence_id,dataset_id,source_file,sheet,row_no,url,
              captured_at,excerpt,raw_json,content_sha256,reliability,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                evidence_id, dataset_id, source_file, sheet, row_no, url,
                captured_at or CAPTURE_TIME, clean_text(excerpt)[:1200], raw_text,
                content_hash, reliability, utc_now(),
            ),
        )
        return evidence_id

    def append_audit(
        self,
        *,
        actor: str,
        action: str,
        object_type: str,
        object_id: str,
        payload: Any,
        occurred_at: str | None = None,
    ) -> str:
        prev = self.conn.execute(
            "SELECT chain_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = prev["chain_hash"] if prev else "GENESIS"
        payload_text = canonical_json(payload)
        payload_hash = sha256_text(payload_text)
        chain_hash = sha256_text("%s|%s" % (prev_hash, payload_hash))
        event_id = "AUD_%s_%s" % (sha256_text(chain_hash)[:10], chain_hash[:10])
        self.conn.execute(
            """
            INSERT INTO audit_events(event_id,occurred_at,actor,action,object_type,object_id,
              payload_json,prev_hash,payload_hash,chain_hash)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            """,
            (
                event_id, occurred_at or utc_now(), actor, action, object_type, object_id,
                payload_text, prev_hash, payload_hash, chain_hash,
            ),
        )
        return event_id

    def dataset_digest(self, dataset_id: str) -> tuple[str, int]:
        hashes = [
            r["content_sha256"]
            for r in self.conn.execute(
                "SELECT content_sha256 FROM evidence WHERE dataset_id=? ORDER BY content_sha256",
                (dataset_id,),
            ).fetchall()
        ]
        digest = sha256_text("|".join(hashes)) if hashes else sha256_text("")
        return digest, len(hashes)

    def verify_chain(self, verify_evidence: bool = True) -> dict[str, Any]:
        prev_hash = "GENESIS"
        checked = 0
        problems = []
        for row in self.conn.execute("SELECT * FROM audit_events ORDER BY seq"):
            checked += 1
            payload_hash = sha256_text(row["payload_json"])
            chain_hash = sha256_text("%s|%s" % (prev_hash, payload_hash))
            if row["prev_hash"] != prev_hash:
                problems.append("seq %s prev_hash 不匹配" % row["seq"])
            if row["payload_hash"] != payload_hash:
                problems.append("seq %s payload_hash 被修改" % row["seq"])
            if row["chain_hash"] != chain_hash:
                problems.append("seq %s chain_hash 被修改" % row["seq"])
            prev_hash = row["chain_hash"]
        digest_checked = 0
        evidence_checked = 0
        if verify_evidence:
            for ev in self.conn.execute("SELECT evidence_id,raw_json,content_sha256 FROM evidence"):
                evidence_checked += 1
                if sha256_text(ev["raw_json"] or "") != ev["content_sha256"]:
                    problems.append("evidence %s 内容哈希不匹配" % ev["evidence_id"])
            for ds in self.conn.execute(
                "SELECT dataset_id,evidence_digest FROM datasets WHERE evidence_digest IS NOT NULL"
            ):
                digest, n = self.dataset_digest(ds["dataset_id"])
                digest_checked += 1
                if digest != ds["evidence_digest"]:
                    problems.append("dataset %s 证据摘要不匹配" % ds["dataset_id"])
        return {
            "ok": not problems,
            "events_checked": checked,
            "datasets_checked": digest_checked,
            "evidence_checked": evidence_checked,
            "problems": problems,
            "last_hash": prev_hash,
        }


def seal_dataset(conn: sqlite3.Connection, writer: EvidenceWriter, dataset_id: str, stats: dict[str, Any]) -> str:
    digest, count = writer.dataset_digest(dataset_id)
    event_id = writer.append_audit(
        actor="compass-ingest",
        action="dataset.seal",
        object_type="dataset",
        object_id=dataset_id,
        payload={"dataset_id": dataset_id, "evidence_count": count, "evidence_digest": digest, **stats},
    )
    conn.execute(
        "UPDATE datasets SET evidence_digest=?, audit_event_id=?, rows=COALESCE(?, rows) WHERE dataset_id=?",
        (digest, event_id, stats.get("rows"), dataset_id),
    )
    return event_id
