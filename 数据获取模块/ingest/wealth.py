# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any

import openpyxl

from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, norm_name, parse_number, stable_id
from .common import col, register_dataset, sheet_records, source_meta


def _wealth(value: Any) -> float | None:
    n = parse_number(value)
    return n


def _clean_rank(value: Any) -> str:
    s = clean_text(value)
    return "" if s in ("N/A", "n/a", "待补充", "未上榜") else s


def _region(sheet_title: str) -> str:
    return sheet_title.split("(")[0].split("（")[0].strip()


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("wealth_mapping")
    path = src["path"]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    register_dataset(
        conn, "wealth_mapping", rows=0, sheet="18 sheets",
        fields=["姓名中文", "姓名英文", "国家地区", "公司", "主要SOW行业", "财富", "排名", "来源"],
        notes="2016-2025 当前榜 + 2000-2015 历史轨迹；来源为研究整理，原始榜单需二次核验",
    )
    current: dict[str, str] = {}
    keys: Counter[str] = Counter()
    current_count = history_count = 0
    source_hash: dict[str, str] = {}
    evidence_path = path

    for ws in wb.worksheets:
        title = ws.title
        if "(2016-2025)" in title:
            region = _region(title)
            for row_no, rec, raw in sheet_records(ws, header_row=1):
                name_cn = clean_text(col(rec, "姓名中文"))
                name_en = clean_text(col(rec, "姓名英文"))
                key = (norm_name(name_cn) + "|" + norm_name(name_en)).strip("|")
                if not key:
                    continue
                wealth = _wealth(col(rec, "2025财富(十亿美元)"))
                rank = _clean_rank(col(rec, "2025榜单排名"))
                country = clean_text(col(rec, "国家地区"))
                evidence_id = writer.add(
                    "wealth_mapping", source_file=evidence_path, sheet=title, row_no=row_no,
                    captured_at=src["captured_at"], reliability="中",
                    excerpt=f"{name_cn} / {name_en} · {country} · {wealth} 十亿美元 · #{rank}",
                    raw=rec,
                )
                # 16 hex chars: 40-bit IDs collided for two real people in this
                # source (722 rows), so the identity key uses a wider hash.
                person_id = stable_id("wp", region, name_cn, name_en, length=16)
                current.setdefault(key, person_id)
                keys[key] += 1
                insert(conn, "wealth_people", {
                    "person_id": person_id,
                    "name_cn": name_cn,
                    "name_en": name_en,
                    "country": country,
                    "region_group": region,
                    "company": clean_text(col(rec, "公司")),
                    "industry": clean_text(col(rec, "主要SOW行业")),
                    "generation": clean_text(col(rec, "代际")),
                    "wealth_2025_bn": wealth,
                    "rank_2025": rank,
                    "trajectory": clean_text(col(rec, "2016-2025轨迹"))[:2000],
                    "source": clean_text(col(rec, "来源")),
                    "is_china_related": 1 if ("中国" in country or "香港" in country or "中国" in region) else 0,
                    "is_current": 1,
                    "is_legacy_only": 0,
                    "duplicate_name": 0,
                    "evidence_id": evidence_id,
                })
                insert(conn, "wealth_periods", {
                    "person_id": person_id, "period": "2016-2025", "period_role": "current",
                    "wealth_start_bn": None, "rank_start": "",
                    "wealth_end_bn": wealth, "rank_end": rank,
                    "trajectory": clean_text(col(rec, "2016-2025轨迹"))[:2000],
                    "where_next": "", "source": clean_text(col(rec, "来源")), "evidence_id": evidence_id,
                })
                current_count += 1
        elif "(2000-2015)" in title:
            region = _region(title)
            for row_no, rec, raw in sheet_records(ws, header_row=1):
                name_cn = clean_text(col(rec, "姓名中文"))
                name_en = clean_text(col(rec, "姓名英文"))
                key = (norm_name(name_cn) + "|" + norm_name(name_en)).strip("|")
                if not key:
                    continue
                w0 = _wealth(col(rec, "2000财富(十亿美元)"))
                w1 = _wealth(col(rec, "2015财富(十亿美元)"))
                r0 = _clean_rank(col(rec, "2000榜单排名"))
                r1 = _clean_rank(col(rec, "2015榜单排名"))
                evidence_id = writer.add(
                    "wealth_mapping", source_file=evidence_path, sheet=title, row_no=row_no,
                    captured_at=src["captured_at"], reliability="中",
                    excerpt=f"{name_cn} / {name_en} · 2000 {w0} / 2015 {w1} 十亿美元",
                    raw=rec,
                )
                person_id = current.get(key)
                if person_id:
                    conn.execute(
                        """UPDATE wealth_people SET
                           is_legacy_only=0 WHERE person_id=?""",
                        (person_id,),
                    )
                else:
                    person_id = stable_id("wp", "legacy", region, name_cn, name_en, length=16)
                    insert(conn, "wealth_people", {
                        "person_id": person_id,
                        "name_cn": name_cn, "name_en": name_en,
                        "country": clean_text(col(rec, "国家地区")),
                        "region_group": region,
                        "company": clean_text(col(rec, "公司")),
                        "industry": clean_text(col(rec, "主要SOW行业")),
                        "generation": clean_text(col(rec, "代际")),
                        "wealth_2025_bn": None,
                        "rank_2025": "",
                        "trajectory": clean_text(col(rec, "2000-2015轨迹"))[:2000],
                        "source": clean_text(col(rec, "来源")),
                        "is_china_related": 1 if ("中国" in clean_text(col(rec, "国家地区")) or "中国" in region) else 0,
                        "is_current": 0,
                        "is_legacy_only": 1,
                        "duplicate_name": 0,
                        "evidence_id": evidence_id,
                    })
                insert(conn, "wealth_periods", {
                    "person_id": person_id, "period": "2000-2015", "period_role": "history",
                    "wealth_start_bn": w0, "rank_start": r0,
                    "wealth_end_bn": w1, "rank_end": r1,
                    "trajectory": clean_text(col(rec, "2000-2015轨迹"))[:2000],
                    "where_next": clean_text(col(rec, "2016-2025去向"))[:500],
                    "source": clean_text(col(rec, "来源")), "evidence_id": evidence_id,
                })
                history_count += 1
    wb.close()

    # Duplicate names in the current list are flagged, not silently merged.
    for key, count in keys.items():
        if count > 1:
            pass
    duplicates = 0
    cur_rows = conn.execute(
        "SELECT person_id,name_cn,name_en FROM wealth_people WHERE is_current=1"
    ).fetchall()
    by_key: dict[str, list[str]] = {}
    for r in cur_rows:
        k = (norm_name(r["name_cn"]) + "|" + norm_name(r["name_en"])).strip("|")
        by_key.setdefault(k, []).append(r["person_id"])
    for k, ids in by_key.items():
        if len(ids) > 1:
            duplicates += len(ids)
            for pid in ids:
                conn.execute("UPDATE wealth_people SET duplicate_name=1 WHERE person_id=?", (pid,))

    current_unique = len(by_key)
    stats = {
        "rows": current_count + history_count,
        "current_records": current_count,
        "current_unique_names": current_unique,
        "duplicate_current_records": duplicates,
        "history_records": history_count,
        "legacy_people": int(conn.execute("SELECT COUNT(*) FROM wealth_people WHERE is_legacy_only=1").fetchone()[0]),
        "china_related_current": int(conn.execute(
            "SELECT COUNT(*) FROM wealth_people WHERE is_current=1 AND is_china_related=1").fetchone()[0]),
    }
    seal_dataset(conn, writer, "wealth_mapping", stats)
    return stats
