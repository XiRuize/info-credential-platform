# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .config import AS_OF
from .db import rows, one, scalar
from .evidence import EvidenceWriter
from .normalize import norm_name

SIGNAL_FIELDS = (
    "s.signal_id, s.entity_id, s.entity_name, s.signal_type, s.title, s.summary, "
    "s.country, s.sector, s.stage, s.stage_label, s.event_date, s.detected_at, "
    "s.amount_text, s.amount_usd_low, s.amount_usd_high, s.is_estimate, s.confidence, "
    "s.source, s.source_url, s.evidence_id"
)


def _json(value: Any, default: Any = None) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def _meta(conn: sqlite3.Connection) -> dict[str, Any]:
    out = {}
    for r in conn.execute("SELECT key,value FROM meta"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except Exception:
            out[r["key"]] = r["value"]
    return out


def _signal(conn: sqlite3.Connection, r: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(r)
    d["amount_low"] = d.pop("amount_usd_low", None)
    d["amount_high"] = d.pop("amount_usd_high", None)
    d["id"] = d.pop("signal_id")
    return d


def list_signals(conn: sqlite3.Connection, *, q: str = "", signal_type: str = "",
                 stage: str = "", country: str = "", confidence: str = "",
                 limit: int = 100, offset: int = 0, order: str = "date") -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if q:
        where.append("(s.title LIKE ? OR s.summary LIKE ? OR s.entity_name LIKE ? OR s.country LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like]
    if signal_type:
        where.append("s.signal_type=?")
        params.append(signal_type)
    if stage:
        where.append("s.stage=?")
        params.append(stage)
    if country:
        where.append("s.country LIKE ?")
        params.append(f"%{country}%")
    if confidence:
        where.append("s.confidence LIKE ?")
        params.append(f"{confidence}%")
    w = " AND ".join(where)
    order_sql = "s.event_date IS NULL, s.event_date DESC, s.signal_id"
    if order == "amount":
        order_sql = "s.amount_usd_high IS NULL, s.amount_usd_high DESC, s.event_date DESC"
    total = int(scalar(conn, f"SELECT COUNT(*) FROM signals s WHERE {w}", params) or 0)
    items = rows(
        conn,
        f"SELECT {SIGNAL_FIELDS}, e.heat AS entity_heat, e.ticker AS ticker, e.industry AS entity_industry "
        f"FROM signals s LEFT JOIN entities e ON e.entity_id=s.entity_id WHERE {w} "
        f"ORDER BY {order_sql} LIMIT ? OFFSET ?",
        params + [limit, offset],
    )
    return {"total": total, "items": [_signal(conn, x) for x in items]}


def _entity_base(conn: sqlite3.Connection, r: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    e = dict(r)
    e["meta"] = _json(e.pop("meta_json", "{}"), {})
    e["id"] = e["entity_id"]
    return e


def _enrich_entity(conn: sqlite3.Connection, e: dict[str, Any]) -> dict[str, Any]:
    eid = e["entity_id"]
    needs = rows(conn, "SELECT * FROM needs WHERE entity_id=? ORDER BY strength DESC", (eid,))
    for n in needs:
        n["amount_high"] = n.pop("est_high_usd", None)
        n["amount_low"] = n.pop("est_low_usd", None)
    sigs = rows(conn, f"SELECT {SIGNAL_FIELDS} FROM signals s WHERE s.entity_id=? "
                      f"ORDER BY s.event_date IS NULL, s.event_date DESC", (eid,))
    e["signals"] = [_signal(conn, s) for s in sigs]
    e["needs"] = needs
    e["contacts"] = rows(
        conn,
        "SELECT contact_id,company_name,email,email_type,role,source,source_url,confidence,"
        "collected_at,phone,website,notes,evidence_id FROM contacts WHERE entity_id=? ORDER BY email_type,email",
        (eid,),
    )
    a = None
    ticker = e.get("ticker") or ""
    if ticker and ticker.upper().endswith((".SH", ".SZ", ".BJ")):
        a = one(conn,
                "SELECT code,abbr,full_name,industry,province,email,website,confidence,source,evidence_id "
                "FROM a_share_companies WHERE code=?", (ticker,))
    e["a_share"] = a
    cc: dict[str, int] = {}
    for s in e["signals"]:
        for c in (s.get("country") or "").replace("、", ",").replace("，", ",").split(","):
            c = c.strip()
            if c and c not in ("多国/待核", "待核"):
                cc[c] = cc.get(c, 0) + 1
    e["countries"] = [{"name": k, "count": v} for k, v in sorted(cc.items(), key=lambda x: (-x[1], x[0]))]
    e["stage_counts"] = {}
    for s in e["signals"]:
        e["stage_counts"][s["stage"]] = e["stage_counts"].get(s["stage"], 0) + 1
    e["signal_count"] = len(e["signals"])
    e["project_count"] = sum(1 for s in e["signals"] if s["signal_type"] == "overseas_project")
    e["dynamic_count"] = sum(1 for s in e["signals"] if s["signal_type"] == "overseas_dynamic")
    e["needs"] = sorted(e["needs"], key=lambda n: -(n.get("strength") or 0))
    return e


def list_entities(conn: sqlite3.Connection, *, q: str = "", stage: str = "", country: str = "",
                  limit: int = 100, offset: int = 0) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if q:
        where.append("(e.name LIKE ? OR e.ticker LIKE ? OR e.industry LIKE ? OR e.profile LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like]
    if stage:
        where.append("e.stage=?")
        params.append(stage)
    if country:
        where.append("EXISTS(SELECT 1 FROM signals s WHERE s.entity_id=e.entity_id AND s.country LIKE ?)")
        params.append(f"%{country}%")
    w = " AND ".join(where)
    total = int(scalar(conn, f"SELECT COUNT(*) FROM entities e WHERE {w}", params) or 0)
    items = rows(conn, f"SELECT e.* FROM entities e WHERE {w} ORDER BY e.heat DESC, e.name LIMIT ? OFFSET ?",
                 params + [limit, offset])
    return {"total": total, "items": [_enrich_entity(conn, _entity_base(conn, r)) for r in items]}


def get_entity(conn: sqlite3.Connection, entity_id: str) -> dict[str, Any] | None:
    r = one(conn, "SELECT * FROM entities WHERE entity_id=?", (entity_id,))
    if not r:
        return None
    return _enrich_entity(conn, _entity_base(conn, r))


def list_tenders(conn: sqlite3.Connection, *, q: str = "", country: str = "", status: str = "",
                 category: str = "", due: str = "", limit: int = 50, offset: int = 0,
                 sort: str = "importance") -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if q:
        where.append("(t.title LIKE ? OR t.owner LIKE ? OR t.tender_no LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like]
    if country:
        where.append("t.country=?")
        params.append(country)
    if status:
        where.append("t.status_group=?")
        params.append(status)
    if category:
        where.append("t.category_group=?")
        params.append(category)
    if due == "open":
        where.append("t.due_state='open'")
    elif due == "expired":
        where.append("t.due_state='expired'")
    w = " AND ".join(where)
    order_sql = {
        "importance": "t.importance DESC, t.due_date IS NULL, t.due_date ASC",
        "due": "t.due_date IS NULL, t.due_date ASC, t.importance DESC",
        "publish": "t.publish_date IS NULL, t.publish_date DESC",
    }.get(sort, "t.importance DESC, t.due_date ASC")
    total = int(scalar(conn, f"SELECT COUNT(*) FROM tenders t WHERE {w}", params) or 0)
    items = rows(conn,
                 f"SELECT t.tender_id,t.country,t.tender_no,t.title,t.owner,t.category,t.category_group,"
                 f"t.status_raw,t.status_group,t.due_date,t.publish_date,t.bid_bond,t.platform,t.confidence,"
                 f"t.source_url,t.due_state,t.importance,t.evidence_id,t.source_sheet,t.source_row "
                 f"FROM tenders t WHERE {w} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                 params + [limit, offset])
    return {"total": total, "items": items}


def tender_facets(conn: sqlite3.Connection) -> dict[str, Any]:
    return {
        "by_country": rows(conn, "SELECT country, COUNT(*) AS total, "
                           "SUM(CASE WHEN status_group='active' THEN 1 ELSE 0 END) AS active, "
                           "SUM(CASE WHEN status_group='awarded' THEN 1 ELSE 0 END) AS awarded, "
                           "SUM(CASE WHEN status_group='closed' THEN 1 ELSE 0 END) AS closed, "
                           "SUM(CASE WHEN status_group='history' THEN 1 ELSE 0 END) AS history "
                           "FROM tenders GROUP BY country ORDER BY total DESC"),
        "by_category": rows(conn, "SELECT category_group, COUNT(*) AS total, "
                            "SUM(CASE WHEN status_group='active' THEN 1 ELSE 0 END) AS active "
                            "FROM tenders GROUP BY category_group ORDER BY total DESC"),
        "by_status": rows(conn, "SELECT status_group, COUNT(*) AS count FROM tenders GROUP BY status_group"),
        "by_due": rows(conn, "SELECT due_state, COUNT(*) AS count FROM tenders "
                       "WHERE status_group='active' GROUP BY due_state"),
        "by_country_category": rows(conn, "SELECT country,category_group,COUNT(*) AS count,"
                                     "SUM(CASE WHEN status_group='active' THEN 1 ELSE 0 END) AS active "
                                     "FROM tenders WHERE status_group='active' GROUP BY country,category_group"),
    }


def wealth_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    current = int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_current=1") or 0)
    legacy = int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_legacy_only=1") or 0)
    unique_names = len({
        (norm_name(r["name_cn"]) + "|" + norm_name(r["name_en"])).strip("|")
        for r in conn.execute("SELECT name_cn,name_en FROM wealth_people WHERE is_current=1")
    })
    return {
        "current_records": current,
        "current_unique_names": unique_names,
        "legacy_people": legacy,
        "total_people": int(scalar(conn, "SELECT COUNT(*) FROM wealth_people") or 0),
        "current_total_bn_usd": round(float(scalar(conn, "SELECT COALESCE(SUM(wealth_2025_bn),0) FROM wealth_people WHERE is_current=1") or 0), 2),
        "china_related": int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_current=1 AND is_china_related=1") or 0),
        "duplicate_current": int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_current=1 AND duplicate_name=1") or 0),
        "countries": int(scalar(conn, "SELECT COUNT(DISTINCT country) FROM wealth_people WHERE is_current=1") or 0),
        "by_region": rows(conn, "SELECT region_group,COUNT(*) AS count,ROUND(SUM(wealth_2025_bn),1) AS wealth_bn "
                          "FROM wealth_people WHERE is_current=1 GROUP BY region_group ORDER BY count DESC"),
        "by_country": rows(conn, "SELECT country,COUNT(*) AS count,ROUND(SUM(wealth_2025_bn),1) AS wealth_bn "
                           "FROM wealth_people WHERE is_current=1 GROUP BY country ORDER BY count DESC LIMIT 25"),
        "by_industry": rows(conn, "SELECT industry,COUNT(*) AS count,ROUND(SUM(wealth_2025_bn),1) AS wealth_bn "
                           "FROM wealth_people WHERE is_current=1 GROUP BY industry ORDER BY count DESC LIMIT 15"),
        "top": rows(conn, "SELECT person_id,name_cn,name_en,country,company,industry,wealth_2025_bn,rank_2025,is_china_related "
                    "FROM wealth_people WHERE is_current=1 ORDER BY wealth_2025_bn IS NULL, wealth_2025_bn DESC LIMIT 20"),
        "china_top": rows(conn, "SELECT person_id,name_cn,name_en,country,company,industry,wealth_2025_bn,rank_2025 "
                           "FROM wealth_people WHERE is_current=1 AND is_china_related=1 ORDER BY wealth_2025_bn IS NULL, wealth_2025_bn DESC LIMIT 15"),
    }


def list_wealth(conn: sqlite3.Connection, *, q: str = "", country: str = "", region: str = "",
                current_only: bool = True, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    where = ["1=1"]
    params: list[Any] = []
    if current_only:
        where.append("is_current=1")
    if q:
        where.append("(name_cn LIKE ? OR name_en LIKE ? OR company LIKE ? OR industry LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like]
    if country:
        where.append("country LIKE ?")
        params.append(f"%{country}%")
    if region:
        where.append("region_group=?")
        params.append(region)
    w = " AND ".join(where)
    total = int(scalar(conn, f"SELECT COUNT(*) FROM wealth_people WHERE {w}", params) or 0)
    items = rows(conn, f"SELECT person_id,name_cn,name_en,country,region_group,company,industry,generation,"
                 f"wealth_2025_bn,rank_2025,trajectory,source,is_china_related,is_current,is_legacy_only,duplicate_name "
                 f"FROM wealth_people WHERE {w} ORDER BY is_current DESC, wealth_2025_bn IS NULL, wealth_2025_bn DESC, name_cn "
                 f"LIMIT ? OFFSET ?", params + [limit, offset])
    return {"total": total, "items": items}


def contacts_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    master = rows(conn, "SELECT code,abbr,full_name,industry,province,email,website,confidence,source,evidence_id "
                  "FROM a_share_companies ORDER BY code")
    chambers = rows(conn, "SELECT chamber_id,region,name,chamber_type,dept_function,email,contact_person,phone,"
                    "website,source,source_url,collected_at,confidence,notes,scope,evidence_id "
                    "FROM chambers ORDER BY scope DESC, region, name")
    overseas = rows(conn, "SELECT c.contact_id,c.entity_id,c.company_name,c.email,c.email_type,c.role,c.source,"
                    "c.source_url,c.confidence,c.collected_at,c.phone,c.website,c.notes,c.evidence_id,e.heat AS entity_heat "
                    "FROM contacts c LEFT JOIN entities e ON e.entity_id=c.entity_id ORDER BY e.heat DESC, c.company_name")
    return {
        "master": master,
        "chambers": chambers,
        "overseas_contacts": overseas,
        "stats": {
            "master_total": len(master),
            "master_with_email": sum(1 for x in master if x.get("email")),
            "master_no_email": sum(1 for x in master if not x.get("email")),
            "chambers_total": len(chambers),
            "chambers_domestic": sum(1 for x in chambers if x.get("scope") == "domestic"),
            "chambers_middle_east": sum(1 for x in chambers if x.get("scope") == "middle_east"),
            "overseas_contacts": len(overseas),
            "overseas_companies": len({x.get("company_name") for x in overseas}),
        },
    }


def ecosystem_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    channels = rows(conn, "SELECT channel_id,name,line,group_name,category,detail,scale,qualification,overseas,"
                    "finance,contact,sources_json,verification,role,reason,notes,evidence_id "
                    "FROM channels ORDER BY CASE role WHEN 'channel' THEN 0 ELSE 1 END, line, name")
    for c in channels:
        c["sources"] = _json(c.pop("sources_json", "[]"), [])
        c["source_count"] = len(c["sources"])
        c["detail"] = (c.get("detail") or "")[:350]
        c["scale"] = (c.get("scale") or "")[:220]
        c["finance"] = (c.get("finance") or "")[:220]
    suppliers = rows(conn, "SELECT supplier_id,name,name_en,country,category,hs_code_cn10,hs_code_sa12,"
                     "source_kind,source_url,verification_state,is_aeo,notes,fetched_at,evidence_id "
                     "FROM gulf_suppliers ORDER BY name")
    return {
        "channels": channels,
        "suppliers": suppliers,
        "stats": {
            "channels": sum(1 for c in channels if c["role"] == "channel"),
            "excluded": sum(1 for c in channels if c["role"] == "excluded"),
            "verify_dist": {v: sum(1 for c in channels if c["role"] == "channel" and c["verification"] == v)
                            for v in ("已核验", "部分核验", "未核验")},
            "suppliers": len(suppliers),
            "supplier_countries": sorted({s["country"] for s in suppliers if s["country"]}),
            "lines": rows(conn, "SELECT line,COUNT(*) AS count FROM channels WHERE role='channel' GROUP BY line ORDER BY count DESC"),
        },
    }


def research_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    datasets = rows(conn, "SELECT dataset_id,path,format,kind,frequency,status,status_reason,coverage_start,coverage_end,"
                    "note,source_id,gaps_count,consumers_count FROM research_datasets ORDER BY dataset_id")
    runs = rows(conn, "SELECT run_id,title,family,created_at,mode,verdict_code,verdict_note,schema_name,path "
                "FROM research_runs ORDER BY created_at DESC, run_id")
    sources = rows(conn, "SELECT source_id,name,source_type,tier,status,status_reason,coverage,upstream "
                   "FROM research_sources ORDER BY status, source_id")
    artifacts = rows(conn, "SELECT artifact_id,tool_id,label,target,period,verdict,confidence,sources_count,path "
                     "FROM analysis_artifacts ORDER BY artifact_id")
    return {
        "datasets": datasets,
        "runs": runs,
        "sources": sources,
        "artifacts": artifacts,
        "stats": {
            "datasets": len(datasets),
            "sources": len(sources),
            "runs": len(runs),
            "sources_active": sum(1 for s in sources if s.get("status") == "ACTIVE"),
            "datasets_available": sum(1 for d in datasets if d.get("status") == "AVAILABLE"),
            "artifacts": len(artifacts),
            "coverage_min": min((d["coverage_start"] for d in datasets if d.get("coverage_start")), default=""),
            "coverage_max": max((d["coverage_end"] for d in datasets if d.get("coverage_end")), default=""),
        },
    }


def tools_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    items = rows(conn, "SELECT * FROM tool_capabilities ORDER BY CASE tool_id WHEN 'valuesight' THEN 0 "
                 "WHEN 'qrg' THEN 1 WHEN 'gulf_sourcing_agent' THEN 2 ELSE 3 END")
    for t in items:
        t["stats"] = _json(t.pop("stats_json", "{}"), {})
        t["capabilities"] = _json(t.pop("capabilities_json", "[]"), [])
    return {"items": items}


def evidence_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    datasets = rows(conn, "SELECT dataset_id,name,kind,path,rows,as_of,captured_at,sha256,confidence,"
                    "integration_mode,evidence_digest,audit_event_id,notes FROM datasets ORDER BY kind, dataset_id")
    gaps = rows(conn, "SELECT * FROM data_gaps ORDER BY affected_rows DESC")
    samples = rows(conn, "SELECT evidence_id,dataset_id,source_file,sheet,row_no,url,captured_at,excerpt,"
                   "content_sha256,reliability FROM evidence ORDER BY dataset_id, row_no LIMIT 120")
    quarantine = int(scalar(conn, "SELECT COUNT(*) FROM quarantine") or 0)
    ev_count = int(scalar(conn, "SELECT COUNT(*) FROM evidence") or 0)
    return {
        "datasets": datasets,
        "gaps": gaps,
        "samples": samples,
        "quarantine_count": quarantine,
        "evidence_count": ev_count,
        "how": [
            {"title": "原件入账", "text": "每条证据先存原始字段/文本的规范化 JSON 与 SHA-256，再进入可重建的对象层；原始文件不随解析结果改写。"},
            {"title": "摘要封存", "text": "每个数据集按内容哈希排序后计算 evidence_digest，写入 datasets 表并 append 到审计链。"},
            {"title": "链式校验", "text": "每次封存与构建写入 audit_events，prev_hash → payload_hash → chain_hash；API 与页面可随时复算。"},
        ],
    }


def overview(conn: sqlite3.Connection, *, top_targets: int = 8, latest_signals: int = 8) -> dict[str, Any]:
    k = {
        "targets": int(scalar(conn, "SELECT COUNT(*) FROM entities WHERE is_target=1") or 0),
        "groups": int(scalar(conn, "SELECT COUNT(*) FROM entities WHERE is_group=1") or 0),
        "signals": int(scalar(conn, "SELECT COUNT(*) FROM signals") or 0),
        "active_tenders": int(scalar(conn, "SELECT COUNT(*) FROM tenders WHERE status_group='active'") or 0),
        "countries": int(scalar(conn, "SELECT COUNT(DISTINCT country) FROM tenders") or 0),
        "wealth_current": int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_current=1") or 0),
        "wealth_china": int(scalar(conn, "SELECT COUNT(*) FROM wealth_people WHERE is_current=1 AND is_china_related=1") or 0),
        "a_share": int(scalar(conn, "SELECT COUNT(*) FROM a_share_companies") or 0),
        "a_share_email": int(scalar(conn, "SELECT COUNT(*) FROM a_share_companies WHERE COALESCE(email,'')<>''") or 0),
        "chambers": int(scalar(conn, "SELECT COUNT(*) FROM chambers") or 0),
        "channels": int(scalar(conn, "SELECT COUNT(*) FROM channels WHERE role='channel'") or 0),
        "suppliers": int(scalar(conn, "SELECT COUNT(*) FROM gulf_suppliers") or 0),
        "evidence": int(scalar(conn, "SELECT COUNT(*) FROM evidence") or 0),
        "research_datasets": int(scalar(conn, "SELECT COUNT(*) FROM research_datasets") or 0),
        "research_runs": int(scalar(conn, "SELECT COUNT(*) FROM research_runs") or 0),
    }
    stages = {code: 0 for code in ("S0", "S1", "S2", "S3", "S4", "S5")}
    for r in conn.execute("SELECT stage,COUNT(*) c FROM signals GROUP BY stage"):
        stages[r["stage"]] = r["c"]
    product_demand = rows(
        conn,
        "SELECT n.product_line,n.label,ROUND(AVG(n.strength),1) AS avg_strength,MAX(n.strength) AS max_strength,"
        "COUNT(DISTINCT n.entity_id) AS entities,ROUND(SUM(CASE WHEN n.strength>=60 THEN 1 ELSE 0 END),0) AS strong,"
        "ROUND(SUM(COALESCE(n.est_high_usd,0)),1) AS exposure_high "
        "FROM needs n GROUP BY n.product_line,n.label ORDER BY max_strength DESC",
    )
    for p in product_demand:
        order = ["settlement", "fx", "trade_finance", "cash_mgmt", "ma_project", "guarantee"]
        p["order"] = order.index(p["product_line"]) if p["product_line"] in order else 99
    product_demand.sort(key=lambda p: p["order"])

    countries = rows(
        conn,
        "SELECT country,COUNT(*) AS total,SUM(CASE WHEN status_group='active' THEN 1 ELSE 0 END) AS active,"
        "SUM(CASE WHEN status_group='awarded' THEN 1 ELSE 0 END) AS awarded,"
        "SUM(CASE WHEN status_group='closed' THEN 1 ELSE 0 END) AS closed "
        "FROM tenders GROUP BY country ORDER BY active DESC, total DESC",
    )
    categories = rows(
        conn,
        "SELECT category_group,COUNT(*) AS total,SUM(CASE WHEN status_group='active' THEN 1 ELSE 0 END) AS active "
        "FROM tenders GROUP BY category_group ORDER BY active DESC",
    )
    top = rows(conn, "SELECT entity_id FROM entities ORDER BY heat DESC, name LIMIT ?", (top_targets,))
    top_entities = []
    for r in top:
        e = get_entity(conn, r["entity_id"])
        if e:
            top_entities.append(_entity_card(e))
    latest = list_signals(conn, limit=latest_signals)["items"]
    source_stats = rows(conn, "SELECT dataset_id,name,kind,rows,confidence,as_of FROM datasets ORDER BY rows DESC")
    return {
        "kpis": k,
        "stages": [{"stage": code, "count": stages[code]} for code in ("S0", "S1", "S2", "S3", "S4", "S5")],
        "product_demand": product_demand,
        "countries": countries,
        "categories": categories,
        "top_targets": top_entities,
        "latest_signals": latest,
        "source_stats": source_stats,
    }


def _entity_card(e: dict[str, Any]) -> dict[str, Any]:
    e = dict(e)
    e.pop("signals", None)
    e.pop("contacts", None)
    e.pop("a_share", None)
    return e


def search_all(conn: sqlite3.Connection, q: str, limit: int = 6) -> dict[str, Any]:
    like = f"%{q}%"
    return {
        "entities": rows(conn, "SELECT entity_id AS id,name,stage_label,ticker,industry,heat FROM entities "
                         "WHERE name LIKE ? OR ticker LIKE ? OR industry LIKE ? ORDER BY heat DESC LIMIT ?",
                         (like, like, like, limit)),
        "signals": rows(conn, f"SELECT {SIGNAL_FIELDS} FROM signals s WHERE s.title LIKE ? OR s.summary LIKE ? "
                         f"OR s.entity_name LIKE ? ORDER BY s.event_date DESC LIMIT ?", (like, like, like, limit)),
        "tenders": rows(conn, "SELECT tender_id AS id,country,title,owner,status_raw,due_date,importance,"
                         "category_group FROM tenders WHERE title LIKE ? OR owner LIKE ? OR tender_no LIKE ? "
                         "ORDER BY importance DESC LIMIT ?", (like, like, like, limit)),
        "wealth": rows(conn, "SELECT person_id AS id,name_cn,name_en,country,company,wealth_2025_bn "
                         "FROM wealth_people WHERE is_current=1 AND (name_cn LIKE ? OR name_en LIKE ? OR company LIKE ?) "
                         "ORDER BY wealth_2025_bn DESC LIMIT ?", (like, like, like, limit)),
        "contacts": rows(conn, "SELECT code AS id,abbr,email,industry,province FROM a_share_companies "
                         "WHERE abbr LIKE ? OR full_name LIKE ? OR code LIKE ? ORDER BY code LIMIT ?",
                         (like, like, like, limit)),
    }
