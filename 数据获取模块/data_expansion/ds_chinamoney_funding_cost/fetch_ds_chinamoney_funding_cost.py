# -*- coding: utf-8 -*-
"""
ds_chinamoney_funding_cost —— 人民币资金成本（SHIBOR 8 期限 + LPR 1Y/5Y）

来源：中国外汇交易中心 / 全国银行间同业拆借中心（chinamoney.com.cn）公开 JSON 接口
      SHIBOR: /ags/ms/cm-u-bk-shibor/ShiborHis?lang=CN&startDate=..&endDate=..
      LPR   : /ags/ms/cm-u-bk-currency/LprHis?lang=CN&startDate=..&endDate=..
用途：「汇率与资金成本」节点——算贸易融资/赊销的利息成本与套保基差。

口径提醒：SHIBOR 是报价利率（日频），LPR 是贷款定价基准（每月 20 日前后报价），两者不可混用。

用法：
  python research/data_expansion/ds_chinamoney_funding_cost/fetch_ds_chinamoney_funding_cost.py --dry-run
  python research/data_expansion/ds_chinamoney_funding_cost/fetch_ds_chinamoney_funding_cost.py --start 2022-01-01
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_chinamoney_funding_cost"
BASE = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
      "Accept": "application/json", "Referer": "https://www.chinamoney.com.cn/"}
CST = timezone(timedelta(hours=8))
TENORS = ["ON", "1W", "2W", "1M", "3M", "6M", "9M", "1Y"]


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def get_json(url: str, tries: int = 3) -> tuple[bytes, dict]:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                b = r.read()
            return b, json.loads(b)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("请求失败 %s: %s" % (url, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default=datetime.now(CST).strftime("%Y-%m-%d"))
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    records, files = [], []

    # --- SHIBOR：按年切片，便于断点与原件定位 ---
    y0, y1 = int(args.start[:4]), int(args.end[:4])
    for y in range(y0, y1 + 1):
        s = max(args.start, "%d-01-01" % y)
        e = min(args.end, "%d-12-31" % y)
        url = BASE + "shibor/ShiborHis?" + urllib.parse.urlencode({"lang": "CN", "startDate": s, "endDate": e})
        blob, d = get_json(url)
        name = "shibor_%d.json" % y
        with open(os.path.join(ORIG_DIR, name), "wb") as fh:
            fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": url})
        recs = d.get("records") or []
        for r in recs:
            dt = r.get("showDateCN") or r.get("showDate")
            for t in TENORS:
                v = r.get(t)
                if v in (None, "", "--"):
                    continue
                try:
                    rate = float(v)
                except ValueError:
                    continue
                rid = "FND_" + hashlib.sha256(("|".join([DATASET_ID, "SHIBOR", t, dt])).encode()).hexdigest()[:20]
                records.append({
                    "record_id": rid, "dataset_id": DATASET_ID, "source_url": url,
                    "captured_at": captured, "as_of": dt,
                    "raw_ref": "originals/%s#records[showDateCN=%s]" % (name, dt),
                    "raw_sha256": sha(blob),
                    "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                    "title": "SHIBOR %s %s = %s%%" % (t, dt, rate),
                    "fields": {"series": "SHIBOR", "tenor": t, "date": dt, "rate_pct": rate,
                               "frequency": "daily", "quote_type": "报价利率"},
                    "confidence": "高", "is_estimate": False,
                    "notes": "上海银行间同业拆放利率（报价利率）",
                })
        print("[SHIBOR] %d 年 %d 条日记录（累计 %d 行）" % (y, len(recs), len(records)))
        time.sleep(0.3)

    # --- LPR：一次取全区间 ---
    url = BASE + "currency/LprHis?" + urllib.parse.urlencode({"lang": "CN", "startDate": args.start, "endDate": args.end})
    blob, d = get_json(url)
    with open(os.path.join(ORIG_DIR, "lpr.json"), "wb") as fh:
        fh.write(blob)
    files.append({"path": "originals/lpr.json", "bytes": len(blob), "sha256": sha(blob), "url": url})
    lpr = 0
    for r in d.get("records") or []:
        dt = r.get("showDateCN") or r.get("date")
        for t in ("1Y", "5Y"):
            v = r.get(t)
            if v in (None, ""):
                continue
            try:
                rate = float(v)
            except ValueError:
                continue
            rid = "FND_" + hashlib.sha256(("|".join([DATASET_ID, "LPR", t, dt])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid, "dataset_id": DATASET_ID, "source_url": url,
                "captured_at": captured, "as_of": dt,
                "raw_ref": "originals/lpr.json#records[showDateCN=%s]" % dt,
                "raw_sha256": sha(blob),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": "LPR %s %s = %s%%" % (t, dt, rate),
                "fields": {"series": "LPR", "tenor": t, "date": dt, "rate_pct": rate,
                           "frequency": "monthly", "quote_type": "贷款市场报价利率"},
                "confidence": "高", "is_estimate": False,
                "notes": "贷款市场报价利率（每月 20 日报价；遇节假日顺延）",
            })
            lpr += 1
    print("[LPR] %d 条（累计 %d 行）" % (lpr, len(records)))

    if args.dry_run:
        print(json.dumps(records[:2], ensure_ascii=False, indent=1)[:900])
        return 0

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted({r["fields"]["date"] for r in records})
    by_series = {}
    for r in records:
        by_series[r["fields"]["series"]] = by_series.get(r["fields"]["series"], 0) + 1
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "人民币资金成本·SHIBOR（8 期限）+ LPR（1Y/5Y）",
        "publisher": "中国外汇交易中心 / 全国银行间同业拆借中心",
        "kind": "macro",
        "source_url": "https://www.chinamoney.com.cn/chinese/bkccpr/",
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "公开行情数据，站点允许公开查询；转载注明来源",
        "confidence": "高",
        "fields": ["series", "tenor", "date", "rate_pct", "frequency", "quote_type"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"macro": "date（可与其他日频数据按日对齐）"},
        "known_gaps": ["无美元侧利率（SOFR 需另接 NY Fed API，属批次 2）", "无各银行实际报价点差",
                       "LPR 为月度报价，不能按日插值当成交利率"],
        "notes": "SHIBOR %d 行、LPR %d 行；均为百分数（3.00 = 3.00%%）" % (by_series.get("SHIBOR", 0), by_series.get("LPR", 0)),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 期间=%s~%s dir_sha256=%s" % (len(records), dates[0], dates[-1], dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())