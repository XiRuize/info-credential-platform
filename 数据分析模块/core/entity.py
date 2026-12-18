# -*- coding: utf-8 -*-
"""Entity resolution and group structure.

Three layers matter for a bank:

``group``     the entity that signs the credit agreement (并表主体)
``listed``    the listed vehicle that must disclose (公告可查)
``project``   the SPV / project company that actually imports and pays

Resolution is deterministic: exact code → exact normalized name → alias →
containment against a group name. Every merge is recorded in ``entity_aliases``
with the method that produced it, so a wrong merge can be explained and undone.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import insert, rows, utc_now
from .normalize import clean_text, norm_name, stable_id

GROUP_SUFFIX = ("集团", "股份有限公司", "有限公司", "控股")

RISK_WEIGHTS = {
    "sanction": 45, "dishonest": 35, "execution": 25, "bankruptcy": 30,
    "arbitration": 15, "litigation": 12, "penalty": 10, "guarantee": 5,
}


def build_index(conn: sqlite3.Connection) -> dict[str, str]:
    """alias(normalized) -> entity_id, built from every name we already trust."""
    index: dict[str, str] = {}
    for r in conn.execute("SELECT entity_id,name,ticker FROM entities"):
        if r["name"]:
            index.setdefault(norm_name(r["name"]), r["entity_id"])
    for r in conn.execute("SELECT entity_id,alias FROM entity_aliases"):
        if r["alias"]:
            index.setdefault(norm_name(r["alias"]), r["entity_id"])
    for r in conn.execute("SELECT code,abbr,full_name FROM a_share_companies"):
        if not r["code"]:
            continue
        eid = stable_id("ent", r["code"], length=6)
        if r["abbr"]:
            index.setdefault(norm_name(r["abbr"]), eid)
        if r["full_name"]:
            index.setdefault(norm_name(r["full_name"]), eid)
    return index


def resolve(conn: sqlite3.Connection, name: str, index: dict[str, str] | None = None) -> tuple[str, str]:
    """Return (entity_id, method). Empty id when nothing matches."""
    key = norm_name(name)
    if not key:
        return "", "empty"
    index = index or build_index(conn)
    if key in index:
        return index[key], "exact"
    # 去掉常见后缀再试一次
    for suffix in GROUP_SUFFIX:
        if key.endswith(norm_name(suffix)):
            stem = key[: -len(norm_name(suffix))]
            if stem in index:
                return index[stem], "suffix_stripped"
    # 包含关系：仅当包含串长度 ≥4 且唯一命中，避免"中国"这类通名误并
    cands = {eid for alias, eid in index.items() if len(alias) >= 4 and (alias in key or key in alias)}
    if len(cands) == 1:
        return cands.pop(), "containment"
    return "", "unresolved"


def build_group_links(conn: sqlite3.Connection) -> dict[str, Any]:
    """Link members to groups by name containment, keeping the basis string."""
    groups = rows(conn, "SELECT entity_id,name,is_group FROM entities WHERE is_group=1 OR name LIKE '%集团%'")
    members = rows(conn, "SELECT entity_id,name,ticker FROM entities")
    index = build_index(conn)
    linked = 0
    for g in groups:
        gname = norm_name(g["name"])
        if len(gname) < 3:
            continue
        for m in members:
            if m["entity_id"] == g["entity_id"]:
                continue
            mname = norm_name(m["name"])
            if not mname or len(mname) < len(gname):
                continue
            if gname in mname:
                link_id = stable_id("lk", g["entity_id"], m["entity_id"], length=14)
                insert(conn, "entity_links", {
                    "link_id": link_id, "parent_entity_id": g["entity_id"], "parent_name": g["name"],
                    "child_entity_id": m["entity_id"], "child_name": m["name"],
                    "relation": "group_member", "ownership_pct": "", "country": "中国",
                    "basis": "名称包含：%s ⊂ %s" % (g["name"], m["name"]),
                    "evidence_id": "",
                })
                linked += 1
    # 境外项目主体 → 母公司
    oe = rows(conn, "SELECT oe_id,entity_id,parent_name,name,country,evidence_id FROM overseas_entities")
    for r in oe:
        if not r["entity_id"]:
            continue
        insert(conn, "entity_links", {
            "link_id": stable_id("lk", r["entity_id"], r["oe_id"], length=14),
            "parent_entity_id": r["entity_id"], "parent_name": r["parent_name"],
            "child_entity_id": r["oe_id"], "child_name": r["name"],
            "relation": "project_company", "ownership_pct": "", "country": r["country"],
            "basis": "公告披露的境外主体", "evidence_id": r["evidence_id"],
        })
        linked += 1
    return {"links": linked, "groups": len(groups), "index_aliases": len(index)}


def score_risk(conn: sqlite3.Connection) -> dict[str, Any]:
    """Aggregate risk events into a 0-100 risk score per entity.

    Score is saturating (1 - exp(-sum/60)) so ten small suits do not equal one
    sanction. Level thresholds are explicit and shown in the product.
    """
    import math

    agg: dict[str, dict[str, Any]] = {}
    for r in conn.execute("SELECT entity_id,risk_type,occurred_at,title FROM risk_events"):
        eid = r["entity_id"]
        if not eid:
            continue
        a = agg.setdefault(eid, {"types": {}, "n": 0, "latest": "", "titles": []})
        w = RISK_WEIGHTS.get(r["risk_type"], 8)
        a["types"][r["risk_type"]] = a["types"].get(r["risk_type"], 0) + w
        a["n"] += 1
        if r["occurred_at"] and r["occurred_at"] > a["latest"]:
            a["latest"] = r["occurred_at"]
        if len(a["titles"]) < 3:
            a["titles"].append(r["title"][:60])

    out = []
    for eid, a in agg.items():
        raw = sum(a["types"].values())
        score = int(round(100 * (1 - math.exp(-raw / 60.0))))
        level = "high" if score >= 55 else ("watch" if score >= 25 else "low")
        conn.execute("UPDATE entities SET risk_score=?, risk_level=? WHERE entity_id=?", (score, level, eid))
        out.append({"entity_id": eid, "score": score, "level": level, "events": a["n"],
                    "latest": a["latest"], "samples": a["titles"]})
    out.sort(key=lambda x: -x["score"])
    return {"entities_scored": len(out), "high": sum(1 for x in out if x["level"] == "high"),
            "watch": sum(1 for x in out if x["level"] == "watch"), "top": out[:12]}


def refresh_entity_counters(conn: sqlite3.Connection) -> None:
    conn.execute("""
        UPDATE entities SET
          signal_count = (SELECT COUNT(*) FROM signals s WHERE s.entity_id=entities.entity_id),
          country_count = (SELECT COUNT(DISTINCT s.country) FROM signals s
                           WHERE s.entity_id=entities.entity_id AND COALESCE(s.country,'')<>''),
          first_seen = COALESCE((SELECT MIN(s.event_date) FROM signals s
                                 WHERE s.entity_id=entities.entity_id AND s.event_date IS NOT NULL), first_seen),
          last_seen = COALESCE((SELECT MAX(s.event_date) FROM signals s
                                WHERE s.entity_id=entities.entity_id AND s.event_date IS NOT NULL), last_seen)
    """)
    conn.execute("""
        UPDATE entities SET source_grade = (
          SELECT s.source_grade FROM signals s WHERE s.entity_id=entities.entity_id
          ORDER BY CASE s.source_grade WHEN 'L1' THEN 1 WHEN 'L2' THEN 2 WHEN 'L3' THEN 3 ELSE 4 END LIMIT 1)
    """)


def run(conn: sqlite3.Connection) -> dict[str, Any]:
    links = build_group_links(conn)
    risk = score_risk(conn)
    refresh_entity_counters(conn)
    stats = {**links, "risk_high": risk["high"], "risk_watch": risk["watch"], "risk_top": risk["top"]}
    return stats