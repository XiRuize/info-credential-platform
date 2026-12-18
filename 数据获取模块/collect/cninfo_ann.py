# -*- coding: utf-8 -*-
"""采集：巨潮资讯（CNINFO）公告全文检索。

用途：全网扫描"出海动作"与"知识产权"公告，解决文档里 G1 缺口（企业侧早期信号）。
口径：标题检索（isfulltext=false），按公告发布时间倒序；每条保留原文 PDF 相对路径。

用法：
    python -m 数据获取模块.collect.cninfo_ann [--since 2026-01-01] [--until 2026-12-15]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from 数据获取模块.collect.http import fetch_json, qs
from 数据分析模块.core.config import PLATFORM_DIR

OUTDIR = PLATFORM_DIR / "raw" / "cninfo"
BASE = "http://www.cninfo.com.cn/new/fulltextSearch/full"

KEYWORDS = [
    "境外投资", "对外投资", "设立子公司", "境外子公司", "境外上市", "境外机构",
    "中标", "重大合同", "出海", "跨境", "保税",
    "发明专利", "专利授权", "知识产权", "美国专利", "欧洲专利", "国际专利", "商标",
]

HEADERS = {
    "Referer": "http://www.cninfo.com.cn/new/fulltextSearch",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}


def crawl(keyword: str, since: str, until: str, max_pages: int = 400) -> tuple[int, int]:
    out = OUTDIR / f"{keyword}.jsonl"
    OUTDIR.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    if out.exists():
        with out.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    seen.add(json.loads(line)["announcement"]["announcementId"])
                except Exception:  # noqa: BLE001
                    continue
    page, written, total_pages = 1, 0, 1
    with out.open("a", encoding="utf-8") as f:
        while page <= min(total_pages, max_pages):
            url = BASE + "?" + qs({
                "searchkey": keyword, "sdate": since, "edate": until,
                "isfulltext": "false", "sortName": "pubdate", "sortType": "desc",
                "pageNum": str(page),
            })
            data, meta = fetch_json(url, headers=HEADERS)
            total_pages = int(data.get("totalpages") or 0)
            for a in (data.get("announcements") or []):
                aid = a.get("announcementId")
                if not aid or aid in seen:
                    continue
                seen.add(aid)
                f.write(json.dumps({"keyword": keyword, "meta": meta,
                                    "announcement": a}, ensure_ascii=False) + "\n")
                written += 1
            if not data.get("announcements") or page >= total_pages:
                break
            page += 1
            time.sleep(0.18)
    return written, total_pages


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-01-01")
    ap.add_argument("--until", default="2026-12-15")
    ap.add_argument("--keywords", default="")
    args = ap.parse_args()
    kws = [k.strip() for k in args.keywords.split(",") if k.strip()] or KEYWORDS

    tot = 0
    for k in kws:
        n, pages = crawl(k, args.since, args.until)
        tot += n
        print(f"{k:8s} pages={pages:4d} new={n}", flush=True)
    print(f"total new={tot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())