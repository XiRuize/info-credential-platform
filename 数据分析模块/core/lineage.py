# -*- coding: utf-8 -*-
"""Lineage: from a number on the screen back to a byte on disk.

Every derived value in this platform answers three questions in the same shape:

    这个值 → 哪条证据 → 哪个数据集 → 哪次采集 → 哪个 URL/文件 → 什么哈希 → 什么等级

``trace`` returns that chain for one object; ``explain_*`` returns the rule that
fired so a reviewer can disagree with the rule instead of with a black box.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .registry import GRADE_LABEL, grade_of
from .stage import STAGE_LABEL, STAGE_ORDER


def _ev(conn: sqlite3.Connection, evidence_id: str) -> dict[str, Any] | None:
    if not evidence_id:
        return None
    r = conn.execute("SELECT * FROM evidence WHERE evidence_id=?", (evidence_id,)).fetchone()
    return dict(r) if r else None


def _dataset(conn: sqlite3.Connection, dataset_id: str) -> dict[str, Any] | None:
    if not dataset_id:
        return None
    r = conn.execute("SELECT * FROM datasets WHERE dataset_id=?", (dataset_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["grade"] = grade_of(dataset_id)
    d["grade_label"] = GRADE_LABEL.get(d["grade"], "")
    return d


def _crawl(conn: sqlite3.Connection, dataset_id: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM crawl_runs WHERE source_id=? ORDER BY finished_at DESC LIMIT 1",
                     (dataset_id,)).fetchone()
    return dict(r) if r else None


def trace_signal(conn: sqlite3.Connection, signal_id: str) -> dict[str, Any] | None:
    s = conn.execute("SELECT * FROM signals WHERE signal_id=?", (signal_id,)).fetchone()
    if not s:
        return None
    s = dict(s)
    ev = _ev(conn, s.get("evidence_id") or "")
    ds = _dataset(conn, (ev or {}).get("dataset_id") or "")
    cr = _crawl(conn, (ds or {}).get("dataset_id") or "")
    return {
        "object": {"type": "signal", "id": signal_id, "title": s.get("title"),
                   "stage": s.get("stage"), "stage_label": s.get("stage_label"),
                   "action": s.get("action"), "matched": s.get("matched"),
                   "amount": s.get("amount_text"), "country": s.get("country")},
        "evidence": ev,
        "dataset": ds,
        "crawl_run": cr,
        "grade": s.get("source_grade") or (ds or {}).get("grade") or "",
        "grade_label": GRADE_LABEL.get(s.get("source_grade") or (ds or {}).get("grade") or "", ""),
        "replay": (cr or {}).get("snapshots") or "",
        "steps": [
            {"k": "结论", "v": "%s · %s" % (s.get("stage_label") or "-", s.get("action_label") or s.get("action") or "-")},
            {"k": "规则命中", "v": s.get("matched") or "无（按标题语义判定）"},
            {"k": "证据对象", "v": "%s（SHA-256 %s）" % ((ev or {}).get("evidence_id", "-"),
                                                     ((ev or {}).get("content_sha256") or "")[:16])},
            {"k": "原件", "v": (ev or {}).get("url") or (ev or {}).get("source_file") or "-"},
            {"k": "数据集", "v": "%s · %s · 截至 %s" % ((ds or {}).get("name", "-"),
                                                    (ds or {}).get("confidence", "-"),
                                                    (ds or {}).get("as_of", "-"))},
            {"k": "采集批次", "v": "%s · 本批新增 %s 条 / 落地区 %s 条 · 窗口 %s~%s" % (
                (cr or {}).get("run_id", "-"), (cr or {}).get("new_rows", "-"),
                (cr or {}).get("rows", "-"), (cr or {}).get("window_start", "-"),
                (cr or {}).get("window_end", "-"))},
            {"k": "信源等级", "v": GRADE_LABEL.get(s.get("source_grade") or "", "-")},
        ],
    }


def explain_stage(conn: sqlite3.Connection, entity_id: str) -> dict[str, Any]:
    sigs = [dict(r) for r in conn.execute(
        "SELECT signal_id,title,stage,stage_label,action,event_date,country,source_grade,evidence_id "
        "FROM signals WHERE entity_id=? ORDER BY COALESCE(event_date,'') DESC", (entity_id,))]
    e = conn.execute("SELECT name,stage,stage_label FROM entities WHERE entity_id=?", (entity_id,)).fetchone()
    ranked = sorted(sigs, key=lambda s: (-STAGE_ORDER.get(s["stage"], 0), s["event_date"] or ""))
    return {
        "entity": dict(e) if e else None,
        "stage": (dict(e) or {}).get("stage"),
        "stage_label": (dict(e) or {}).get("stage_label"),
        "rule": "取「最近 %d 天内仍有证据」的最高阶段；无新证据的旧阶段只作历史，不推进当前进度" % 540,
        "supporting": ranked[:8],
        "history": [{"date": s["event_date"], "stage": s["stage"], "title": s["title"]}
                    for s in reversed(sigs)][:20],
    }


def explain_demand(conn: sqlite3.Connection, entity_id: str, product_line: str, country: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM demand_scores WHERE entity_id=? AND product_line=? AND country=?",
                     (entity_id, product_line, country)).fetchone()
    if not r:
        return None
    d = dict(r)
    drivers = {}
    try:
        drivers = json.loads(d.get("drivers_json") or "{}")
    except Exception:
        pass
    sigs = [dict(x) for x in conn.execute(
        "SELECT title,event_date,country,amount_text,source_grade FROM signals "
        "WHERE entity_id=? AND (country LIKE ? OR ?='') ORDER BY event_date DESC LIMIT 6",
        (entity_id, "%" + country + "%", country))]
    return {
        "row": {k: d[k] for k in ("entity_id", "product_line", "country", "strength", "band",
                                 "est_low_usd", "est_high_usd", "confidence", "basis")},
        "drivers": drivers,
        "signals": sigs,
        "formula": "强度 = 行业基准 × 阶段调整 × 国别乘数；敞口 = 主体预估敞口 × 该国证据份额",
        "caveat": "敞口为区间估算（is_estimate=1），不构成授信承诺；未披露合同额的主体不计金额。",
    }


def dataset_lineage(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute("SELECT * FROM datasets ORDER BY kind, dataset_id"):
        d = dict(r)
        sid = d["dataset_id"]
        grade = grade_of(sid) if sid in _known_sources() else (d.get("confidence") or "")
        ev = conn.execute("SELECT COUNT(*) c, MIN(captured_at) f, MAX(captured_at) l FROM evidence WHERE dataset_id=?",
                          (sid,)).fetchone()
        cr = _crawl(conn, sid)
        out.append({
            "dataset_id": sid, "name": d["name"], "kind": d["kind"], "rows": d["rows"],
            "as_of": d["as_of"], "captured_at": d["captured_at"],
            "confidence": d["confidence"], "integration_mode": d["integration_mode"],
            "grade": grade if grade.startswith("L") else "",
            "grade_label": GRADE_LABEL.get(grade, "") if grade.startswith("L") else d["confidence"],
            "evidence_count": ev["c"] if ev else 0,
            "evidence_span": [ev["f"] if ev else "", ev["l"] if ev else ""],
            "digest": (d.get("evidence_digest") or "")[:16],
            "audit_event": d.get("audit_event_id") or "",
            "crawl": {"run_id": (cr or {}).get("run_id", ""), "rows": (cr or {}).get("rows", 0),
                      "requests": (cr or {}).get("requests", 0), "status": (cr or {}).get("status", ""),
                      "window": [(cr or {}).get("window_start", ""), (cr or {}).get("window_end", "")],
                      "snapshots": (cr or {}).get("snapshots", "")},
            "notes": d.get("notes") or "",
        })
    return out


def _known_sources() -> set[str]:
    from .registry import BY_ID
    return set(BY_ID)