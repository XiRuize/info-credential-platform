# -*- coding: utf-8 -*-
"""Multilateral development bank procurement notices (World Bank public API).

The World Bank API has ~430k notices and ignores date-range hints, so instead of
"download everything" this module runs a **watch list**: a matrix of sector terms
and focus countries, sorted by deadline, then keeps only notices whose deadline
falls inside the opening window. Coverage is therefore "定向监控" and the product
labels it that way instead of pretending to have the full universe.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from 数据分析模块.core.config import AS_OF
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.extract import find_countries, sector_of
from 数据分析模块.core.normalize import clean_text, parse_date, stable_id
from 数据分析模块.core.net import Fetcher

API = "https://search.worldbank.org/api/v2/procnotices"
FL = ("id,project_name,project_id,notice_type,country_name,project_ctry_name,"
      "submission_deadline_date,notice_lang_name,procurement_group,procurement_method_name,"
      "contact_organization,notice_status,project_sector,notice_url")

SECTOR_TERMS = [
    "desalination", "wastewater treatment", "water supply", "power transmission",
    "solar power plant", "road rehabilitation", "port", "railway",
]
COUNTRY_TERMS = [
    "Saudi Arabia", "United Arab Emirates", "Qatar", "Oman", "Kuwait", "Bahrain",
    "Egypt", "Morocco", "Tunisia", "Algeria", "Iraq", "Jordan", "Türkiye",
    "Indonesia", "Vietnam", "Thailand", "Malaysia", "Philippines",
    "Pakistan", "Bangladesh", "Uzbekistan", "Kazakhstan",
    "Brazil", "Mexico", "Chile", "Peru", "South Africa", "Nigeria", "Kenya", "Ethiopia",
]

TYPE_MAP = {
    "Invitation for Bids": "招标（IFB）",
    "Request for Bids": "招标（RFB）",
    "Request for Expression of Interest": "意向征集（REoI）",
    "Request for Proposals": "方案征集（RFP）",
    "Contract Award": "已授标",
    "General Procurement Notice": "总采购公告（GPN）",
    "Invitation for Prequalification": "资格预审",
}


def _fetcher() -> Fetcher:
    return Fetcher("worldbank_proc", min_interval=0.5, timeout=45, retries=2)


def crawl(*, pages: int = 3, rows: int = 100, window_days: int = 270, verbose: bool = True) -> list[dict[str, Any]]:
    f = _fetcher()
    today = date.fromisoformat(AS_OF)
    limit = today + timedelta(days=window_days)
    found: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    queries = [("sector", t) for t in SECTOR_TERMS] + [("country", t) for t in COUNTRY_TERMS]

    for kind, term in queries:
        for page in range(pages):
            url = ("%s?format=json&rows=%d&os=%d&fl=%s&qterm=%s"
                   "&srt=submission_deadline_date&order=desc" % (API, rows, page * rows, FL, term.replace(" ", "%20")))
            r = f.get(url, suffix="json")
            if not r.ok:
                errors.append("%s/%s p%s: %s" % (kind, term, page, r.error or r.status))
                break
            try:
                j = r.json()
            except Exception as e:  # noqa: BLE001
                errors.append("%s/%s p%s JSON: %s" % (kind, term, page, e))
                break
            docs = j.get("procnotices") or []
            for d in docs:
                nid = clean_text(d.get("id"))
                if not nid or nid in found:
                    continue
                dl = parse_date(d.get("submission_deadline_date"))
                if dl and not (today.isoformat() <= dl <= limit.isoformat()):
                    continue
                d["_query"] = "%s:%s" % (kind, term)
                found[nid] = d
            if not docs:
                break
        if verbose:
            print("    wb %-9s %-26s total=%d" % (kind, term[:26], len(found)), flush=True)
    return list(found.values())


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter, notices: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if notices is None:
        notices = crawl(verbose=False)
    today = date.fromisoformat(AS_OF)
    open_soon = (today + timedelta(days=90)).isoformat()
    n = 0
    countries: dict[str, int] = {}
    for d in notices:
        nid = clean_text(d.get("id"))
        if not nid:
            continue
        ctry_en = clean_text(d.get("project_ctry_name") or d.get("country_name"))
        cn = find_countries(ctry_en)
        country = cn[0] if cn else ctry_en
        if country:
            countries[country] = countries.get(country, 0) + 1
        proj = clean_text(d.get("project_name"))
        ntype = clean_text(d.get("notice_type"))
        dl = parse_date(d.get("submission_deadline_date"))
        url = clean_text(d.get("notice_url")) or "https://projects.worldbank.org/en/projects-operations/procurement-detail/%s" % nid
        ev = writer.add("worldbank_proc", source_file=url, sheet="procnotices", url=url,
                        captured_at=utc_now(), reliability="L1 世行官方API",
                        excerpt=(proj or nid)[:240],
                        raw={"id": nid, "type": ntype, "deadline": dl, "country": ctry_en, "query": d.get("_query")})
        insert(conn, "mdb_notices", {
            "notice_id": "WB_" + nid.replace("OP", ""),
            "bank": "World Bank",
            "project_name": proj,
            "project_id": clean_text(d.get("project_id")),
            "notice_type": TYPE_MAP.get(ntype, ntype),
            "country": country,
            "sector": sector_of(proj) if sector_of(proj) != "综合" else clean_text(d.get("project_sector")),
            "deadline": dl or "",
            "published_at": "",
            "url": url,
            "amount_text": "",
            "grade": "L1",
            "open_flag": 1 if dl and dl >= AS_OF else 0,
            "due_soon": 1 if dl and AS_OF <= dl <= open_soon else 0,
            "evidence_id": ev,
            "raw_json": str({k: d.get(k) for k in ("procurement_group", "procurement_method_name",
                                                   "contact_organization", "notice_status")})[:800],
        })
        n += 1
    stats = {"rows": n, "countries": len(countries), "by_country": dict(sorted(countries.items(), key=lambda x: -x[1])[:15])}
    insert(conn, "datasets", {
        "dataset_id": "worldbank_proc", "name": "世界银行·采购公告（定向监控）",
        "kind": "mdb", "path": "https://search.worldbank.org/api/v2/procnotices", "sheet": "procnotices",
        "rows": n, "fields_json": str(["notice_id", "project_name", "notice_type", "country", "deadline", "url"]),
        "captured_at": utc_now(), "as_of": AS_OF, "sha256": "",
        "confidence": "高（L1 官方 API）",
        "integration_mode": "live_api",
        "notes": "按 8 个行业词 × 30 个国别词定向检索，仅保留截标日落在未来 270 天内的公告；非全库",
    })
    seal_dataset(conn, writer, "worldbank_proc", stats)
    return stats