# -*- coding: utf-8 -*-
"""Talent-demand signals (招聘).

Reality first: every large job board we tested puts a WAF, a captcha or a
browser-fingerprint check in front of search — Zhipin returns ``code=37 您的环境
存在异常``, 51job returns an ``_waf_`` challenge page, LinkedIn returns 451,
Bayt/Indeed return 403. Bypassing those is both a compliance problem and a
maintenance treadmill, so this module does **not** scrape them.

What it does instead:

* records the probed status of each channel in the source registry, so the
  product shows "why there is no job data" instead of hiding the gap;
* exposes a documented drop-in feed for a *licensed* channel (LinkedIn Talent
  Solutions, 猎聘企业版导出, or a bank's own RM input) so the table is real the
  moment a feed exists;
* derives nothing. An empty table is honest; a synthesised posting is not.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from typing import Any

from 数据分析模块.core.db import insert
from 数据分析模块.core.normalize import clean_text, parse_date, stable_id
from 数据分析模块.core.registry import SOURCES

FEED_COLUMNS = ["company", "title", "country", "city", "channel", "posted_at", "url", "seniority"]

CHANNELS = [
    ("job_zhipin", "BOSS直聘", "https://www.zhipin.com/", "风控 code=37，需人工会话"),
    ("job_51job", "前程无忧", "https://we.51job.com/", "阿里云 WAF 挑战页"),
    ("job_liepin", "猎聘", "https://www.liepin.com/", "搜索接口需签名，页面为 SPA"),
    ("job_zhaopin", "智联招聘", "https://sou.zhaopin.com/", "开放接口 405，需企业版授权"),
    ("job_linkedin", "LinkedIn", "https://www.linkedin.com/jobs/", "HTTP 451（区域合规限制）"),
    ("job_bayt", "Bayt.com（中东）", "https://www.bayt.com/", "HTTP 403"),
    ("job_iguopin", "国聘（国资央企）", "https://www.iguopin.com/", "SPA，接口未公开"),
    ("job_bing", "Bing 检索", "https://cn.bing.com/search", "返回与意图无关的通用结果，判定不可用"),
]


def channel_status() -> list[dict[str, Any]]:
    reg = {s.source_id: s for s in SOURCES}
    out = []
    for sid, name, url, why in CHANNELS:
        s = reg.get(sid)
        out.append({
            "source_id": sid, "name": name, "url": url, "reason": why,
            "registry_grade": (s.grade if s else "L4"),
            "registry_status": (s.status if s else "blocked"),
            "detail": (s.status_detail if s else ""),
        })
    return out


def load_feed(conn: sqlite3.Connection, path: str) -> dict[str, Any]:
    """Import a licensed job feed (CSV, UTF-8, header = FEED_COLUMNS)."""
    n = 0
    skipped = 0
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in ("company", "title") if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("招聘 feed 缺少必需列：%s（规范列：%s）" % (missing, FEED_COLUMNS))
        for row in reader:
            company = clean_text(row.get("company"))
            title = clean_text(row.get("title"))
            if not company or not title:
                skipped += 1
                continue
            insert(conn, "job_signals", {
                "job_id": stable_id("job", company, title, row.get("posted_at", ""), length=14),
                "entity_id": "", "entity_name": company, "title": title,
                "country": clean_text(row.get("country")), "city": clean_text(row.get("city")),
                "channel": clean_text(row.get("channel")) or "licensed_feed",
                "posted_at": parse_date(row.get("posted_at")) or "",
                "url": clean_text(row.get("url")),
                "hint": clean_text(row.get("seniority")),
                "grade": "L3", "status": "found", "evidence_id": "",
            })
            n += 1
    return {"rows": n, "skipped": skipped, "path": path}


def coverage() -> dict[str, Any]:
    chans = channel_status()
    blocked = [c for c in chans if c["registry_status"] == "blocked"]
    return {
        "channels": chans,
        "total": len(chans),
        "blocked": len(blocked),
        "usable": len(chans) - len(blocked),
        "note": ("8 条招聘通道实测全部被 WAF/验证码/区域限制拦截，按合规要求不绕过。"
                 "招聘信号改由两条路径补：①上市公司公告中的境外主体设立/投产作为落地深度的代理；"
                 "②采购或企业授权的岗位 feed（LinkedIn Talent Solutions、猎聘企业版）按本模块 schema 落地。"),
        "feed_schema": FEED_COLUMNS,
    }