# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

import openpyxl

from 数据分析模块.core.config import SOURCES
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, stable_id, parse_date
from .common import col, register_dataset, sheet_records, source_meta

MASTER_HEADER = 1


def ingest_a_share(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("a_share_contacts")
    path = src["path"]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["全量池"]
    register_dataset(conn, "a_share_contacts", rows=0, sheet="全量池",
                     fields=["证券代码", "证券简称", "公司全称", "行业", "省份", "联系邮箱", "来源"])
    total = with_email = 0
    for row_no, rec, raw in sheet_records(ws, header_row=1):
        code = clean_text(col(rec, "证券代码"))
        abbr = clean_text(col(rec, "证券简称"))
        if not code and not abbr:
            continue
        email = clean_text(col(rec, "联系邮箱"))
        evidence_id = writer.add(
            "a_share_contacts", source_file=path, sheet="全量池", row_no=row_no,
            captured_at=src["captured_at"], reliability="中",
            excerpt=f"{code} {abbr} · {email or '未披露邮箱'}",
            raw=rec,
        )
        insert(conn, "a_share_companies", {
            "code": code or stable_id("code", abbr, 8),
            "abbr": abbr,
            "full_name": clean_text(col(rec, "公司全称")),
            "board": clean_text(col(rec, "板块")),
            "industry": clean_text(col(rec, "东财行业")),
            "csrc_industry": clean_text(col(rec, "证监会行业")),
            "province": clean_text(col(rec, "省份")),
            "secretary": clean_text(col(rec, "董秘")),
            "secretary_rep": clean_text(col(rec, "董秘代表")),
            "email": email,
            "phone": clean_text(col(rec, "公司电话")),
            "website": clean_text(col(rec, "公司网址")),
            "office": clean_text(col(rec, "办公地址")),
            "confidence": "中",
            "source": "东方财富F10·基本资料（年报披露口径，转引）",
            "collected": "2026-12-08",
            "evidence_id": evidence_id,
        })
        total += 1
        if email:
            with_email += 1
    wb.close()
    stats = {
        "rows": total,
        "with_email": with_email,
        "no_email": total - with_email,
        "source_rows": total,
    }
    seal_dataset(conn, writer, "a_share_contacts", stats)
    return stats


def ingest_chambers(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("chamber_ledger")
    path = src["path"]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    register_dataset(conn, "chamber_ledger", rows=0, sheet="国内商会+中东商会",
                     fields=["区域", "商会", "类型", "部门", "邮箱", "来源URL", "置信度"])
    total = pending = 0
    for sheet_name, scope in (("国内商会", "domestic"), ("中东商会", "middle_east")):
        ws = wb[sheet_name]
        for row_no, rec, raw in sheet_records(ws, header_row=1):
            name = clean_text(col(rec, "商会（机构）名称"))
            if not name:
                continue
            email = clean_text(col(rec, "邮箱"))
            evidence_id = writer.add(
                "chamber_ledger", source_file=path, sheet=sheet_name, row_no=row_no,
                captured_at=src["captured_at"], reliability=clean_text(col(rec, "置信度")),
                excerpt=f"{name} · {email or '未披露邮箱'}",
                raw=rec, url=clean_text(col(rec, "来源URL")),
            )
            insert(conn, "chambers", {
                "chamber_id": stable_id("ch", scope, name, email or str(row_no), length=10),
                "region": clean_text(col(rec, "区域")),
                "name": name,
                "chamber_type": clean_text(col(rec, "类型")),
                "dept_function": clean_text(col(rec, "部门/邮箱职能")),
                "email": email,
                "contact_person": clean_text(col(rec, "联系人")),
                "phone": clean_text(col(rec, "电话")),
                "website": clean_text(col(rec, "网址")),
                "source": clean_text(col(rec, "来源")),
                "source_url": clean_text(col(rec, "来源URL")),
                "collected_at": clean_text(col(rec, "采集日期")),
                "confidence": clean_text(col(rec, "置信度")),
                "notes": clean_text(col(rec, "备注")),
                "scope": scope,
                "evidence_id": evidence_id,
            })
            total += 1
    for sheet_name in ("待核清单",):
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        for row_no, rec, raw in sheet_records(ws, header_row=1):
            pending += 1
            insert(conn, "quarantine", {
                "quarantine_id": stable_id("q", "chamber", row_no, length=10),
                "dataset_id": "chamber_ledger", "source_sheet": sheet_name, "source_row": row_no,
                "reason": "待核清单：未获得可验证的公开商务邮箱，未进入主数据",
                "raw_json": json.dumps(rec, ensure_ascii=False, default=str), "created_at": utc_now(),
            })
    wb.close()
    stats = {"rows": total, "pending": pending, "domestic": 36, "middle_east": 21}
    # Recompute scope counts from the DB to avoid relying on constants.
    stats["domestic"] = int(conn.execute("SELECT COUNT(*) FROM chambers WHERE scope='domestic'").fetchone()[0])
    stats["middle_east"] = int(conn.execute("SELECT COUNT(*) FROM chambers WHERE scope='middle_east'").fetchone()[0])
    seal_dataset(conn, writer, "chamber_ledger", stats)
    return stats


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    a = ingest_a_share(conn, writer)
    b = ingest_chambers(conn, writer)
    return {"a_share": a, "chambers": b}
