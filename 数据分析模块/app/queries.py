# -*- coding: utf-8 -*-
"""Read-only queries behind the v4 API, snapshot export and insight brief.

Every number returned here is computed live from the v4 databases at call time;
nothing is hard-coded. ``open_v4`` attaches the 8 domain databases as
``master / odi / patent / signal / intel / evidence / market / chain``.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from .db import DEFAULT_DB_DIR, DB_FILES, resolve_db_dir

CST = timezone(timedelta(hours=8))
STAGE_ORDER = ["S0", "S1", "S2", "S3", "S4"]

BAND_ORDER = [
    ("deep", "深度>20%", "深度出海（境外收入占比 >20%）"),
    ("growth", "成长5-20%", "成长（5%–20%）"),
    ("trial", "试水<5%", "试水（<5%）"),
    ("none", "无", "无境外收入"),
    ("undisclosed", "__MISSING__", "未披露主营构成"),
]

# ---------------------------------------------------------------- helpers


def _rows(con, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def _one(con, sql: str, params=()):
    r = con.execute(sql, params).fetchone()
    return dict(r) if r is not None else None


def _scalar(con, sql: str, params=()):
    r = con.execute(sql, params).fetchone()
    return r[0] if r is not None else None


def _like(q: str) -> str:
    q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + q + "%"


def _csv(value: str | None) -> list[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def _placeholders(items) -> str:
    return ",".join("?" for _ in items)


def _now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _compact(d: dict) -> dict:
    """Drop None / empty-string values to keep snapshot rows small."""
    return {k: v for k, v in d.items() if v is not None and v != ""}


# ---------------------------------------------------------------- counts / KPIs

_COUNT_QUERIES = {
    "company": "SELECT COUNT(*) FROM master.company",
    "company_shareholder": "SELECT COUNT(*) FROM master.company_shareholder",
    "company_region_revenue": "SELECT COUNT(*) FROM master.company_region_revenue",
    "company_executive": "SELECT COUNT(*) FROM master.company_executive",
    "company_alias": "SELECT COUNT(*) FROM master.company_alias",
    "company_tag": "SELECT COUNT(*) FROM master.company_tag",
    "company_stage": "SELECT COUNT(*) FROM intel.company_stage",
    "need_score": "SELECT COUNT(*) FROM intel.need_score",
    "overseas_revenue": "SELECT COUNT(*) FROM intel.overseas_revenue",
    "signal_event": "SELECT COUNT(*) FROM intel.signal_event",
    "product_line": "SELECT COUNT(*) FROM intel.product_line",
    "evidence": "SELECT COUNT(*) FROM evidence.evidence",
    "dataset": "SELECT COUNT(*) FROM evidence.dataset",
    "audit_events": "SELECT COUNT(*) FROM evidence.audit_events",
    "data_gap": "SELECT COUNT(*) FROM evidence.data_gap",
    "build_run": "SELECT COUNT(*) FROM evidence.build_run",
    "announcement": "SELECT COUNT(*) FROM signal.announcement",
    "award": "SELECT COUNT(*) FROM signal.award",
    "tender": "SELECT COUNT(*) FROM signal.tender",
    "odi_event": "SELECT COUNT(*) FROM odi.odi_event",
    "ip_signal": "SELECT COUNT(*) FROM patent.ip_signal",
    "company_360": "SELECT COUNT(*) FROM company_360",
    "need_matrix": "SELECT COUNT(*) FROM need_matrix",
    "outbound_timeline": "SELECT COUNT(*) FROM outbound_timeline",
    "country_pivot": "SELECT COUNT(*) FROM country_pivot",
    "overseas_scale": "SELECT COUNT(*) FROM overseas_scale",
    "evidence_index": "SELECT COUNT(*) FROM evidence_index",
    "port": "SELECT COUNT(*) FROM chain.port_master",
    "chokepoint_daily": "SELECT COUNT(*) FROM chain.chokepoint_daily",
    "commodity_trade_flow": "SELECT COUNT(*) FROM chain.commodity_trade_flow",
}


def live_counts(con) -> dict:
    """Live COUNT(*) of every v4 table used by the product layer."""
    out = {}
    for key, sql in _COUNT_QUERIES.items():
        try:
            out[key] = _scalar(con, sql)
        except Exception:
            out[key] = None
    return out


def compute_kpis(con) -> list[dict]:
    """Overview KPIs, each with the source table so it can be re-verified."""
    company_360 = _scalar(con, "SELECT COUNT(*) FROM company_360")
    stage_rows = _scalar(con, "SELECT COUNT(*) FROM intel.company_stage")
    shadow = _scalar(con, "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'")
    need_scores = _scalar(con, "SELECT COUNT(*) FROM need_matrix")
    need_companies = _scalar(con, "SELECT COUNT(DISTINCT company_id) FROM need_matrix")
    need_lines = _scalar(con, "SELECT COUNT(DISTINCT product_line) FROM need_matrix")
    need_estimate = _scalar(con, "SELECT COUNT(*) FROM intel.need_score WHERE is_estimate = 1")
    signals = _scalar(con, "SELECT COUNT(*) FROM outbound_timeline")
    evidence = _scalar(con, "SELECT COUNT(*) FROM evidence.evidence")
    evidence_index = _scalar(con, "SELECT COUNT(*) FROM evidence_index")
    datasets = _scalar(con, "SELECT COUNT(*) FROM evidence.dataset")
    audit_events = _scalar(con, "SELECT COUNT(*) FROM evidence.audit_events")
    overseas_scale = _scalar(
        con, "SELECT COUNT(*) FROM company_360 WHERE overseas_band IS NOT NULL AND overseas_band <> '无'"
    )
    overseas_rows = _scalar(con, "SELECT COUNT(*) FROM intel.overseas_revenue")
    announcements = _scalar(con, "SELECT COUNT(*) FROM signal.announcement")
    awards = _scalar(con, "SELECT COUNT(*) FROM signal.award")
    tenders = _scalar(con, "SELECT COUNT(*) FROM signal.tender")
    odi_events = _scalar(con, "SELECT COUNT(*) FROM odi.odi_event")
    ip_signals = _scalar(con, "SELECT COUNT(*) FROM patent.ip_signal")
    return [
        {"key": "companies", "label": "A 股主体", "value": company_360, "unit": "家",
         "table": "company_360", "note": "上市主体池（非上市未接入，见缺口 G3）", "group": "primary"},
        {"key": "stage_rows", "label": "阶段评分主体", "value": stage_rows, "unit": "家",
         "table": "intel.company_stage", "note": "A 股 %d 家全覆盖 + 影子主体 %d 家" % (company_360, shadow),
         "group": "primary"},
        {"key": "need_scores", "label": "需求评分", "value": need_scores, "unit": "条",
         "table": "need_matrix / intel.need_score",
         "note": "%d 个主体 × %d 条产品线；全部 is_estimate=1" % (need_companies, need_lines),
         "group": "primary"},
        {"key": "signal_events", "label": "统一出海事件", "value": signals, "unit": "条",
         "table": "outbound_timeline / intel.signal_event", "note": "公告 + 境外投资 + 知识产权统一事件流",
         "group": "primary"},
        {"key": "evidence_rows", "label": "证据行", "value": evidence, "unit": "条",
         "table": "evidence.evidence", "note": "evidence_index 同步 %d 条；逐条哈希可复算" % evidence_index,
         "group": "primary"},
        {"key": "datasets", "label": "已登记数据集", "value": datasets, "unit": "个",
         "table": "evidence.dataset", "note": "每个数据集带 rows / sha256 / evidence_digest",
         "group": "primary"},
        {"key": "audit_events", "label": "审计链事件", "value": audit_events, "unit": "个",
         "table": "evidence.audit_events", "note": "dataset.seal + build.run 哈希链",
         "group": "primary"},
        {"key": "shadow_entities", "label": "未归并影子主体", "value": shadow, "unit": "个",
         "table": "intel.company_stage (CN:NAME:*)", "note": "港股/其他披露主体，未并入 A 股主表，榜单默认排除",
         "group": "primary"},
        {"key": "overseas_scale", "label": "境外收入刻度主体", "value": overseas_scale, "unit": "家",
         "table": "company_360.overseas_band",
         "note": "境外收入占比 >0（有刻度 %d 家，无主营构成 %d 家）" % (overseas_rows, company_360 - overseas_rows),
         "group": "primary"},
        {"key": "announcements", "label": "公告", "value": announcements, "unit": "条",
         "table": "signal.announcement", "note": "巨潮资讯 2026 窗口，标题口径", "group": "secondary"},
        {"key": "awards", "label": "中标 / 重大合同", "value": awards, "unit": "笔",
         "table": "signal.award", "note": "公告口径，未与业主公示交叉验证", "group": "secondary"},
        {"key": "odi_events", "label": "境外投资事件", "value": odi_events, "unit": "起",
         "table": "odi.odi_event", "note": "公告标题抽取，金额标 is_estimate", "group": "secondary"},
        {"key": "ip_signals", "label": "知识产权信号", "value": ip_signals, "unit": "条",
         "table": "patent.ip_signal", "note": "公告口径，法域由标题推断", "group": "secondary"},
        {"key": "tenders", "label": "招标台账", "value": tenders, "unit": "条",
         "table": "signal.tender", "note": "中东主权招标 26 国存量承接", "group": "secondary"},
        {"key": "need_estimate_all", "label": "需求估算标注", "value": need_estimate, "unit": "条",
         "table": "intel.need_score.is_estimate", "note": "est_low_usd / est_high_usd 全量标注 is_estimate=1（估算，非报价）",
         "group": "secondary"},
    ]


# ---------------------------------------------------------------- overview / distributions

def stage_funnel(con) -> dict:
    items = _rows(
        con,
        "SELECT stage, COALESCE(MAX(stage_label), '') AS label, COUNT(*) AS n "
        "FROM company_360 GROUP BY stage ORDER BY stage",
    )
    total = sum(x["n"] for x in items)
    for x in items:
        x["share"] = round(x["n"] / total, 4) if total else 0
    return {"scope": "A 股口径（company_360）", "total": total, "items": items}


def stage_funnel_all(con) -> dict:
    items = _rows(
        con,
        "SELECT stage, COALESCE(MAX(stage_label), '') AS label, COUNT(*) AS n, "
        "SUM(CASE WHEN company_id LIKE 'CN:NAME:%' THEN 1 ELSE 0 END) AS shadow "
        "FROM intel.company_stage GROUP BY stage ORDER BY stage",
    )
    total = sum(x["n"] for x in items)
    for x in items:
        x["share"] = round(x["n"] / total, 4) if total else 0
    return {"scope": "全量口径（intel.company_stage，含影子主体）", "total": total, "items": items}


def band_distribution(con) -> dict:
    rows = _rows(
        con,
        "SELECT COALESCE(overseas_band, '__MISSING__') AS band, COUNT(*) AS n "
        "FROM company_360 GROUP BY 1",
    )
    counts = {r["band"]: r["n"] for r in rows}
    total = sum(counts.values())
    items = []
    for key, band, label in BAND_ORDER:
        n = counts.get(band, 0)
        items.append({"key": key, "band": band, "label": label, "n": n,
                      "share": round(n / total, 4) if total else 0})
    return {"scope": "A 股口径（company_360，共 %d 家）" % total, "total": total, "items": items}


def industry_top(con, limit: int = 20) -> list[dict]:
    return _rows(
        con,
        "SELECT COALESCE(NULLIF(industry_l1,''),'未分类') AS industry_l1, COUNT(*) AS n, "
        "SUM(CASE WHEN stage IN ('S3','S4') THEN 1 ELSE 0 END) AS advanced, "
        "SUM(CASE WHEN overseas_band = '深度>20%' THEN 1 ELSE 0 END) AS deep, "
        "SUM(CASE WHEN overseas_band IS NOT NULL AND overseas_band <> '无' THEN 1 ELSE 0 END) AS overseas "
        "FROM company_360 GROUP BY 1 ORDER BY n DESC, industry_l1 ASC LIMIT ?",
        (limit,),
    )


def province_top(con, limit: int = 20) -> list[dict]:
    return _rows(
        con,
        "SELECT COALESCE(NULLIF(province,''),'未披露') AS province, COUNT(*) AS n, "
        "SUM(CASE WHEN stage IN ('S3','S4') THEN 1 ELSE 0 END) AS advanced "
        "FROM company_360 GROUP BY 1 ORDER BY n DESC, province ASC LIMIT ?",
        (limit,),
    )


def signal_mix(con) -> list[dict]:
    return _rows(
        con,
        "SELECT event_type, COALESCE(event_subtype,'') AS event_subtype, COUNT(*) AS n "
        "FROM outbound_timeline GROUP BY 1,2 ORDER BY n DESC, event_type, event_subtype",
    )


def timeline_monthly(con) -> list[dict]:
    return _rows(
        con,
        "SELECT substr(event_date,1,7) AS ym, COUNT(*) AS n FROM outbound_timeline "
        "WHERE event_date IS NOT NULL AND length(event_date) >= 7 GROUP BY 1 ORDER BY 1",
    )


def country_pivot_top(con, limit: int = 20) -> list[dict]:
    return _rows(
        con,
        "SELECT host_country, COUNT(*) AS companies, SUM(event_count) AS events "
        "FROM country_pivot GROUP BY host_country ORDER BY events DESC, companies DESC LIMIT ?",
        (limit,),
    )


def product_line_stats(con) -> list[dict]:
    lines = _rows(
        con,
        "SELECT code, name, category, description, sort_order FROM intel.product_line ORDER BY sort_order",
    )
    stats = {
        r["product_line"]: r
        for r in _rows(
            con,
            "SELECT product_line, COUNT(*) AS n, ROUND(AVG(strength),1) AS avg_strength, "
            "MAX(strength) AS max_strength, "
            "SUM(CASE WHEN strength >= 60 THEN 1 ELSE 0 END) AS ge60, "
            "SUM(CASE WHEN strength >= 80 THEN 1 ELSE 0 END) AS ge80, "
            "SUM(CASE WHEN strength > 0 THEN 1 ELSE 0 END) AS gt0 "
            "FROM intel.need_score GROUP BY product_line",
        )
    }
    for line in lines:
        s = stats.get(line["code"], {})
        line.update({
            "n": s.get("n", 0),
            "avg_strength": s.get("avg_strength", 0),
            "max_strength": s.get("max_strength", 0),
            "ge60": s.get("ge60", 0),
            "ge80": s.get("ge80", 0),
            "gt0": s.get("gt0", 0),
        })
    return lines


def need_heatmap(con, industry_limit: int = 12) -> dict:
    top_ind = _rows(
        con,
        "SELECT industry_l1, COUNT(*) AS n FROM company_360 "
        "WHERE industry_l1 IS NOT NULL AND industry_l1 <> '' GROUP BY 1 ORDER BY n DESC LIMIT ?",
        (industry_limit,),
    )
    industries = [r["industry_l1"] for r in top_ind]
    lines = [r["code"] for r in _rows(con, "SELECT code FROM intel.product_line ORDER BY sort_order")]
    cells = {}
    if industries:
        sql = (
            "SELECT c.industry_l1 AS industry, s.product_line AS line, COUNT(*) AS n, "
            "ROUND(AVG(s.strength),1) AS avg_strength, "
            "SUM(CASE WHEN s.strength >= 60 THEN 1 ELSE 0 END) AS ge60 "
            "FROM intel.need_score s JOIN company_360 c ON c.company_id = s.company_id "
            "WHERE c.industry_l1 IN (%s) GROUP BY 1,2" % _placeholders(industries)
        )
        for r in _rows(con, sql, industries):
            cells[(r["industry"], r["line"])] = r
    grid = []
    for ind in industries:
        for line in lines:
            c = cells.get((ind, line))
            grid.append({
                "industry": ind, "line": line,
                "n": c["n"] if c else 0,
                "avg_strength": c["avg_strength"] if c else None,
                "ge60": c["ge60"] if c else 0,
            })
    return {"industries": industries, "lines": lines, "cells": grid}


def overseas_quality(con) -> list[dict]:
    return _rows(
        con,
        "SELECT quality, COUNT(*) AS n FROM intel.overseas_revenue GROUP BY quality ORDER BY n DESC",
    )


def overview(con) -> dict:
    return {
        "kpis": compute_kpis(con),
        "stage_funnel": stage_funnel(con),
        "stage_funnel_all": stage_funnel_all(con),
        "band_distribution": band_distribution(con),
        "industry_top": industry_top(con),
        "province_top": province_top(con),
        "signal_mix": signal_mix(con),
        "timeline_monthly": timeline_monthly(con),
        "country_pivot_top": country_pivot_top(con),
        "product_lines": product_line_stats(con),
        "need_heatmap": need_heatmap(con),
        "overseas_quality": overseas_quality(con),
    }


# ---------------------------------------------------------------- companies

_COMPANY_SORTS = {
    "stage_score": "COALESCE(stage_score,0) DESC, COALESCE(need_strength,0) DESC, company_id ASC",
    "need_strength": "COALESCE(need_strength,0) DESC, COALESCE(stage_score,0) DESC, company_id ASC",
    "signal_count": "COALESCE(signal_count,0) DESC, company_id ASC",
    "overseas_ratio": "COALESCE(overseas_ratio,0) DESC, company_id ASC",
    "name": "name ASC, company_id ASC",
}


def _company_where(q: str, stage: str, industry: str, band: str, province: str):
    where, params = [], []
    if q:
        lk = _like(q.strip())
        where.append(
            "(name LIKE ? ESCAPE '\\' OR company_id LIKE ? ESCAPE '\\' "
            "OR COALESCE(secucode,'') LIKE ? ESCAPE '\\' OR COALESCE(name_en,'') LIKE ? ESCAPE '\\')"
        )
        params += [lk, lk, lk, lk]
    stages = _csv(stage)
    if stages:
        where.append("stage IN (%s)" % _placeholders(stages))
        params += stages
    if industry:
        where.append("(industry_l1 = ? OR industry_l2 = ?)")
        params += [industry, industry]
    if band:
        where.append("COALESCE(overseas_band,'') = ?")
        params.append(band)
    if province:
        where.append("province = ?")
        params.append(province)
    return (" WHERE " + " AND ".join(where)) if where else "", params


def _shadow_companies(con, q: str, stage: str) -> list[dict]:
    where, params = ["s.company_id LIKE 'CN:NAME:%'"], []
    if q:
        lk = _like(q.strip())
        where.append("(s.name LIKE ? ESCAPE '\\' OR s.company_id LIKE ? ESCAPE '\\')")
        params += [lk, lk]
    stages = _csv(stage)
    if stages:
        where.append("s.stage IN (%s)" % _placeholders(stages))
        params += stages
    rows = _rows(
        con,
        "SELECT s.company_id, s.name, s.stage, s.stage_label, s.score AS stage_score, "
        "s.signal_count, s.odi_count, s.patent_count, s.countries, s.latest_event, "
        "(SELECT MAX(n.strength) FROM intel.need_score n WHERE n.company_id = s.company_id) AS need_strength, "
        "(SELECT COUNT(*) FROM intel.need_score n WHERE n.company_id = s.company_id) AS need_rows "
        "FROM intel.company_stage s WHERE " + " AND ".join(where) + " ORDER BY s.score DESC, s.company_id ASC",
        params,
    )
    for r in rows:
        r["is_shadow"] = 1
    return rows


def _merge_sort_shadow(rows: list[dict], sort: str) -> list[dict]:
    if sort == "name":
        return sorted(rows, key=lambda r: (r.get("name") or "", r.get("company_id") or ""))
    key_field = {
        "stage_score": "stage_score",
        "need_strength": "need_strength",
        "signal_count": "signal_count",
        "overseas_ratio": "overseas_ratio",
    }.get(sort, "stage_score")

    def key(r):
        v = r.get(key_field)
        return (v is None, -(v or 0), r.get("company_id") or "")

    return sorted(rows, key=key)


def list_companies(
    con, q: str = "", stage: str = "", industry: str = "", band: str = "",
    province: str = "", include_shadow: bool = False, sort: str = "stage_score",
    limit: int = 50, offset: int = 0,
) -> dict:
    sort = sort if sort in _COMPANY_SORTS else "stage_score"
    where, params = _company_where(q, stage, industry, band, province)
    total = _scalar(con, "SELECT COUNT(*) FROM company_360" + where, params)
    if not include_shadow:
        items = _rows(
            con,
            "SELECT * FROM company_360" + where + " ORDER BY " + _COMPANY_SORTS[sort] + " LIMIT ? OFFSET ?",
            params + [limit, offset],
        )
        for r in items:
            r["is_shadow"] = 0
        return {"total": total, "limit": limit, "offset": offset, "sort": sort,
                "include_shadow": False, "items": items}

    base = _rows(con, "SELECT * FROM company_360" + where + " ORDER BY " + _COMPANY_SORTS[sort], params)
    for r in base:
        r["is_shadow"] = 0
    shadow = []
    if not industry and not band and not province:
        shadow = _shadow_companies(con, q, stage)
    merged = _merge_sort_shadow(base + shadow, sort)
    return {"total": len(merged), "limit": limit, "offset": offset, "sort": sort,
            "include_shadow": True, "items": merged[offset:offset + limit]}


def _evidence_map(con, ids) -> dict:
    ids = sorted({i for i in ids if i})
    out = {}
    for start in range(0, len(ids), 800):
        chunk = ids[start:start + 800]
        sql = (
            "SELECT evidence_id, dataset_id, url, captured_at, content_sha256, excerpt "
            "FROM evidence.evidence WHERE evidence_id IN (%s)" % _placeholders(chunk)
        )
        for r in _rows(con, sql, chunk):
            out[r["evidence_id"]] = r
    return out


def company_detail(con, company_id: str) -> dict | None:
    cid = (company_id or "").strip()
    if not cid:
        return None
    base = _one(con, "SELECT * FROM company_360 WHERE company_id = ?", (cid,))
    is_shadow = 0
    if base is None:
        st = _one(con, "SELECT * FROM intel.company_stage WHERE company_id = ?", (cid,))
        if st is None:
            return None
        is_shadow = 1
        base = {
            "company_id": cid, "name": st.get("name") or cid,
            "stage": st.get("stage"), "stage_label": st.get("stage_label"),
            "stage_score": st.get("score"), "signal_count": st.get("signal_count"),
            "odi_count": st.get("odi_count"), "patent_count": st.get("patent_count"),
            "countries": st.get("countries"),
        }
    base["is_shadow"] = is_shadow

    stage_detail = None
    st = _one(
        con,
        "SELECT stage, stage_label, score, latest_event, drivers_json, as_of "
        "FROM intel.company_stage WHERE company_id = ?", (cid,),
    )
    if st:
        drivers = []
        try:
            drivers = json.loads(st.get("drivers_json") or "[]")
        except Exception:
            drivers = []
        stage_detail = {
            "stage": st.get("stage"), "stage_label": st.get("stage_label"),
            "score": st.get("score"), "latest_event": st.get("latest_event"),
            "drivers": drivers, "as_of": st.get("as_of"),
        }

    master = None
    executives, holders, region_revenue, tags, aliases = [], [], [], [], []
    if not is_shadow:
        master = _one(
            con,
            "SELECT former_names, president, secretary, business_scope, main_business, "
            "actual_controller, field_coverage, city, phone, evidence_id "
            "FROM master.company WHERE company_id = ?", (cid,),
        )
        executives = _rows(
            con,
            "SELECT name, role FROM master.company_executive WHERE company_id = ? "
            "ORDER BY CASE role WHEN '法定代表人' THEN 1 WHEN '董事长' THEN 2 WHEN '总经理' THEN 3 "
            "WHEN '董秘' THEN 4 ELSE 5 END, name LIMIT 25", (cid,),
        )
        holders = _rows(
            con,
            "SELECT rank, holder_name, holder_type, ratio, hold_num, end_date, evidence_id "
            "FROM master.company_shareholder WHERE company_id = ? AND end_date = "
            "(SELECT MAX(end_date) FROM master.company_shareholder WHERE company_id = ?) "
            "ORDER BY rank ASC LIMIT 10", (cid, cid),
        )
        region_revenue = _rows(
            con,
            "SELECT period, item_name, region_code, is_foreign, income, ratio, evidence_id "
            "FROM master.company_region_revenue WHERE company_id = ? AND period = "
            "(SELECT MAX(period) FROM master.company_region_revenue WHERE company_id = ?) "
            "ORDER BY COALESCE(income, 0) DESC LIMIT 30", (cid, cid),
        )
        tags = _rows(
            con,
            "SELECT tag, score, basis, evidence_id FROM master.company_tag WHERE company_id = ? "
            "ORDER BY score DESC, tag ASC", (cid,),
        )
        aliases = _rows(
            con,
            "SELECT alias, alias_type FROM master.company_alias WHERE company_id = ? LIMIT 20", (cid,),
        )

    overseas = _one(
        con,
        "SELECT period, overseas_income, overseas_ratio, total_income, top_regions, "
        "region_count, band, quality, evidence_id FROM intel.overseas_revenue WHERE company_id = ?",
        (cid,),
    )

    needs = _rows(
        con,
        "SELECT s.product_line, COALESCE(s.label, p.name) AS label, s.strength, "
        "s.est_low_usd, s.est_high_usd, s.basis, COALESCE(s.is_estimate, 1) AS is_estimate, "
        "s.confidence, s.evidence_id, p.name AS line_name, p.category, p.description "
        "FROM intel.need_score s LEFT JOIN intel.product_line p ON p.code = s.product_line "
        "WHERE s.company_id = ? ORDER BY s.strength DESC, s.est_high_usd DESC", (cid,),
    )

    timeline_total = _scalar(con, "SELECT COUNT(*) FROM outbound_timeline WHERE company_id = ?", (cid,))
    timeline = _rows(
        con,
        "SELECT event_id, event_type, event_subtype, title, event_date, host_country, stage, "
        "amount_usd_low, amount_usd_high, source_url, evidence_id "
        "FROM outbound_timeline WHERE company_id = ? ORDER BY COALESCE(event_date,'') DESC, event_id ASC",
        (cid,),
    )

    ev_ids = set()
    for r in needs:
        ev_ids.add(r.get("evidence_id"))
    for r in timeline:
        ev_ids.add(r.get("evidence_id"))
    for r in tags:
        ev_ids.add(r.get("evidence_id"))
    for r in holders:
        ev_ids.add(r.get("evidence_id"))
    for r in region_revenue:
        ev_ids.add(r.get("evidence_id"))
    if master:
        ev_ids.add(master.get("evidence_id"))
    if overseas:
        ev_ids.add(overseas.get("evidence_id"))
    evidence_refs = _evidence_map(con, ev_ids)

    # 出海意愿与战略指数（OEI/ODR/OCC）：来自分析产物 CSV，按 company_id 实时对齐
    try:
        from ..analysis import enterprise as _ENTERPRISE
        enterprise_score = _ENTERPRISE.company_score(con, cid)
    except Exception:
        enterprise_score = None

    return {
        "company": base,
        "stage_detail": stage_detail,
        "master": master,
        "executives": executives,
        "shareholders": holders,
        "region_revenue": region_revenue,
        "tags": tags,
        "aliases": aliases,
        "overseas": overseas,
        "needs": needs,
        "timeline": timeline,
        "timeline_total": timeline_total,
        "evidence_refs": evidence_refs,
        "enterprise_score": enterprise_score,
    }


# ---------------------------------------------------------------- needs / opportunities

_NEED_FROM = (
    " FROM need_matrix n "
    "JOIN intel.need_score s ON s.company_id = n.company_id AND s.product_line = n.product_line "
    "LEFT JOIN company_360 c ON c.company_id = n.company_id "
    "LEFT JOIN intel.company_stage cs ON cs.company_id = n.company_id "
)

_NEED_SELECT = (
    "SELECT n.company_id, COALESCE(NULLIF(n.name,''), cs.name, n.company_id) AS name, "
    "n.product_line, n.label, n.strength, n.est_low_usd, n.est_high_usd, n.basis, n.confidence, "
    "COALESCE(s.is_estimate, 1) AS is_estimate, s.evidence_id, "
    "c.industry_l1, c.industry_l2, c.province, COALESCE(c.stage, cs.stage) AS stage, "
    "COALESCE(c.stage_label, cs.stage_label) AS stage_label, c.overseas_band, c.overseas_ratio, "
    "CASE WHEN n.company_id LIKE 'CN:NAME:%' THEN 1 ELSE 0 END AS is_shadow "
)


def _need_where(line, min_strength, industry, stage, band, province, q, include_shadow):
    where, params = [], []
    lines = _csv(line)
    if lines:
        where.append("n.product_line IN (%s)" % _placeholders(lines))
        params += lines
    if min_strength is not None and float(min_strength) > 0:
        where.append("n.strength >= ?")
        params.append(float(min_strength))
    if industry:
        where.append("(c.industry_l1 = ? OR c.industry_l2 = ?)")
        params += [industry, industry]
    stages = _csv(stage)
    if stages:
        where.append("COALESCE(c.stage, cs.stage) IN (%s)" % _placeholders(stages))
        params += stages
    if band:
        where.append("c.overseas_band = ?")
        params.append(band)
    if province:
        where.append("c.province = ?")
        params.append(province)
    if q:
        lk = _like(q.strip())
        where.append("(n.name LIKE ? ESCAPE '\\' OR n.company_id LIKE ? ESCAPE '\\')")
        params += [lk, lk]
    if not include_shadow:
        where.append("n.company_id NOT LIKE 'CN:NAME:%'")
    return (" WHERE " + " AND ".join(where)) if where else "", params


def list_needs(
    con, line: str = "", min_strength: float = 0, industry: str = "", stage: str = "",
    band: str = "", province: str = "", q: str = "", include_shadow: bool = False,
    sort: str = "strength", limit: int = 50, offset: int = 0,
) -> dict:
    where, params = _need_where(line, min_strength, industry, stage, band, province, q, include_shadow)
    total = _scalar(con, "SELECT COUNT(*)" + _NEED_FROM + where, params)
    order = (
        "n.strength DESC, n.est_high_usd DESC, n.company_id ASC, n.product_line ASC"
        if sort != "est_high"
        else "n.est_high_usd DESC, n.strength DESC, n.company_id ASC, n.product_line ASC"
    )
    items = _rows(
        con, _NEED_SELECT + _NEED_FROM + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        params + [limit, offset],
    )
    return {"total": total, "limit": limit, "offset": offset, "sort": sort, "filters": {
        "line": line, "min_strength": min_strength, "industry": industry, "stage": stage,
        "band": band, "province": province, "q": q, "include_shadow": include_shadow,
    }, "items": items}


def opportunities(
    con, per_line: int = 12, line: str = "", min_strength: float = 0, industry: str = "",
    stage: str = "", band: str = "", q: str = "", include_shadow: bool = False,
) -> dict:
    lines = product_line_stats(con)
    wanted = set(_csv(line))
    out = []
    for pl in lines:
        if wanted and pl["code"] not in wanted:
            continue
        res = list_needs(
            con, line=pl["code"], min_strength=min_strength, industry=industry, stage=stage,
            band=band, q=q, include_shadow=include_shadow, sort="strength",
            limit=per_line, offset=0,
        )
        out.append({
            "code": pl["code"], "name": pl["name"], "category": pl["category"],
            "description": pl["description"], "sort_order": pl["sort_order"],
            "n": pl["n"], "avg_strength": pl["avg_strength"], "max_strength": pl["max_strength"],
            "ge60": pl["ge60"], "ge80": pl["ge80"], "matched_total": res["total"],
            "items": res["items"],
        })
    return {
        "per_line": per_line, "lines": out,
        "note": "strength 为 0–100 启发式分，不是违约概率；est_low_usd / est_high_usd 为规则估算（is_estimate=1），不是报价或授信依据。",
    }


# ---------------------------------------------------------------- evidence / datasets

def evidence_slice(con, ids, excerpt_limit: int = 400) -> dict:
    """Compact evidence map used by the offline snapshot."""
    out = {}
    for eid, r in _evidence_map(con, ids).items():
        excerpt = r.get("excerpt") or ""
        truncated = len(excerpt) > excerpt_limit
        out[eid] = {
            "evidence_id": eid, "dataset_id": r.get("dataset_id"), "url": r.get("url"),
            "captured_at": r.get("captured_at"),
            "content_sha256": r.get("content_sha256"),
            "excerpt": excerpt[:excerpt_limit] if truncated else excerpt,
            "excerpt_truncated": True if truncated else False,
        }
    return out


def evidence_detail(con, evidence_id: str) -> dict | None:
    eid = (evidence_id or "").strip()
    if not eid:
        return None
    r = _one(con, "SELECT * FROM evidence.evidence WHERE evidence_id = ?", (eid,))
    if r is None:
        return None
    raw = r.get("raw_json")
    if raw is not None and len(raw) > 20000:
        r["raw_json"] = raw[:20000]
        r["raw_json_truncated"] = True
    else:
        r["raw_json_truncated"] = False

    dataset = _one(con, "SELECT * FROM evidence.dataset WHERE dataset_id = ?", (r.get("dataset_id"),))
    audit_event = None
    if dataset and dataset.get("audit_event_id"):
        audit_event = _one(
            con,
            "SELECT seq, event_id, occurred_at, actor, action, object_type, object_id, "
            "payload_json, prev_hash, payload_hash, chain_hash FROM evidence.audit_events WHERE event_id = ?",
            (dataset["audit_event_id"],),
        )

    timeline_total = _scalar(
        con, "SELECT COUNT(*) FROM outbound_timeline WHERE evidence_id = ?", (eid,)
    )
    timeline = _rows(
        con,
        "SELECT event_id, company_id, company_name, event_type, event_subtype, title, "
        "event_date, host_country, stage FROM outbound_timeline WHERE evidence_id = ? "
        "ORDER BY COALESCE(event_date,'') DESC LIMIT 20", (eid,),
    )
    needs_total = _scalar(
        con, "SELECT COUNT(*) FROM intel.need_score WHERE evidence_id = ?", (eid,)
    )
    needs = _rows(
        con,
        "SELECT s.company_id, COALESCE(n.name, s.company_id) AS name, s.product_line, s.label, "
        "s.strength, s.est_low_usd, s.est_high_usd, s.basis, COALESCE(s.is_estimate,1) AS is_estimate "
        "FROM intel.need_score s LEFT JOIN need_matrix n "
        "ON n.company_id = s.company_id AND n.product_line = s.product_line "
        "WHERE s.evidence_id = ? ORDER BY s.strength DESC LIMIT 20", (eid,),
    )
    companies = _rows(
        con,
        "SELECT c.company_id, c.name FROM company_360 c JOIN master.company m ON m.company_id = c.company_id "
        "WHERE m.evidence_id = ? LIMIT 10", (eid,),
    )
    tags = _rows(
        con,
        "SELECT company_id, tag, score, basis FROM master.company_tag WHERE evidence_id = ? LIMIT 20",
        (eid,),
    )
    overseas = _rows(
        con,
        "SELECT o.company_id, c.name, o.period, o.overseas_ratio, o.band, o.quality "
        "FROM intel.overseas_revenue o LEFT JOIN company_360 c ON c.company_id = o.company_id "
        "WHERE o.evidence_id = ? LIMIT 10", (eid,),
    )
    region_rows = _rows(
        con,
        "SELECT company_id, period, item_name, is_foreign, income, ratio "
        "FROM master.company_region_revenue WHERE evidence_id = ? LIMIT 10", (eid,),
    )
    return {
        "evidence": r,
        "dataset": dataset,
        "audit_event": audit_event,
        "references": {
            "timeline_total": timeline_total, "timeline": timeline,
            "needs_total": needs_total, "needs": needs,
            "companies": companies, "tags": tags, "overseas": overseas,
            "region_rows": region_rows,
        },
    }


def datasets_payload(con) -> dict:
    items = _rows(
        con,
        "SELECT d.dataset_id, d.name, d.kind, d.path, d.rows, d.captured_at, d.as_of, d.sha256, "
        "d.confidence, d.integration_mode, d.evidence_digest, d.audit_event_id, d.notes, "
        "(SELECT COUNT(*) FROM evidence.evidence e WHERE e.dataset_id = d.dataset_id) AS evidence_rows, "
        "a.chain_hash AS audit_chain_hash, a.occurred_at AS audit_occurred_at, a.action AS audit_action "
        "FROM evidence.dataset d LEFT JOIN evidence.audit_events a ON a.event_id = d.audit_event_id "
        "ORDER BY d.rows DESC, d.dataset_id ASC",
    )
    for it in items:
        it["rows_match"] = (it.get("rows") or 0) == (it.get("evidence_rows") or 0)
    return {
        "total": len(items),
        "total_rows": sum((it.get("rows") or 0) for it in items),
        "total_evidence_rows": sum((it.get("evidence_rows") or 0) for it in items),
        "items": items,
    }


# ---------------------------------------------------------------- audit / boundary / meta

def _manifest_reconciliation(con, manifest: dict, verify: dict) -> list[dict]:
    c = manifest.get("counts") or {}
    cov = verify.get("coverage") or {}

    def g(*path, default=None):
        cur = c
        for p in path:
            if not isinstance(cur, dict) or p not in cur:
                return default
            cur = cur[p]
        return cur

    specs = [
        ("company", "A 股主体", g("master", "company"), "SELECT COUNT(*) FROM master.company"),
        ("shareholder", "十大股东行", g("shareholders", "shareholder"),
         "SELECT COUNT(*) FROM master.company_shareholder"),
        ("region_revenue", "分地区收入行", g("region", "region_revenue"),
         "SELECT COUNT(*) FROM master.company_region_revenue"),
        ("announcement", "公告", g("announcements", "announcement"),
         "SELECT COUNT(*) FROM signal.announcement"),
        ("award", "中标合同", g("announcements", "award"), "SELECT COUNT(*) FROM signal.award"),
        ("odi_event", "境外投资事件", g("announcements", "odi_event"),
         "SELECT COUNT(*) FROM odi.odi_event"),
        ("ip_signal", "知识产权信号", g("announcements", "ip_signal"),
         "SELECT COUNT(*) FROM patent.ip_signal"),
        ("tender", "招标台账", g("legacy", "tender"), "SELECT COUNT(*) FROM signal.tender"),
        ("stage_rows", "阶段评分主体", g("stages", "stage_rows"),
         "SELECT COUNT(*) FROM intel.company_stage"),
        ("need", "需求评分", g("warehouse", "need"), "SELECT COUNT(*) FROM need_matrix"),
        ("signal_events", "统一事件", g("signal_events"), "SELECT COUNT(*) FROM outbound_timeline"),
        ("overseas_scale", "境外收入刻度行", g("warehouse", "overseas_scale"),
         "SELECT COUNT(*) FROM intel.overseas_revenue"),
        ("overseas_positive", "境外收入刻度主体（占比>0）", g("overseas_revenue"),
         "SELECT COUNT(*) FROM company_360 WHERE overseas_band IS NOT NULL AND overseas_band <> '无'"),
        ("datasets", "已登记数据集", g("datasets"), "SELECT COUNT(*) FROM evidence.dataset"),
        ("evidence", "证据行", cov.get("证据行"), "SELECT COUNT(*) FROM evidence.evidence"),
        ("audit_events", "审计事件", cov.get("审计事件"), "SELECT COUNT(*) FROM evidence.audit_events"),
        ("shadow", "影子主体", cov.get("未归并影子主体（港股/其他）"),
         "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'"),
    ]
    out = []
    for key, label, manifest_value, sql in specs:
        live = _scalar(con, sql)
        out.append({
            "key": key, "label": label, "manifest": manifest_value, "live": live,
            "match": (manifest_value is None) or (manifest_value == live),
            "sql": sql,
        })
    return out


def audit_payload(con, directory=None) -> dict:
    d = resolve_db_dir(directory)
    verify = _read_json(d / "verify.json")
    manifest = _read_json(d / "build_manifest.json")
    chain = verify.get("chain") or {}
    checks = verify.get("checks") or []
    events = _rows(
        con,
        "SELECT seq, event_id, occurred_at, actor, action, object_type, object_id, "
        "substr(payload_json,1,300) AS payload_preview, prev_hash, payload_hash, chain_hash "
        "FROM evidence.audit_events ORDER BY seq DESC",
    )
    gaps = _rows(con, "SELECT * FROM evidence.data_gap ORDER BY gap_id")
    build_runs = _rows(
        con,
        "SELECT run_id, started_at, finished_at, status, substr(counts_json,1,200) AS counts_preview "
        "FROM evidence.build_run ORDER BY finished_at DESC LIMIT 10",
    )
    audit_chain_ok_db = _scalar(
        con,
        "SELECT COUNT(*) FROM evidence.audit_events WHERE chain_hash IS NULL OR chain_hash = ''",
    )
    return {
        "verify": verify,
        "manifest": manifest,
        "chain": {
            "ok": bool(chain.get("ok")),
            "events_checked": chain.get("events_checked"),
            "datasets_checked": chain.get("datasets_checked"),
            "evidence_checked": chain.get("evidence_checked"),
            "problems": chain.get("problems") or [],
            "last_hash": chain.get("last_hash"),
        },
        "checks_total": len(checks),
        "checks_failed": sum(1 for c in checks if not c.get("ok")),
        "checks": checks,
        "reconciliation": _manifest_reconciliation(con, manifest, verify),
        "events_total": len(events),
        "events": events,
        "gaps": gaps,
        "build_runs": build_runs,
        "events_without_chain_hash": audit_chain_ok_db,
    }


def boundary_payload(con, directory=None) -> dict:
    company_360 = _scalar(con, "SELECT COUNT(*) FROM company_360")
    shadow = _scalar(con, "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'")
    stage_rows = _scalar(con, "SELECT COUNT(*) FROM intel.company_stage")
    no_region = _scalar(
        con,
        "SELECT COUNT(*) FROM company_360 c WHERE NOT EXISTS "
        "(SELECT 1 FROM intel.overseas_revenue o WHERE o.company_id = c.company_id)",
    )
    no_holders = _scalar(
        con,
        "SELECT COUNT(*) FROM company_360 c WHERE NOT EXISTS "
        "(SELECT 1 FROM master.company_shareholder s WHERE s.company_id = c.company_id)",
    )
    single_row = _scalar(con, "SELECT COUNT(*) FROM intel.overseas_revenue WHERE quality = '仅单行披露'")
    ratio_gt1 = _scalar(con, "SELECT COUNT(*) FROM master.company_region_revenue WHERE ratio > 1")
    needs_total = _scalar(con, "SELECT COUNT(*) FROM intel.need_score")
    needs_est = _scalar(con, "SELECT COUNT(*) FROM intel.need_score WHERE is_estimate = 1")
    needs_companies = _scalar(con, "SELECT COUNT(DISTINCT company_id) FROM intel.need_score")
    lines = _scalar(con, "SELECT COUNT(*) FROM intel.product_line")
    shadow_stage = _rows(
        con,
        "SELECT stage, COUNT(*) AS n FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%' GROUP BY stage ORDER BY stage",
    )
    verify = _read_json(resolve_db_dir(directory) / "verify.json")
    chain = verify.get("chain") or {}
    gaps = _rows(con, "SELECT gap_id, dataset_id, gap_type, detail, affected_rows, action FROM evidence.data_gap ORDER BY gap_id")
    return {
        "scope": [
            {"key": "companies", "label": "主体池范围", "value": company_360, "unit": "家",
             "statement": "仅覆盖 A 股上市主体（东财 F10 转引年报口径），非上市工商全量未接入（缺口 G3）。",
             "source": "company_360"},
            {"key": "stage_rows", "label": "阶段表行数", "value": stage_rows, "unit": "行",
             "statement": "A 股 %d 家全覆盖（无信号者显式落 S0）+ 未归并影子主体 %d 家。" % (company_360, shadow),
             "source": "intel.company_stage"},
            {"key": "shadow", "label": "影子主体", "value": shadow, "unit": "个",
             "statement": "公告披露的港股/其他主体（CN:NAME:*），不编造主体、不强行并入 A 股主表；榜单默认排除，接口可用 include_shadow=1 查看并带 is_shadow 标识。",
             "source": "intel.company_stage (CN:NAME:*)", "extra": shadow_stage},
            {"key": "no_region", "label": "无主营构成（分地区收入）", "value": no_region, "unit": "家",
             "statement": "多为退市/风险警示或源头无数据；缺失不补零、不编造，境外分档显示为“未披露主营构成”。",
             "source": "company_360 ⟕ intel.overseas_revenue"},
            {"key": "no_holders", "label": "无十大股东", "value": no_holders, "unit": "家",
             "statement": "同批退市/无定期报告，源头无十大股东数据；company_shareholder 覆盖 %d/%d 家。" % (company_360 - no_holders, company_360),
             "source": "master.company_shareholder"},
            {"key": "single_row", "label": "仅单行披露", "value": single_row, "unit": "家",
             "statement": "整期只有一行地区披露，quality='仅单行披露'，占比仅供参考。",
             "source": "intel.overseas_revenue.quality"},
            {"key": "ratio_gt1", "label": "占比>1 的行", "value": ratio_gt1, "unit": "行",
             "statement": "披露比例 >1（分部间重叠/口径不一致），保留原值不改写，派生层按金额复算并截断 [0,1]，仅作提示。",
             "source": "master.company_region_revenue.ratio"},
            {"key": "needs", "label": "需求评分", "value": needs_total, "unit": "条",
             "statement": "%d 个主体 × %d 条产品线；其中 %d 条带 is_estimate=1（全部）。强度为 0–100 启发式规则分，不是违约概率。" % (needs_companies, lines, needs_est),
             "source": "intel.need_score"},
        ],
        "estimates": [
            {"title": "需求规模区间（est_low_usd / est_high_usd）",
             "text": "规则估算：上限取 max(公告金额区间, 境外收入/7.1 × 6% × 1e6)（“境外收入 6% 金融渗透”），下限按比例放大；全部记录 is_estimate=1，不是报价、授信或收入预测。"},
            {"title": "境外投资金额（odi_event.amount_usd_low/high）",
             "text": "由公告标题抽取、按 7.10 汇率折算并给 ±15% 区间，一律标 is_estimate=1。"},
            {"title": "需求强度（strength）",
             "text": "按阶段/境外收入占比/国别覆盖/中标等规则加权得到的 0–100 启发式分，不是违约概率或授信评级。"},
            {"title": "阶段（S0–S4）",
             "text": "规则引擎推断（05_intel 只放推断），阈值 ≥60 S4 深耕 / ≥45 S3 运营 / ≥20 S2 落地 / >0 S1 筹备 / 0 S0 未观测；无信号无境外收入显式落 S0。"},
        ],
        "discipline": [
            "事实与推断分库：01–04/07 为事实，05 只放推断，06 为唯一证据源；总库只读物化。",
            "缺失不补零、不编造：无数据字段显示“无数据 / 未披露”，不参与求和。",
            "证据可点回：页面/榜单上任意结论可追溯到 evidence_id → 证据行 → 数据集 → 审计事件 → 链哈希。",
            "国别口径：公告标题抽取，odi_event 仅部分能落到国别、award 更少，国别结论只做“下限”用。",
            "公告分类只基于标题，未读 PDF 正文，属“高召回、中精度”。",
        ],
        "gaps": gaps,
        "verify_summary": {
            "ok": bool(verify.get("ok")), "chain_ok": bool(chain.get("ok")),
            "checks_total": len(verify.get("checks") or []),
            "checks_failed": sum(1 for c in (verify.get("checks") or []) if not c.get("ok")),
            "evidence_checked": chain.get("evidence_checked"),
            "datasets_checked": chain.get("datasets_checked"),
            "events_checked": chain.get("events_checked"),
        },
        "v3_note": "旧 Web 终端（前端模块/v3_legacy/compass.html、数据分析模块.core.cli serve，默认端口 8787）展示的是 2026-12-15 v3 冻结快照（数据存储模块/exports/snapshot.json 与 数据存储模块/legacy_v3/compass.sqlite3），仅作历史存档，不再作为现行数据口径；本 v4 页面/API 的所有数字均实时来自 数据存储模块/database 的 v4 分域多库。",
    }


def meta_payload(con, directory=None, generated_at: str | None = None) -> dict:
    d = resolve_db_dir(directory)
    manifest = _read_json(d / "build_manifest.json")
    verify = _read_json(d / "verify.json")
    counts = manifest.get("counts") or {}
    checks = verify.get("checks") or []
    chain = verify.get("chain") or {}
    return {
        "schema": "compass.v4.meta/1",
        "generated_at": generated_at or _now_iso(),
        "source_run_id": manifest.get("run_id"),
        "db_dir": str(d),
        "db_files": dict(DB_FILES),
        "table_counts": live_counts(con),
        "manifest_summary": {
            "file": "数据存储模块/database/build_manifest.json",
            "run_id": manifest.get("run_id"),
            "digests": manifest.get("digests") or {},
            "counts_keys": sorted(counts.keys()),
            "warehouse_digest": (manifest.get("digests") or {}).get("warehouse"),
        },
        "verify_summary": {
            "file": "数据存储模块/database/verify.json",
            "ok": verify.get("ok"),
            "checks_total": len(checks),
            "checks_failed": sum(1 for c in checks if not c.get("ok")),
            "chain_ok": chain.get("ok"),
            "evidence_checked": chain.get("evidence_checked"),
            "datasets_checked": chain.get("datasets_checked"),
            "events_checked": chain.get("events_checked"),
            "last_hash": chain.get("last_hash"),
        },
        "read_only": True,
    }