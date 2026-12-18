# -*- coding: utf-8 -*-
"""采集：东方财富 F10 公司概况（工商级字段）。

覆盖：全部 A 股（代码取自现有库 a_share_companies）。
字段：统一社会信用代码、注册资本、成立日期、法定代表人、注册地址、经营范围、
      曾用名、员工数、行业、董监高、邮箱/电话/网址、上市日期。
口径：聚合平台转引年报，标注为「转引」；核对原始年报前不得写作「披露原文」。

用法：
    python -m 数据获取模块.collect.f10_org [--limit N] [--workers 6]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from 数据获取模块.collect.http import fetch_json, qs, now_iso
from 数据分析模块.core.config import DB_PATH, PLATFORM_DIR
from 数据获取模块.pipeline.parsers import f10_org_record

RAW = PLATFORM_DIR / "raw"
OUT = RAW / "f10_org.jsonl"
BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"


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
            except Exception:  # noqa: BLE001 - 半行写坏时忽略
                continue
    return out


def one(code: str) -> dict:
    # 北交所代码（43xxxx/83xxxx/92xxxx.BJ）不被 SECUCODE 索引，退化为 SECURITY_CODE 过滤
    # 解析统一走 数据获取模块.pipeline.parsers.f10_org_record（采集/解析分离，避免双轨）
    last = None
    for flt in (f'(SECUCODE="{code}")', f'(SECURITY_CODE="{code.split(".")[0]}")'):
        url = BASE + "?" + qs({
            "reportName": "RPT_F10_BASIC_ORGINFO",
            "columns": "ALL",
            "filter": flt,
            "pageNumber": 1,
            "pageSize": 1,
        })
        data, meta = fetch_json(url)
        rec = f10_org_record(code, data, meta)
        if rec:
            return rec
        last = meta
    raise RuntimeError(f"empty result {code}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    codes = load_codes(args.limit or None)
    skip = done()
    todo = [c for c in codes if c not in skip]
    print(f"total={len(codes)} done={len(skip)} todo={len(todo)}", flush=True)

    RAW.mkdir(parents=True, exist_ok=True)
    ok = err = 0
    failures: list[dict] = []
    with OUT.open("a", encoding="utf-8") as f, ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(one, c): c for c in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            c = futs[fut]
            try:
                item = fut.result()
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
                ok += 1
            except Exception as e:  # noqa: BLE001
                err += 1
                failures.append({"code": c, "error": str(e), "at": now_iso()})
            if i % 200 == 0:
                f.flush()
                print(f"{i}/{len(todo)} ok={ok} err={err}", flush=True)
    if failures:
        (RAW / "f10_org_failures.json").write_text(
            json.dumps(failures, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done ok={ok} err={err}")
    return 0 if err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())