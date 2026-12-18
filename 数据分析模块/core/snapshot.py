# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from . import __version__
from .config import AS_OF, CAPTURE_TIME
from .db import counts
from .evidence import EvidenceWriter
from .query import (
    contacts_payload,
    ecosystem_payload,
    evidence_payload,
    get_entity,
    list_entities,
    list_signals,
    list_tenders,
    list_wealth,
    overview,
    research_payload,
    tender_facets,
    tools_payload,
    wealth_summary,
)
from .query_v3 import (
    crawl_history,
    demand_map,
    jobs_payload,
    lineage_payload,
    list_announcements,
    mdb_payload,
    opportunity_pool,
    overseas_payload,
    patents_payload,
    progress_overview,
    risk_overview,
    source_health,
)


def build_snapshot(conn: sqlite3.Connection, manifest: dict[str, Any]) -> dict[str, Any]:
    ov = overview(conn, top_targets=8, latest_signals=8)
    entities = list_entities(conn, limit=200)["items"]
    signals = list_signals(conn, limit=500)["items"]
    tenders = list_tenders(conn, status="active", limit=1200, sort="importance")
    facets = tender_facets(conn)
    wealth = wealth_summary(conn)
    people = list_wealth(conn, current_only=True, limit=2000)["items"]
    contacts = contacts_payload(conn)
    ecosystem = ecosystem_payload(conn)
    research = research_payload(conn)
    tools = tools_payload(conn)
    evidence = evidence_payload(conn)
    evidence["samples"] = evidence["samples"][:60]
    chain = EvidenceWriter(conn).verify_chain()

    ann = list_announcements(conn, limit=600)
    health = source_health(conn)
    crawls = crawl_history(conn, limit=20)
    progress = progress_overview(conn)
    demand = demand_map(conn)
    risk = risk_overview(conn, limit=120)
    overseas = overseas_payload(conn)
    patents = patents_payload(conn)
    jobs = jobs_payload(conn)
    mdb = mdb_payload(conn, limit=400)
    pool = opportunity_pool(conn, limit=30)
    lineage = lineage_payload(conn)

    return {
        "meta": {
            "name": "出海罗盘 · Global Reach Intelligence",
            "version": __version__,
            "as_of": AS_OF,
            "data_capture_time": CAPTURE_TIME,
            "generated_at": datetime.now().replace(microsecond=0).isoformat(),
            "store": "SQLite（演示）/ PostgreSQL（生产）",
            "db_sha256": manifest.get("db_sha256", ""),
            "counts": counts(conn),
            "chain": chain,
            "boundary": "仅存证与分发；不持资金、不发起支付、不代持账户、不替人判责。",
            "disclaimer": "银行产品线强度为规则映射，敞口金额为区间估算；每条判断均带依据与证据，不构成授信承诺。",
        },
        "overview": ov,
        "entities": entities,
        "signals": signals,
        "tenders": {
            "rows": tenders["items"],
            "total": tenders["total"],
            "shown": len(tenders["items"]),
            "by_country": facets["by_country"],
            "by_category": facets["by_category"],
            "by_status": facets["by_status"],
            "by_due": facets["by_due"],
            "by_country_category": facets["by_country_category"],
            "notice": "静态快照展示前 1,200 条活跃标的；启动 API 后可检索全量。",
        },
        "wealth": {
            **wealth,
            "people": people,
            "notice": "财富数据为研究整理（Forbes/Hurun 等转引），仅用于全球网络联动，不直接等同企业出海需求。",
        },
        "contacts": contacts,
        "ecosystem": ecosystem,
        "research": research,
        "tools": tools,
        "evidence": evidence,
        # --- v3：数据中枢新增的六块事实 ---
        "announcements": {
            "total": ann["total"],
            "items": ann["items"],
            "facets": ann["facets"],
            "notice": "标题级入库；每条保留巨潮详情页与 PDF 链接，可点开原件复核。",
        },
        "registry": health,
        "crawls": {**crawls, "items": crawls["items"][:12]},
        "progress": progress,
        "demand": demand,
        "risk": risk,
        "overseas": overseas,
        "patents": patents,
        "jobs": jobs,
        "mdb": {**mdb, "items": mdb["items"][:300]},
        "opportunities": pool,
        "lineage": lineage,
    }
