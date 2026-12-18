# -*- coding: utf-8 -*-
"""
ds_wb_lpi —— 世界银行物流绩效指数（LPI，国别 × 6 个维度）

来源：World Bank Data API（LPI 指标，两年一次发布）
      https://api.worldbank.org/v2/country/all/indicator/<IND>?format=json&per_page=500&date=2022
口径：1–5 分（越高越好）；6 个维度：总体 / 海关 / 基础设施 / 国际货运 / 物流能力 / 追踪 / 时效。
用途：「物流韧性」节点的国别基线——和港口/卡口/运价一起解释某国的通关与物流成本结构。

用法：
  python 数据获取模块/data_expansion/ds_wb_lpi/fetch_ds_wb_lpi.py --dry-run
  python 数据获取模块/data_expansion/ds_wb_lpi/fetch_ds_wb_lpi.py --year 2022
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_wb_lpi"
API = "https://api.worldbank.org/v2/country/all/indicator/%s?format=json&per_page=500&date=%s"
IND = {
    "LP.LPI.OVRL.XQ": "总体 LPI",
    "LP.LPI.CUST.XQ": "海关",
    "LP.LPI.INFR.XQ": "基础设施",
    "LP.LPI.INTL.XQ": "国际货运",
    "LP.LPI.LOGS.XQ": "物流能力",
    "LP.LPI.TRAC.XQ": "追踪",
    "LP.LPI.TIME.XQ": "时效",
}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "compass-data-expansion/1.0", "Accept": "application/json"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(url: str, tries: int = 6) -> bytes:
    """世行限流时会返回 HTML 错误页，必须校验是否 JSON 再判定成功。"""
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                b = r.read()
            head = b.lstrip()[:1]
            if head in (b"[", b"{"):
                return b
            last = "非 JSON 响应（疑似限流）"
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(4.0 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--year", default="2022")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    records, files, ok = [], [], []

    for code, label in IND.items():
        url = API % (code, args.year)
        try:
            blob = fetch(url)
        except Exception as e:  # noqa: BLE001
            print("[跳过] %s %s" % (label, str(e)[:60]))
            continue
        d = json.loads(blob)
        if not isinstance(d, list) or len(d) < 2 or not d[1]:
            print("[空] %s" % label)
            continue
        name = "%s_%s.json" % (code.replace(".", "_"), args.year)
        if not args.dry_run:
            with open(os.path.join(ORIG_DIR, name), "wb") as fh:
                fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": url})
        rows = [x for x in d[1] if x.get("value") is not None]
        print("[%s] %d 国" % (label, len(rows)))
        for r in rows:
            iso3 = (r.get("countryiso3code") or "").upper()
            if not iso3:
                continue
            rid = "LPI_" + hashlib.sha256(("|".join([DATASET_ID, code, iso3, r["date"]])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid, "dataset_id": DATASET_ID, "source_url": url,
                "captured_at": captured, "as_of": r["date"],
                "raw_ref": "originals/%s#data[country=%s,date=%s]" % (name, iso3, r["date"]),
                "raw_sha256": sha(blob),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": "%s %s %s = %.2f" % (r.get("country", {}).get("value", iso3), r["date"], label, r["value"]),
                "fields": {"country_iso3": iso3, "country": r.get("country", {}).get("value", ""),
                           "year": r["date"], "indicator_code": code, "indicator": label,
                           "score": r["value"], "scale": "1-5（越高越好）"},
                "confidence": "高", "is_estimate": False,
                "notes": "World Bank LPI；两年一次发布，2022 为当前最新一期",
            })
        ok.append(label)
        time.sleep(0.5)

    if args.dry_run:
        print(records[:2])
        return 0

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "世界银行物流绩效指数 LPI（%s 年，%d 个维度）" % (args.year, len(ok)),
        "publisher": "World Bank",
        "kind": "macro",
        "source_url": "https://lpi.worldbank.org/",
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": args.year,
        "captured_by": "agent:data-expansion",
        "license_or_tos": "World Bank 公开数据（CC BY 4.0），需署名",
        "confidence": "高",
        "fields": ["country_iso3", "country", "year", "indicator_code", "indicator", "score"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"country": "country_iso3（与港口表 ISO3、Comtrade reporterISO 对齐）"},
        "known_gaps": ["两年一次，2022 为最新，无法做年度趋势", "部分国家缺项（如仅总体分）",
                       "指数是主观问卷+货运代理评估，不是企业级数据"],
        "notes": "维度：%s；分值 1–5" % "、".join(ok),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 维度=%d dir_sha256=%s" % (len(records), len(ok), dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())