# -*- coding: utf-8 -*-
"""
ds_imf_portwatch_chokepoints —— IMF PortWatch 海上卡口日度通行数据

来源：IMF PortWatch ArcGIS FeatureServer / Daily_Chokepoints_Data
      https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0
口径：每个卡口每天一行；n_* 为通行船舶艘次，capacity_* 为载重吨容量
用途：航线节点 + 物流韧性（通行量骤降/绕行信号），与 ds_imf_portwatch_ports 组成「航线—港口」骨架。

用法：
  python research/data_expansion/ds_imf_portwatch_chokepoints/fetch_ds_imf_portwatch_chokepoints.py --dry-run
  python research/data_expansion/ds_imf_portwatch_chokepoints/fetch_ds_imf_portwatch_chokepoints.py
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_imf_portwatch_chokepoints"
SERVICE = ("https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/"
           "Daily_Chokepoints_Data/FeatureServer/0/query")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "compass-data-expansion/1.0", "Accept": "application/json"}
CST = timezone(timedelta(hours=8))
PAGE = 2000

NUM_FIELDS = ["n_container", "n_dry_bulk", "n_general_cargo", "n_roro", "n_tanker", "n_cargo", "n_total",
              "capacity_container", "capacity_dry_bulk", "capacity_general_cargo", "capacity_roro",
              "capacity_tanker", "capacity_cargo", "capacity"]


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(offset: int, tries: int = 3) -> bytes:
    params = {"where": "1=1", "outFields": "*", "returnGeometry": "false",
              "orderByFields": "ObjectId", "resultOffset": str(offset),
              "resultRecordCount": str(PAGE), "f": "json"}
    url = SERVICE + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2.0 * (i + 1))
    raise RuntimeError("查询失败 offset=%d: %s" % (offset, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()

    pages, feats = [], []
    offset, page_no = 0, 0
    while True:
        blob = fetch(offset)
        page_no += 1
        d = json.loads(blob)
        if "error" in d:
            raise RuntimeError("ArcGIS 报错: %s" % json.dumps(d["error"], ensure_ascii=False)[:200])
        got = d.get("features") or []
        pages.append((page_no, blob))
        feats.extend((page_no, f["attributes"]) for f in got)
        if page_no % 5 == 0 or len(got) < PAGE:
            print("[页] #%d offset=%d 累计 %d" % (page_no, offset, len(feats)))
        if not got or len(got) < PAGE:
            break
        offset += PAGE
        if args.limit and len(feats) >= args.limit:
            feats = feats[: args.limit]
            break
        time.sleep(0.15)

    if args.dry_run:
        print(json.dumps([f[1] for f in feats[:2]], ensure_ascii=False, indent=1)[:1200])
        return 0

    files = []
    for page_no, blob in pages:
        name = "chokepoints_page_%04d.json" % page_no
        with open(os.path.join(ORIG_DIR, name), "wb") as fh:
            fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob)})
    sha_by_page = {p: files[p - 1]["sha256"] for p in range(1, len(files) + 1)}

    records = []
    for page_no, f in feats:
        cid, dt = f.get("portid") or "", (f.get("date") or "")[:10]
        rid = "CHK_" + hashlib.sha256(("|".join([DATASET_ID, cid, dt])).encode()).hexdigest()[:20]
        fields = {"chokepoint_id": cid, "chokepoint": f.get("portname"), "date": dt}
        fields.update({k: f.get(k) for k in NUM_FIELDS})
        records.append({
            "record_id": rid,
            "dataset_id": DATASET_ID,
            "source_url": SERVICE + "?where=1=1&outFields=*&f=json",
            "captured_at": captured,
            "as_of": dt,
            "raw_ref": "originals/chokepoints_page_%04d.json#features[portid=%s,date=%s]" % (page_no, cid, dt),
            "raw_sha256": sha_by_page.get(page_no, ""),
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s %s 通行 %s 艘（集装箱 %s）" % (f.get("portname"), dt, f.get("n_total"), f.get("n_container")),
            "fields": fields,
            "confidence": "高",
            "is_estimate": False,
            "notes": "IMF PortWatch 日度卡口数据；n_* 为艘次，capacity_* 为载重吨容量",
        })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    cps = sorted({r["fields"]["chokepoint"] for r in records})
    dates = sorted({r["fields"]["date"] for r in records})
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "IMF PortWatch·海上卡口日度通行（%d 个卡口）" % len(cps),
        "publisher": "IMF PortWatch（国际货币基金组织）",
        "kind": "other",
        "source_url": "https://portwatch.imf.org/",
        "urls": [SERVICE + "?where=1=1&outFields=*&f=json"],
        "retrieved_at": captured,
        "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "IMF PortWatch 数据开放使用（CC BY 4.0 口径），需署名",
        "confidence": "高",
        "fields": ["chokepoint_id", "chokepoint", "date"] + NUM_FIELDS,
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"route": "chokepoint_id / chokepoint", "port": "本表不含 portid，需与 ports 表按航线人工挂接"},
        "known_gaps": ["卡口粒度，不等于港口吞吐", "无等候时间/排队长度（拥堵需另接 AIS 或港口日度数据）",
                       "日期覆盖 %s ~ %s，跨年度比较需注意疫情期与红海绕行造成的结构性断点"
                       % (dates[0] if dates else "-", dates[-1] if dates else "-")],
        "notes": "卡口 %d 个，日期 %s ~ %s" % (len(cps), dates[0] if dates else "-", dates[-1] if dates else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 卡口=%d 期间=%s~%s dir_sha256=%s" %
          (len(records), len(cps), dates[0] if dates else "-", dates[-1] if dates else "-", dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())