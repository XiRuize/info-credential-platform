# -*- coding: utf-8 -*-
"""采集：东方财富 F10 十大股东（含股东代码，可做实体关系边）。

每个主体取最新一期（以返回集第一条的 END_DATE 为准）。

用法：python -m 数据获取模块.collect.f10_holders [--limit N] [--workers 5]
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from 数据获取模块.collect.f10_org import load_codes
from 数据获取模块.collect.http import fetch_json, qs, now_iso
from 数据分析模块.core.config import PLATFORM_DIR
from 数据获取模块.pipeline.parsers import f10_holders_record

RAW = PLATFORM_DIR / "raw"
OUT = RAW / "f10_holders.jsonl"
BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"


def done() -> set[str]:
    if not OUT.exists():
        return set()
    s = set()
    with OUT.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                s.add(json.loads(line)["secucode"])
            except Exception:  # noqa: BLE001
                continue
    return s


def one(code: str) -> dict:
    last = None
    for flt in (f'(SECUCODE="{code}")', f'(SECURITY_CODE="{code.split(".")[0]}")'):
        url = BASE + "?" + qs({
            "reportName": "RPT_F10_EH_HOLDERS", "columns": "ALL",
            "filter": flt,
            "pageNumber": 1, "pageSize": 30,
            "sortColumns": "END_DATE", "sortTypes": "-1",
        })
        data, meta = fetch_json(url)
        rec = f10_holders_record(code, data, meta)
        if rec:
            return rec
        last = meta
    raise RuntimeError(f"empty {code} {last}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()

    codes = load_codes(args.limit or None)
    skip = done()
    todo = [c for c in codes if c not in skip]
    print(f"total={len(codes)} done={len(skip)} todo={len(todo)}", flush=True)

    RAW.mkdir(parents=True, exist_ok=True)
    ok = err = 0
    fails = []
    with OUT.open("a", encoding="utf-8") as f, ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(one, c): c for c in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                f.write(json.dumps(fut.result(), ensure_ascii=False) + "\n")
                ok += 1
            except Exception as e:  # noqa: BLE001
                err += 1
                fails.append({"code": futs[fut], "error": str(e), "at": now_iso()})
            if i % 300 == 0:
                f.flush()
                print(f"{i}/{len(todo)} ok={ok} err={err}", flush=True)
    if fails:
        (RAW / "f10_holders_failures.json").write_text(
            json.dumps(fails, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done ok={ok} err={err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())