# -*- coding: utf-8 -*-
"""v3 查询层：把新增的六类事实（公告/信源/进度/需求/风险/多边）整理成前端可直接渲染的块。

约定
----
* 每个 payload 都自带给前端的分面（facets）与总量，避免前端二次聚合；
* 每条记录都带 evidence_id 与 source_url，点击即可回到原件；
* 估算值一律标 ``is_estimate``，前端用不同样式区分，不把推断当披露。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .config import AS_OF
from .db import rows, one, scalar
from .lineage import dataset_lineage, explain_demand, explain_stage, trace_signal

ACTION_LABEL = {
    "award": "中标/授标", "contract": "签约/合同", "invest": "设立/投资", "ma": "并购/交割",
    "build": "开工/建设", "operate": "投产/运营", "finance": "融资/资本",
    "patent": "知识产权", "risk": "司法/合规",
}

RISK_LABEL = {
    "litigation": "诉讼", "arbitration": "仲裁", "execution": "被执行", "dishonest": "失信",
    "bankruptcy": "破产重整", "penalty": "行政处罚", "sanction": "制裁", "guarantee": "担保代偿",
}


def _j(value: Any, default: Any = None) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


# --- 公告情报流 ------------------------------------------------------------
def list_announcements(conn: sqlite3.Connection, *, q: str = "", country: str = "",
                       action: str = "", stage: str = "", via: str = "", days: int = 0,
                       hot_only: bool = False, limit: int = 60, offset: int = 0) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if q:
        where.append("(a.title LIKE ? OR a.sec_name LIKE ? OR a.sec_code LIKE ? OR a.countries LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like]
    if country:
        where.append("a.countries LIKE ?")
        params.append(f"%{country}%")
    if action:
        where.append("a.action=?")
        params.append(action)
    if stage:
        where.append("a.stage=?")
        params.append(stage)
    if via:
        where.append("a.via LIKE ?")
        params.append(f"%{via}%")
    if days:
        where.append("a.published_at >= ?")
        params.append((__import__("datetime").date.fromisoformat(AS_OF)
                       - __import__("datetime").timedelta(days=days)).isoformat())
    if hot_only:
        where.append("a.is_overseas=1")
    w = " AND ".join(where)
    total = int(scalar(conn, f"SELECT COUNT(*) FROM announcements a WHERE {w}", params) or 0)
    items = rows(conn, f"""
        SELECT a.ann_id, a.sec_code, a.sec_name, a.title, a.published_at, a.action, a.action_label,
               a.matched, a.countries, a.region, a.sector, a.is_overseas, a.amount_text,
               a.amount_usd_high, a.stage, a.entity_id, a.url, a.pdf_url, a.via, a.evidence_id,
               e.name AS entity_display, e.heat, s.signal_id
        FROM announcements a LEFT JOIN entities e ON e.entity_id=a.entity_id
        LEFT JOIN signals s ON s.source_url=a.url AND s.entity_id=a.entity_id
        WHERE {w} ORDER BY a.published_at DESC, a.ann_id LIMIT ? OFFSET ?""",
                params + [limit, offset])
    for it in items:
        it["label"] = ACTION_LABEL.get(it["action"], it["action"])
    facets = {
        "action": rows(conn, "SELECT action, action_label AS label, COUNT(*) AS n FROM announcements "
                             "WHERE is_overseas=1 GROUP BY action ORDER BY n DESC"),
        "country": rows(conn, "SELECT countries AS country, COUNT(*) AS n FROM announcements "
                              "WHERE is_overseas=1 AND countries<>'' GROUP BY countries ORDER BY n DESC LIMIT 20"),
        "stage": rows(conn, "SELECT stage, COUNT(*) AS n FROM announcements WHERE is_overseas=1 GROUP BY stage ORDER BY stage"),
        "via": rows(conn, "SELECT via, COUNT(*) AS n FROM announcements GROUP BY via ORDER BY n DESC"),
    }
    return {"total": total, "items": items, "facets": facets, "as_of": AS_OF}


# --- 信源健康与采集留痕 ----------------------------------------------------
def source_health(conn: sqlite3.Connection) -> dict[str, Any]:
    items = rows(conn, """
        SELECT source_id, name, cls, grade, grade_label, grade_score, grade_reason, access,
               endpoint, status, status_detail, freq, license, note, probe_http, probe_ms, probe_at
        FROM source_registry ORDER BY grade_score DESC, cls, source_id""")
    summary: dict[str, int] = {}
    for it in items:
        summary[it["status"]] = summary.get(it["status"], 0) + 1
    grades = rows(conn, "SELECT grade, grade_label, COUNT(*) AS n FROM source_registry GROUP BY grade ORDER BY grade")
    return {"items": items, "status_summary": summary, "grades": grades,
            "live_share": round(100.0 * summary.get("live", 0) / max(1, len(items))), "total": len(items)}


def crawl_history(conn: sqlite3.Connection, limit: int = 30) -> dict[str, Any]:
    items = rows(conn, """
        SELECT run_id, source_id, mode, window_start, window_end, started_at, finished_at, status,
               requests, bytes, rows, new_rows, http_codes, snapshots, errors, detail_json, evidence_id
        FROM crawl_runs ORDER BY COALESCE(finished_at, started_at) DESC LIMIT ?""", (limit,))
    for it in items:
        it["codes"] = _j(it.pop("http_codes", ""), {})
        it["detail"] = _j(it.pop("detail_json", ""), {})
        it["errors"] = _j(it.get("errors"), []) or []
    totals = one(conn, "SELECT COUNT(*) AS runs, COALESCE(SUM(requests),0) AS requests, "
                       "COALESCE(SUM(bytes),0) AS bytes, COALESCE(SUM(rows),0) AS rows "
                       "FROM crawl_runs") or {}
    log = _j(scalar(conn, "SELECT value FROM meta WHERE key='ann_cache_state'"), {})
    return {"items": items, "totals": totals, "cache": log}


# --- 进度漏斗 --------------------------------------------------------------
def progress_overview(conn: sqlite3.Connection) -> dict[str, Any]:
    funnel = {code: 0 for code in ("S0", "S1", "S2", "S3", "S4", "S5")}
    for r in conn.execute("SELECT stage, COUNT(*) c FROM entities WHERE stage IS NOT NULL GROUP BY stage"):
        if r["stage"] in funnel:
            funnel[r["stage"]] = r["c"]
    labels = {r["stage"]: r["stage_label"] for r in conn.execute(
        "SELECT DISTINCT stage, stage_label FROM stage_events WHERE stage_label<>''")}
    order = ["S0", "S1", "S2", "S3", "S4", "S5"]
    conversion = []
    for a, b in zip(order, order[1:]):
        na, nb = funnel[a], funnel[b]
        conversion.append({"from": a, "to": b, "from_n": na, "to_n": nb,
                           "rate": round(100.0 * nb / na) if na else None})
    transitions = rows(conn, """
        SELECT se.entity_id, e.name, e.ticker, se.stage, se.stage_label, se.prev_stage,
               se.observed_at, se.basis_signal, se.evidence_id
        FROM stage_events se LEFT JOIN entities e ON e.entity_id=se.entity_id
        WHERE se.is_transition=1 ORDER BY se.observed_at DESC LIMIT 40""")
    movers = rows(conn, """
        SELECT entity_id, name, ticker, stage, stage_label, heat, signal_count, country_count
        FROM entities WHERE signal_count>0 ORDER BY heat DESC LIMIT 24""")
    for m in movers:
        # 下一阶段与"该盯什么"：产品化的话术，来自 progress.NEXT_STEP 的同一张表
        nxt = {"S0": "S1", "S1": "S2", "S2": "S3", "S3": "S4", "S4": "S5", "S5": "S5"}.get(m["stage"] or "S0", "S5")
        m["next"] = nxt
        m["watch"] = {"S0": "境外主体设立/备案", "S1": "资格预审/投标", "S2": "开工/首批发货",
                      "S3": "投产/并网/验收", "S4": "二期扩产/运维续约", "S5": "并购交割/银团"}.get(m["stage"] or "S0", "")
    recent = rows(conn, """
        SELECT se.entity_id, e.name, se.stage, se.stage_label, se.observed_at, se.basis_signal, se.country
        FROM stage_events se LEFT JOIN entities e ON e.entity_id=se.entity_id
        ORDER BY se.observed_at DESC LIMIT 30""")
    return {"funnel": [{"stage": k, "label": labels.get(k, k), "count": v} for k, v in funnel.items()],
            "conversion": conversion, "transitions": transitions, "movers": movers, "recent": recent,
            "total_entities": sum(funnel.values())}


# --- 需求地图 --------------------------------------------------------------
PRODUCT_LABEL = {
    "settlement": "跨境结算与账户", "fx": "外汇避险", "trade_finance": "贸易融资",
    "cash_mgmt": "现金管理", "ma_project": "并购与项目融资", "guarantee": "保函/担保",
}


def demand_map(conn: sqlite3.Connection, *, top: int = 12) -> dict[str, Any]:
    matrix = rows(conn, """
        SELECT country, product_line, COUNT(*) AS entities, ROUND(AVG(strength),1) AS avg_strength,
               SUM(CASE WHEN band='high' THEN 1 ELSE 0 END) AS high_count,
               ROUND(SUM(COALESCE(est_high_usd,0)),1) AS exposure_high
        FROM demand_scores GROUP BY country, product_line""")
    countries = sorted({m["country"] for m in matrix if m["country"]})
    scored = []
    for c in countries:
        cells = {m["product_line"]: m for m in matrix if m["country"] == c}
        exposure = sum(m["exposure_high"] or 0 for m in cells.values())
        avg = round(sum(m["avg_strength"] or 0 for m in cells.values()) / max(1, len(cells)))
        best = max(cells.items(), key=lambda kv: kv[1]["avg_strength"] or 0) if cells else (None, {})
        scored.append({"country": c, "exposure_high": round(exposure, 1), "avg_strength": avg,
                       "entities": max((m["entities"] or 0) for m in cells.values()) if cells else 0,
                       "top_line": PRODUCT_LABEL.get(best[0], best[0]) if best[0] else "",
                       "top_strength": best[1].get("avg_strength") if best[1] else None,
                       "cells": {k: {"avg": v["avg_strength"], "high": v["high_count"],
                                     "exposure": v["exposure_high"]} for k, v in cells.items()}})
    scored.sort(key=lambda x: -x["exposure_high"])
    lines = rows(conn, """
        SELECT product_line, COUNT(DISTINCT entity_id) AS entities, ROUND(AVG(strength),1) AS avg_strength,
               ROUND(SUM(COALESCE(est_high_usd,0)),1) AS exposure_high,
               SUM(CASE WHEN band='high' THEN 1 ELSE 0 END) AS high_count
        FROM demand_scores GROUP BY product_line ORDER BY exposure_high DESC""")
    for ln in lines:
        ln["label"] = PRODUCT_LABEL.get(ln["product_line"], ln["product_line"])
    top_entities = rows(conn, """
        SELECT d.entity_id, e.name, e.ticker, e.stage, e.stage_label, d.product_line, d.country,
               d.strength, d.band, d.est_high_usd, d.basis, d.drivers_json
        FROM demand_scores d LEFT JOIN entities e ON e.entity_id=d.entity_id
        WHERE d.band='high' ORDER BY d.strength DESC, d.est_high_usd DESC LIMIT ?""", (top,))
    for t in top_entities:
        t["label"] = PRODUCT_LABEL.get(t["product_line"], t["product_line"])
        t["drivers"] = _j(t.pop("drivers_json", ""), {})
    return {"countries": scored[:24], "lines": lines, "top_entities": top_entities,
            "product_labels": PRODUCT_LABEL}


# --- 风险与合规 ------------------------------------------------------------
def risk_overview(conn: sqlite3.Connection, limit: int = 60) -> dict[str, Any]:
    by_type = rows(conn, "SELECT risk_type, COUNT(*) AS n FROM risk_events GROUP BY risk_type ORDER BY n DESC")
    for b in by_type:
        b["label"] = RISK_LABEL.get(b["risk_type"], b["risk_type"])
    by_direction = rows(conn, "SELECT direction, COUNT(*) AS n FROM risk_events GROUP BY direction")
    flagged = rows(conn, """
        SELECT entity_id, name, ticker, risk_level, risk_score, stage, stage_label, signal_count
        FROM entities WHERE COALESCE(risk_score,0)>0 ORDER BY risk_score DESC LIMIT 20""")
    items = rows(conn, """
        SELECT r.risk_id, r.entity_id, r.entity_name, r.risk_type, r.direction, r.title, r.counterparty,
               r.amount_text, r.occurred_at, r.grade, r.source_id, r.proxy, r.evidence_id,
               e.risk_level, e.risk_score
        FROM risk_events r LEFT JOIN entities e ON e.entity_id=r.entity_id
        ORDER BY COALESCE(r.occurred_at,'') DESC, r.risk_id LIMIT ?""", (limit,))
    for it in items:
        it["label"] = RISK_LABEL.get(it["risk_type"], it["risk_type"])
    return {"by_type": by_type, "by_direction": by_direction, "flagged": flagged, "items": items}


# --- 海外主体 / 专利 / 招聘 ------------------------------------------------
def overseas_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    items = rows(conn, """
        SELECT o.oe_id, o.entity_id, o.parent_name, o.name, o.country, o.city, o.role,
               o.established, o.capital_text, o.basis, o.grade, o.status, o.evidence_id,
               e.ticker, e.stage, e.stage_label
        FROM overseas_entities o LEFT JOIN entities e ON e.entity_id=o.entity_id
        ORDER BY COALESCE(o.established,'') DESC, o.oe_id""")
    by_country = rows(conn, "SELECT country, COUNT(*) AS n FROM overseas_entities GROUP BY country ORDER BY n DESC")
    return {"total": len(items), "items": items, "by_country": by_country}


def patents_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    items = rows(conn, """
        SELECT p.patent_id, p.entity_id, p.entity_name, p.title, p.jurisdiction, p.filed_at,
               p.status, p.overseas, p.grade, p.evidence_id, e.ticker
        FROM patents p LEFT JOIN entities e ON e.entity_id=p.entity_id
        ORDER BY COALESCE(p.filed_at,'') DESC LIMIT 120""")
    by_j = rows(conn, "SELECT jurisdiction, COUNT(*) AS n FROM patents GROUP BY jurisdiction ORDER BY n DESC")
    return {"total": int(scalar(conn, "SELECT COUNT(*) FROM patents") or 0), "items": items, "by_jurisdiction": by_j}


def jobs_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    from 数据获取模块.ingest.jobs import CHANNELS, coverage
    items = rows(conn, """
        SELECT job_id, entity_id, entity_name, title, country, city, channel, posted_at, url, hint, grade, status
        FROM job_signals ORDER BY COALESCE(posted_at,'') DESC LIMIT 100""")
    return {"items": items, "channels": CHANNELS, "coverage": coverage()}


# --- 多边开发银行招标 ------------------------------------------------------
def mdb_payload(conn: sqlite3.Connection, *, country: str = "", due_only: bool = False,
                bank: str = "", limit: int = 80) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if country:
        where.append("country LIKE ?")
        params.append(f"%{country}%")
    if bank:
        where.append("bank LIKE ?")
        params.append(f"%{bank}%")
    if due_only:
        where.append("due_soon=1")
    w = " AND ".join(where)
    total = int(scalar(conn, f"SELECT COUNT(*) FROM mdb_notices WHERE {w}", params) or 0)
    items = rows(conn, f"""
        SELECT notice_id, bank, project_name, project_id, notice_type, country, sector, deadline,
               published_at, url, amount_text, grade, open_flag, due_soon, evidence_id
        FROM mdb_notices WHERE {w}
        ORDER BY CASE WHEN open_flag=1 THEN 0 ELSE 1 END, COALESCE(deadline,'9999') ASC LIMIT ?""",
                params + [limit])
    by_country = rows(conn, f"SELECT country, COUNT(*) AS n, SUM(due_soon) AS due_soon, "
                            f"SUM(open_flag) AS open_n FROM mdb_notices WHERE {w} "
                            f"GROUP BY country ORDER BY open_n DESC, n DESC LIMIT 20", params)
    by_bank = rows(conn, "SELECT bank, COUNT(*) AS n, SUM(open_flag) AS open_n, SUM(due_soon) AS due_soon "
                         "FROM mdb_notices GROUP BY bank ORDER BY n DESC")
    return {"total": total, "items": items, "by_country": by_country, "by_bank": by_bank}


# --- 机会池：把"招标机会"和"企业进度"排到同一张桌上 ----------------------
def opportunity_pool(conn: sqlite3.Connection, *, limit: int = 40, per_bank: int = 12) -> dict[str, Any]:
    """统一机会排序。

    两类机会口径不同，所以分两条线并列，而不是混算出一个人造分数：
    * 项目线：多边/主权招标的**在招标**项目（有截标日 = 有动作窗口）；
    * 主体线：已进入 S2 及以上的中资主体（有在建/在营资产 = 有存量金融需求）。
    两边都以 evidence 为锚，前端并排展示，谁更该打一目了然。
    """
    tenders = rows(conn, """
        WITH ranked AS (
          SELECT m.notice_id AS id, m.bank, m.project_name AS title, m.country, m.sector,
                 m.deadline, m.url, m.amount_text, m.due_soon, m.evidence_id,
                 ROW_NUMBER() OVER (PARTITION BY m.bank ORDER BY COALESCE(m.deadline,'9999')) AS rn
          FROM mdb_notices m WHERE m.open_flag=1
        )
        SELECT id, bank, title, country, sector, deadline, url, amount_text, due_soon, evidence_id
        FROM ranked WHERE rn <= ? ORDER BY COALESCE(deadline,'9999') ASC LIMIT ?""",
                    (per_bank, max(limit, per_bank * 3)))
    t_active = rows(conn, """
        SELECT tender_id AS id, owner, title, country, category_group AS sector, due_date AS deadline,
               source_url AS url, bid_bond AS amount_text, importance, evidence_id
        FROM tenders WHERE status_group='active' ORDER BY importance DESC, COALESCE(due_date,'9999') ASC LIMIT ?""",
                    (limit,))
    accounts = rows(conn, """
        SELECT e.entity_id, e.name, e.ticker, e.stage, e.stage_label, e.heat, e.signal_count,
               e.country_count, e.risk_level, e.risk_score,
               (SELECT ROUND(MAX(strength),0) FROM needs n WHERE n.entity_id=e.entity_id) AS top_strength,
               (SELECT product_line FROM needs n WHERE n.entity_id=e.entity_id
                 ORDER BY strength DESC LIMIT 1) AS top_line,
               (SELECT ROUND(SUM(COALESCE(est_high_usd,0)),1) FROM demand_scores d
                 WHERE d.entity_id=e.entity_id) AS exposure_high
        FROM entities e WHERE e.stage IN ('S2','S3','S4','S5') AND e.signal_count>0
        ORDER BY e.heat DESC LIMIT ?""", (limit,))
    for a in accounts:
        a["top_line_label"] = PRODUCT_LABEL.get(a.get("top_line") or "", a.get("top_line") or "")
    open_by_bank = rows(conn, "SELECT bank, COUNT(*) AS n FROM mdb_notices WHERE open_flag=1 "
                              "GROUP BY bank ORDER BY n DESC")
    sovereign_open = int(scalar(conn, "SELECT COUNT(*) FROM tenders WHERE status_group='active'") or 0)
    return {"mdb_projects": tenders, "sovereign_tenders": t_active, "accounts": accounts,
            "open_by_bank": open_by_bank, "mdb_open_total": sum(b["n"] for b in open_by_bank),
            "sovereign_open_total": sovereign_open}


# --- 血缘追溯（产品页的"为什么"） -----------------------------------------
def lineage_payload(conn: sqlite3.Connection, *, signal_id: str = "", entity_id: str = "",
                    product_line: str = "", country: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"datasets": dataset_lineage(conn)}
    if signal_id:
        out["signal"] = trace_signal(conn, signal_id)
    if entity_id:
        out["entity"] = explain_stage(conn, entity_id)
        if product_line:
            out["demand"] = explain_demand(conn, entity_id, product_line, country)
    return out