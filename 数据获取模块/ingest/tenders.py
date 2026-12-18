# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date
from typing import Any

import openpyxl

from 数据分析模块.core.config import AS_OF
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, confidence_score, norm_name, parse_date, stable_id
from .common import col, headers_of, register_dataset, sheet_records, source_meta

META_SHEETS = {
    "国别导航", "说明", "信源门户清单_2026-11-25", "主权基金_采购通道",
    "010000_估算_在招标标的", "010001_估算基准与锚点",
}

CATEGORY_GROUP = [
    ("房建市政", ["房建", "市政", "建筑"]),
    ("水务水利", ["水务", "水利", "水处理"]),
    ("电力能源", ["电力", "能源", "光伏", "储能", "新能源"]),
    ("交通基建", ["道路", "桥梁", "交通", "轨道", "铁路"]),
    ("港口机场", ["港口", "机场", "港航"]),
    ("油气化工", ["油气", "石油", "天然气", "化工", "石化"]),
    ("环保固废", ["固废", "环保", "垃圾"]),
    ("数字/IT", ["IT", "信息", "数字", "通信", "软件"]),
    ("设备物资", ["设备", "物资", "采购", "供货"]),
    ("咨询服务", ["咨询", "服务", "研究", "设计"]),
]

CATEGORY_RELEVANCE = {
    "房建市政": 78, "水务水利": 86, "电力能源": 92, "交通基建": 90,
    "港口机场": 88, "油气化工": 86, "环保固废": 80, "数字/IT": 52,
    "设备物资": 68, "咨询服务": 42, "其他": 35,
}


def category_group(cat: str) -> str:
    s = clean_text(cat)
    for group, keywords in CATEGORY_GROUP:
        if any(k.lower() in s.lower() for k in keywords):
            return group
    return "其他"


def status_group(raw: str) -> str:
    s = clean_text(raw)
    if "全量历史" in s:
        return "history"
    if "已授标" in s or "授标公告" in s or "中标" in s or "已获授" in s:
        return "awarded"
    if "已截标" in s:
        return "closed"
    if "在招" in s or "预告" in s or "管线" in s or "重点" in s:
        return "active"
    return "other"


def _priority(group: str) -> int:
    return {"active": 0, "awarded": 1, "closed": 2, "history": 3, "other": 4}.get(group, 4)


def _importance(group: str, relevance: int, conf: str, due: str | None, is_active: int) -> float:
    if group == "active":
        base = 58
    elif group == "awarded":
        base = 28
    elif group == "closed":
        base = 12
    else:
        base = 4
    score = 0.55 * relevance + 0.20 * base + 0.15 * confidence_score(conf)
    if is_active and due:
        try:
            days = (date.fromisoformat(due) - date.fromisoformat(AS_OF)).days
            if 0 <= days <= 30:
                score += 10
            elif 31 <= days <= 90:
                score += 5
        except ValueError:
            pass
    return round(min(100.0, score), 1)


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("sovereign_tenders")
    path = src["path"]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    register_dataset(
        conn, "sovereign_tenders", rows=0, sheet="26 country sheets",
        fields=["口径", "标的编号", "标题", "业主", "截标日", "类别", "详情链接/门户ID", "通道/平台", "置信度"],
        notes="按 (国别+标的编号+标题) 去重；重复行保留最优状态并计入 duplicate_rows；证据保存归一关键字段，原始整行可按 sheet+row 回查",
    )
    selected: dict[str, dict[str, Any]] = {}
    source_rows = 0
    duplicates = 0
    quarantined = 0
    for ws in wb.worksheets:
        title = ws.title
        if title in META_SHEETS:
            continue
        header = headers_of(ws, 1)
        if not header or header[0] != "口径":
            continue
        for row_no, rec, raw in sheet_records(ws, header_row=1):
            title_text = clean_text(col(rec, "标题"))
            if not title_text:
                quarantined += 1
                insert(conn, "quarantine", {
                    "quarantine_id": stable_id("q", "tender", title, row_no, length=10),
                    "dataset_id": "sovereign_tenders", "source_sheet": title, "source_row": row_no,
                    "reason": "标题为空，无法形成可核标的", "raw_json": json.dumps(rec, ensure_ascii=False, default=str),
                    "created_at": utc_now(),
                })
                continue
            source_rows += 1
            no = clean_text(col(rec, "标的编号"))
            due_raw = clean_text(col(rec, "截标日"))
            due = parse_date(due_raw)
            status_raw = clean_text(col(rec, "口径"))
            group = status_group(status_raw)
            cat = clean_text(col(rec, "类别"))
            cg = category_group(cat + " " + clean_text(col(rec, "类别码/原文")))
            conf = clean_text(col(rec, "置信度"))
            # normalize duplicate key: use number when present, otherwise title+due
            key_core = (clean_text(no) if no and no not in ("—", "—(公告未列)") else norm_name(title_text)[:80])
            key = "%s|%s|%s" % (title, key_core.lower(), norm_name(title_text)[:80])
            if len(key) > 500:
                key = key[:500]
            active = 1 if group == "active" else 0
            if due and group == "active":
                due_state = "expired" if date.fromisoformat(due) < date.fromisoformat(AS_OF) else "open"
            elif due:
                due_state = "closed"
            else:
                due_state = "unknown"
            importance = _importance(group, CATEGORY_RELEVANCE.get(cg, 35), conf, due, active)
            link = clean_text(col(rec, "详情链接/门户ID"))
            source_url = link if link.startswith("http") else ""
            candidate = {
                "country": title,
                "tender_no": no,
                "title": title_text,
                "owner": clean_text(col(rec, "业主")),
                "category": cat,
                "category_group": cg,
                "status_raw": status_raw,
                "status_group": group,
                "due_date": due,
                "publish_date": parse_date(col(rec, "发布日")),
                "bid_bond": clean_text(col(rec, "投标保函")),
                "platform": clean_text(col(rec, "通道/平台")),
                "confidence": conf,
                "source_url": source_url,
                "is_active": active,
                "due_state": due_state,
                "importance": importance,
                "source_sheet": title,
                "source_row": row_no,
                "_raw": rec,
            }
            old = selected.get(key)
            if old is None:
                selected[key] = candidate
            else:
                duplicates += 1
                if _priority(group) < _priority(old["status_group"]):
                    selected[key] = candidate
    wb.close()

    for key, item in selected.items():
        raw = item.pop("_raw")
        tender_id = stable_id("t", item["country"], item["tender_no"], item["title"], length=14)
        evidence_id = writer.add(
            "sovereign_tenders", source_file=path, sheet=item["source_sheet"], row_no=item["source_row"],
            url=item["source_url"], captured_at=src["captured_at"], reliability=item["confidence"],
            excerpt=f"{item['country']} · {item['title'][:80]} · {item['status_raw']} · {item['due_date'] or '无截标日'}",
            raw={
                "status": item["status_raw"], "no": item["tender_no"], "title": item["title"],
                "owner": item["owner"], "due": item["due_date"],
                "category": item["category"], "platform": item["platform"],
                "confidence": item["confidence"],
            },
        )
        item["tender_id"] = tender_id
        item["evidence_id"] = evidence_id
        insert(conn, "tenders", item)

    active = int(conn.execute("SELECT COUNT(*) FROM tenders WHERE status_group='active'").fetchone()[0])
    expired_active = int(conn.execute(
        "SELECT COUNT(*) FROM tenders WHERE status_group='active' AND due_state='expired'").fetchone()[0])
    stats = {
        "rows": len(selected),
        "source_rows": source_rows,
        "duplicate_rows": duplicates,
        "quarantined": quarantined,
        "active": active,
        "awarded": int(conn.execute("SELECT COUNT(*) FROM tenders WHERE status_group='awarded'").fetchone()[0]),
        "closed": int(conn.execute("SELECT COUNT(*) FROM tenders WHERE status_group='closed'").fetchone()[0]),
        "history": int(conn.execute("SELECT COUNT(*) FROM tenders WHERE status_group='history'").fetchone()[0]),
        "other": int(conn.execute("SELECT COUNT(*) FROM tenders WHERE status_group='other'").fetchone()[0]),
        "active_expired_due": expired_active,
        "countries": int(conn.execute("SELECT COUNT(DISTINCT country) FROM tenders").fetchone()[0]),
    }
    seal_dataset(conn, writer, "sovereign_tenders", stats)
    return stats
