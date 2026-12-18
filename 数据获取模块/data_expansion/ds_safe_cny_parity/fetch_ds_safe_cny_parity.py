# -*- coding: utf-8 -*-
"""
ds_safe_cny_parity —— 人民币汇率中间价（国家外汇管理局，日频 × 多币种）

来源：国家外汇管理局「人民币汇率中间价」查询页
      https://www.safe.gov.cn/safe/rmbhlzjj/index.html
      → 数据接口 https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do?startDate=..&endDate=..&currency=USD
口径：SAFE 按「每 100 外币 = ? 人民币」报价（JPY/KRW 等为每 100，USD/EUR 等亦是每 100）；
      本数据集保留原始报价 `quote_per_100`，同时换算 `cny_per_unit = quote/100`，避免下游用错量级。

用途：结算汇率节点——企业结汇/售汇的定价基准，套利与成本模型里的汇率参数来源。

用法：
  python 数据获取模块/data_expansion/ds_safe_cny_parity/fetch_ds_safe_cny_parity.py --dry-run --start 2026-12-01
  python 数据获取模块/data_expansion/ds_safe_cny_parity/fetch_ds_safe_cny_parity.py --start 2019-01-01
"""
from __future__ import annotations

import argparse, hashlib, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_safe_cny_parity"
API = "https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Referer": "https://www.safe.gov.cn/safe/rmbhlzjj/index.html"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(start: str, end: str, tries: int = 3) -> bytes:
    url = API + "?" + urllib.parse.urlencode({"startDate": start, "endDate": end, "currency": "USD"})
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2.0 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def parse(html: str):
    """返回 (currencies, rows)。表头用 <th>，数据行用 <td>；先剥 HTML 注释。"""
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    m = re.search(r'<table[^>]*id="InfoTable".*?</table>', html, re.S | re.I)
    seg = m.group(0) if m else html
    currencies, rows = [], []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", seg, re.S | re.I):
        ths = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).replace("&nbsp;", " ").strip()
               for c in re.findall(r"<th[^>]*>(.*?)</th>", tr, re.S | re.I)]
        tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).replace("&nbsp;", " ").strip()
               for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if ths and not currencies:
            cells = [c for c in ths if c]
            if cells and cells[0] == "日期":
                currencies = cells[1:]
            continue
        if tds and re.match(r"^20\d{2}-\d{2}-\d{2}$", tds[0].replace("/", "-")):
            date = tds[0].replace("/", "-")
            vals = tds[1:]
            if len(vals) >= 2:
                rows.append((date, vals))
    return currencies, rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default=datetime.now(CST).strftime("%Y-%m-%d"))
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    records, files, currencies = [], [], []

    y0, y1 = int(args.start[:4]), int(args.end[:4])
    for y in range(y0, y1 + 1):
        s = max(args.start, "%d-01-01" % y)
        e = min(args.end, "%d-12-31" % y)
        blob = fetch(s, e)
        name = "parity_%d.html" % y
        if not args.dry_run:
            with open(os.path.join(ORIG_DIR, name), "wb") as fh:
                fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob),
                      "url": API + "?" + urllib.parse.urlencode({"startDate": s, "endDate": e, "currency": "USD"})})
        cur, rows = parse(blob.decode("utf-8", "ignore"))
        currencies = currencies or cur
        print("[%d] %d 天, 币种 %d 个" % (y, len(rows), len(cur)))
        for date, vals in rows:
            for i, v in enumerate(vals):
                if i >= len(cur):
                    break
                try:
                    q = float(v)
                except ValueError:
                    continue
                records.append((date, cur[i], q, name))
        time.sleep(0.6)

    print("[解析] 记录 %d 条，币种：%s" % (len(records), currencies[:8]))
    if args.dry_run:
        print(records[:3])
        return 0

    out = []
    seen = set()
    for date, cur, q, name in records:
        if (date, cur) in seen:
            continue
        seen.add((date, cur))
        rid = "FX_" + hashlib.sha256(("|".join([DATASET_ID, cur, date])).encode()).hexdigest()[:20]
        out.append({
            "record_id": rid, "dataset_id": DATASET_ID,
            "source_url": API, "captured_at": captured, "as_of": date,
            "raw_ref": "originals/%s#table[date=%s,currency=%s]" % (name, date, cur),
            "raw_sha256": next((f["sha256"] for f in files if f["path"].endswith(name)), ""),
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s %s 中间价 %s（每100外币）" % (date, cur, q),
            "fields": {"date": date, "year": int(date[:4]), "month": int(date[5:7]),
                       "currency": cur, "quote_per_100": q, "cny_per_unit": round(q / 100.0, 6),
                       "quote_unit": "CNY per 100 foreign currency"},
            "confidence": "高", "is_estimate": False,
            "notes": "国家外汇管理局人民币汇率中间价；9:15 发布，用于定价参考而非成交价",
        })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted({r["fields"]["date"] for r in out})
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "人民币汇率中间价（SAFE，%d 币种 × 日频）" % len({r["fields"]["currency"] for r in out}),
        "publisher": "国家外汇管理局",
        "kind": "macro",
        "source_url": "https://www.safe.gov.cn/safe/rmbhlzjj/index.html",
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "政府公开数据，注明来源可引用",
        "confidence": "高",
        "fields": ["date", "currency", "quote_per_100", "cny_per_unit", "year", "month"],
        "rows": len(out),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"period": "date（与持仓、运费、政策窗口按日对齐）", "currency": "币种名（中英映射需自建）"},
        "known_gaps": ["只有中间价，无成交价与点差", "节假日无数据（非工作日不补值）",
                       "币种名称是中文，跨系统需映射到 ISO 4217"],
        "notes": "期间 %s ~ %s；报价口径为每 100 外币兑人民币" % (dates[0] if dates else "-", dates[-1] if dates else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 期间=%s~%s dir_sha256=%s" % (len(out), dates[0], dates[-1], dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())