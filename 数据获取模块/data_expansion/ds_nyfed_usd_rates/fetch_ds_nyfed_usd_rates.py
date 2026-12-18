# -*- coding: utf-8 -*-
"""
ds_nyfed_usd_rates —— 美元无风险利率（SOFR + EFFR，日频）

来源：Federal Reserve Bank of New York 公开市场操作数据
      https://markets.newyorkfed.org/api/rates/secured/sofr/search.json?startDate=..&endDate=..&type=rate
      https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate=..&endDate=..&type=rate
口径：SOFR=有担保隔夜融资利率（国债抵押），EFFR=联邦基金有效利率；均按日发布，含分位数与成交量。
用途：资金成本节点的外币侧——与人民币 SHIBOR 配对算套保基差/跨境融资成本差。

用法：
  python 数据获取模块/data_expansion/ds_nyfed_usd_rates/fetch_ds_nyfed_usd_rates.py --dry-run --start 2026-12-01
  python 数据获取模块/data_expansion/ds_nyfed_usd_rates/fetch_ds_nyfed_usd_rates.py --start 2019-01-01
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_nyfed_usd_rates"
BASE = "https://markets.newyorkfed.org/api/rates/"
SERIES = {"sofr": ("SOFR", "secured/sofr"), "effr": ("EFFR", "unsecured/effr")}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "compass-data-expansion/1.0", "Accept": "application/json"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(key: str, start: str, end: str, tries: int = 3):
    path = SERIES[key][1]
    url = "%s%s/search.json?%s" % (BASE, path, urllib.parse.urlencode({"startDate": start, "endDate": end, "type": "rate"}))
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return url, r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2.0 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default=datetime.now(CST).strftime("%Y-%m-%d"))
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    records, files = [], []

    for key, (label, _) in SERIES.items():
        url, blob = fetch(key, args.start, args.end)
        name = "%s.json" % key
        if not args.dry_run:
            with open(os.path.join(ORIG_DIR, name), "wb") as fh:
                fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": url})
        d = json.loads(blob)
        rates = d.get("refRates") or []
        print("[%s] %d 天" % (label, len(rates)))
        for r in rates:
            date = r.get("effectiveDate") or ""
            if not date:
                continue
            rid = "USD_" + hashlib.sha256(("|".join([DATASET_ID, label, date])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid, "dataset_id": DATASET_ID, "source_url": url,
                "captured_at": captured, "as_of": date,
                "raw_ref": "originals/%s#refRates[effectiveDate=%s]" % (name, date),
                "raw_sha256": sha(blob),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": "%s %s = %s%%" % (label, date, r.get("percentRate")),
                "fields": {"series": label, "date": date, "rate_pct": r.get("percentRate"),
                           "p1": r.get("percentPercentile1"), "p25": r.get("percentPercentile25"),
                           "p75": r.get("percentPercentile75"), "p99": r.get("percentPercentile99"),
                           "volume_bn_usd": r.get("volumeInBillions"),
                           "target_from": r.get("targetRateFrom"), "target_to": r.get("targetRateTo")},
                "confidence": "高", "is_estimate": False,
                "notes": "NY Fed 官方发布；SOFR 有担保、EFFR 无担保，不可混用",
            })
        time.sleep(0.5)

    if args.dry_run:
        print(records[:2])
        return 0

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted({r["fields"]["date"] for r in records})
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "美元无风险利率（SOFR + EFFR，日频）",
        "publisher": "Federal Reserve Bank of New York",
        "kind": "macro",
        "source_url": "https://markets.newyorkfed.org/api/rates/",
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "美联储公开数据，可自由使用并注明来源",
        "confidence": "高",
        "fields": ["series", "date", "rate_pct", "p1", "p25", "p75", "p99", "volume_bn_usd", "target_from", "target_to"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"date": "与 SHIBOR/中间价按日对齐", "series": "SOFR/EFFR"},
        "known_gaps": ["只有隔夜；3M/6M 期限需接 CME Term SOFR（付费/注册）", "不含商业票据与信用利差"],
        "notes": "期间 %s ~ %s" % (dates[0] if dates else "-", dates[-1] if dates else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 期间=%s~%s dir_sha256=%s" % (len(records), dates[0], dates[-1], dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())