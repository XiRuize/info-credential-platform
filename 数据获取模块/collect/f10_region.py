# -*- coding: utf-8 -*-
"""采集：东方财富 F10 主营构成（按地区 MAINOP_TYPE=3）。

为什么采这个：
    公告只说明"做了动作"，地区收入说明"真的收到钱了"。
    境外收入占比 >=5% 才具备跨境结算/外汇避险的常态化需求，
    >=20% 才会进入现金管理（多币种归集）与贸易融资的结构性需求。
    这是把「出海进度」从叙事变成可量化刻度的锚点。

口径：
    东财转引上市公司定期报告「主营业务分地区情况」，最近 3 个报告期；
    收入单位元，比率 0-1；地区名保留原文，另给 canonical 与是否境外标记。

用法：
    python -m 数据获取模块.collect.f10_region [--limit N] [--workers 6] [--periods 3]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from 数据获取模块.collect.http import fetch_json, qs, now_iso
from 数据分析模块.core.config import DB_PATH, PLATFORM_DIR
from 数据获取模块.pipeline.parsers import canon_region, f10_region_record

RAW = PLATFORM_DIR / "raw"
OUT = RAW / "f10_region.jsonl"
BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"

# 地区归一与解析逻辑已上移到 数据获取模块.pipeline.parsers（纯函数、可离线单测）；
# 此处保留 canon 别名，避免历史脚本 import 失效。
REGION_MAP = None  # 兼容占位：真实映射见 数据获取模块.pipeline.parsers.REGION_MAP


def load_codes(limit: int | None = None) -> list[str]:
    con = sqlite3.connect(DB_PATH)
    codes = [r[0] for r in con.execute(
        "SELECT code FROM a_share_companies WHERE code GLOB '[0-9][0-9][0-9][0-9][0-9][0-9].*' ORDER BY code")]
    con.close()
    return codes[:limit] if limit else codes


def done() -> set[str]:
    if not OUT.exists():
        return set()
    out = set()
    with OUT.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                out.add(json.loads(line)["secucode"])
            except Exception:  # noqa: BLE001
                continue
    return out


canon = canon_region


def one(code: str, periods: int) -> dict:
    last = None
    for flt in (f'(SECUCODE="{code}")', f'(SECURITY_CODE="{code.split(".")[0]}")'):
        url = BASE + "?" + qs({
            "reportName": "RPT_F10_FN_MAINOP",
            "columns": "ALL",
            "filter": flt,
            "pageNumber": 1,
            "pageSize": 200,
            "sortColumns": "REPORT_DATE",
            "sortTypes": "-1",
        })
        data, meta = fetch_json(url)
        rec = f10_region_record(code, data, meta, periods=periods)
        if rec:
            return rec
        last = meta
    raise RuntimeError(f"empty result {code}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--periods", type=int, default=3)
    args = ap.parse_args()

    codes = load_codes(args.limit or None)
    skip = done()
    todo = [c for c in codes if c not in skip]
    print(f"total={len(codes)} done={len(skip)} todo={len(todo)}", flush=True)

    RAW.mkdir(parents=True, exist_ok=True)
    ok = err = 0
    failures: list[dict] = []
    with OUT.open("a", encoding="utf-8") as f, ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(one, c, args.periods): c for c in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            c = futs[fut]
            try:
                f.write(json.dumps(fut.result(), ensure_ascii=False) + "\n")
                ok += 1
            except Exception as e:  # noqa: BLE001
                err += 1
                failures.append({"code": c, "error": str(e), "at": now_iso()})
            if i % 200 == 0:
                f.flush()
                print(f"{i}/{len(todo)} ok={ok} err={err}", flush=True)
    if failures:
        (RAW / "f10_region_failures.json").write_text(
            json.dumps(failures, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done ok={ok} err={err}")
    return 0 if err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())