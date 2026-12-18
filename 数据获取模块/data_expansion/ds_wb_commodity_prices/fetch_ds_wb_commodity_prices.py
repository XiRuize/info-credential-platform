# -*- coding: utf-8 -*-
"""
ds_wb_commodity_prices —— 世界银行 Pink Sheet 大宗商品月度价格（含等级/品质口径）

来源：World Bank Commodity Markets（Pink Sheet）
      https://www.worldbank.org/en/research/commodity-markets
      → CMO-Historical-Data-Monthly.xlsx（每次从页面动态解析链接，避免硬编码过期文件）
结构：工作表「Monthly Prices」第 5 行=商品（含等级，如 Crude oil, Brent / Coal, Australian），
      第 6 行=计价单位（$/bbl、$/mt、$/kg…），A 列=月份（1960M01 起），单元格=名义美元价。
用途：大宗商品的**统一口径价格基准**；同一商品多等级可比（Brent/Dubai/WTI、Arabica/Robusta、HRW/SRW…），
      品质价差与升贴水可直接由等级价差算出。

用法：
  python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py --dry-run
  python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py --since 2015
"""
from __future__ import annotations

import argparse, hashlib, io, json, os, re, sys, time, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_wb_commodity_prices"
CMO_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36"}
CST = timezone(timedelta(hours=8))
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def get(url: str, tries: int = 3) -> bytes:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2.0 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def discover(page_html: str) -> dict:
    """从 CMO 页面找月度/年度 xlsx 链接（页面每年换 doc id，必须动态取）。"""
    links = sorted(set(re.findall(r"https://thedocs\.worldbank\.org/[^\"'\s>]+\.xlsx", page_html)))
    out = {}
    for l in links:
        if "Monthly" in l:
            out["monthly"] = l
        elif "Annual" in l:
            out["annual"] = l
    return out


def sheet_index(z: zipfile.ZipFile, name: str) -> int:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [s.get("name") for s in wb.iter(NS + "sheet")]
    return names.index(name) + 1


def shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    out = []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    for si in root.iter(NS + "si"):
        out.append("".join(t.text or "" for t in si.iter(NS + "t")))
    return out


def cell_value(c, shared) -> str:
    v = c.find(NS + "v")
    if c.get("t") == "s" and v is not None:
        try:
            return shared[int(v.text)]
        except (ValueError, IndexError):
            return ""
    if c.get("t") == "inlineStr":
        isn = c.find(NS + "is")
        return "".join(t.text or "" for t in isn.iter(NS + "t")) if isn is not None else ""
    return v.text if v is not None else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--since", default="1960", help="只保留 >= 该年份的月份")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()

    page = get(CMO_PAGE).decode("utf-8", "ignore")
    links = discover(page)
    if "monthly" not in links:
        raise RuntimeError("页面未找到 Monthly xlsx 链接")
    print("[发现] %s" % links["monthly"])

    files, blobs = [], {}
    for kind in ("monthly", "annual"):
        if kind not in links:
            continue
        blob = get(links[kind])
        name = "CMO-Historical-Data-%s.xlsx" % kind.capitalize()
        with open(os.path.join(ORIG_DIR, name), "wb") as fh:
            fh.write(blob)
        blobs[kind] = blob
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": links[kind]})

    z = zipfile.ZipFile(io.BytesIO(blobs["monthly"]))
    shared = shared_strings(z)
    idx = sheet_index(z, "Monthly Prices")
    root = ET.fromstring(z.read("xl/worksheets/sheet%d.xml" % idx))

    headers, units = {}, {}
    records = []
    since_year = int(args.since)
    for row in root.iter(NS + "row"):
        rno = int(row.get("r") or 0)
        cells = {re.match(r"[A-Z]+", c.get("r")).group(0): cell_value(c, shared) for c in row.iter(NS + "c")}
        if rno == 5:
            headers = {k: (v or "").strip() for k, v in cells.items() if k != "A" and (v or "").strip()}
            continue
        if rno == 6:
            units = {k: (v or "").strip() for k, v in cells.items() if k != "A"}
            continue
        if rno < 7:
            continue
        period = (cells.get("A") or "").strip()
        m = re.fullmatch(r"(\d{4})M(\d{2})", period)
        if not m or int(m.group(1)) < since_year:
            continue
        for col, commodity in headers.items():
            raw = cells.get(col, "")
            if raw in ("", None, "…", "..."):
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                continue
            records.append((commodity, units.get(col, ""), period, val, "%s%s" % (col, rno)))

    print("[解析] 商品列 %d 个，记录 %d 行" % (len(headers), len(records)))
    if args.dry_run:
        for r in records[:3]:
            print(r)
        return 0

    out = []
    for commodity, unit, period, val, ref in records:
        rid = "CM_" + hashlib.sha256(("|".join([DATASET_ID, commodity, period])).encode()).hexdigest()[:20]
        out.append({
            "record_id": rid, "dataset_id": DATASET_ID,
            "source_url": links["monthly"], "captured_at": captured, "as_of": period[:4],
            "raw_ref": "originals/CMO-Historical-Data-Monthly.xlsx#Monthly Prices!%s" % ref,
            "raw_sha256": files[0]["sha256"],
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s %s = %s %s" % (commodity, period, val, unit),
            "fields": {"commodity": commodity, "unit": unit, "period": period,
                       "year": int(period[:4]), "month": int(period[5:7]), "value": val,
                       "currency": "USD", "price_basis": "nominal"},
            "confidence": "高", "is_estimate": False,
            "notes": "World Bank Pink Sheet 月度名义美元价；同一商品的不同等级为不同 commodity 列，可直接作价差",
        })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    periods = sorted({r["fields"]["period"] for r in out})
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "世界银行 Pink Sheet·大宗商品月度价格（%d 个商品/等级）" % len(headers),
        "publisher": "World Bank Commodity Markets（Pink Sheet）",
        "kind": "macro",
        "source_url": CMO_PAGE,
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": periods[-1] if periods else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "World Bank 公开数据，CC BY 4.0；商用需署名 World Bank",
        "confidence": "高",
        "fields": ["commodity", "unit", "period", "year", "month", "value", "currency", "price_basis"],
        "rows": len(out),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"commodity": "commodity 英文名（与自建 commodity→HS6 映射表按关键词匹配）", "period": "YYYY-MM"},
        "known_gaps": [
            "只有名义美元价（Monthly Prices 表），实际价/不变价在另一张表，未并入",
            "价格是基准等级报价，不含运费与地区升贴水（产地/交割地价差需付费源如 Platts/Argus）",
            "月频，无法做日内或周内波动分析",
        ],
        "notes": "月份从 %s 到 %s；单位随商品不同（$/bbl、$/mt、$/kg、$/mmbtu、cents/lb 等），跨商品不可直接比大小" %
                 (periods[0] if periods else "-", periods[-1] if periods else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 商品=%d 期间=%s~%s dir_sha256=%s" %
          (len(out), len(headers), periods[0], periods[-1], dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())