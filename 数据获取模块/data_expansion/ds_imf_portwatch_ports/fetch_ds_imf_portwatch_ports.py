# -*- coding: utf-8 -*-
"""
ds_imf_portwatch_ports —— IMF PortWatch 全球港口主数据库

来源：IMF PortWatch（基于 AIS 的全球港口与航线监测）ArcGIS FeatureServer
      https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/PortWatch_ports_database/FeatureServer/0
字段要点：portid / portname / country / ISO3 / lat / lon / LOCODE / 5 类船舶计数 / 前三大货类 / 占本国海运进出口份额
用途：港口节点主数据（键 = portid 或 LOCODE），支撑「运输形态—港口」两节的可计算底座。

用法：
  python research/data_expansion/ds_imf_portwatch_ports/fetch_ds_imf_portwatch_ports.py --dry-run
  python research/data_expansion/ds_imf_portwatch_ports/fetch_ds_imf_portwatch_ports.py
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_imf_portwatch_ports"
SERVICE = ("https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/"
           "PortWatch_ports_database/FeatureServer/0/query")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "compass-data-expansion/1.0", "Accept": "application/json"}
CST = timezone(timedelta(hours=8))
PAGE = 1000


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(offset: int, limit: int = PAGE, tries: int = 3) -> bytes:
    params = {
        "where": "1=1", "outFields": "*", "returnGeometry": "false",
        "orderByFields": "ObjectId", "resultOffset": str(offset),
        "resultRecordCount": str(limit), "f": "json",
    }
    url = SERVICE + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("查询失败 offset=%d: %s" % (offset, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="最多抓多少条（小样验证）")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()

    pages, feats = [], []          # feats: [(page_no, attributes)]
    offset, page_no = 0, 0
    while True:
        blob = fetch(offset)
        page_no += 1
        d = json.loads(blob)
        if "error" in d:
            raise RuntimeError("ArcGIS 报错: %s" % json.dumps(d["error"], ensure_ascii=False)[:200])
        got = d.get("features") or []
        pages.append((page_no, offset, blob))
        feats.extend((page_no, f["attributes"]) for f in got)
        print("[页] #%d offset=%d 取到 %d 条（累计 %d）" % (page_no, offset, len(got), len(feats)))
        if not got or len(got) < PAGE:
            break
        offset += PAGE
        if args.limit and len(feats) >= args.limit:
            feats = feats[: args.limit]
            break
        time.sleep(0.2)

    if args.dry_run:
        print(json.dumps([f[1] for f in feats[:2]], ensure_ascii=False, indent=1)[:1200])
        return 0

    files = []
    for page_no, offset, blob in pages:
        name = "ports_page_%04d.json" % page_no
        with open(os.path.join(ORIG_DIR, name), "wb") as fh:
            fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob)})
    sha_by_page = {p: files[p - 1]["sha256"] for p in range(1, len(files) + 1)}

    records = []
    for page_no, f in feats:
        portid = f.get("portid") or ""
        rid = "PORT_" + hashlib.sha256(("|".join([DATASET_ID, str(portid)])).encode()).hexdigest()[:20]
        records.append({
            "record_id": rid,
            "dataset_id": DATASET_ID,
            "source_url": SERVICE + "?where=1%3D1&outFields=*&f=json",
            "captured_at": captured,
            "as_of": captured[:10],
            "raw_ref": "originals/ports_page_%04d.json#features[portid=%s]" % (page_no, portid),
            "raw_sha256": sha_by_page.get(page_no, ""),
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s (%s) — %s %s" % (f.get("fullname") or f.get("portname"), f.get("LOCODE") or "no-LOCODE",
                                          f.get("ISO3"), f.get("continent")),
            "fields": {
                "portid": portid, "portname": f.get("portname"), "fullname": f.get("fullname"),
                "country": f.get("country"), "iso3": f.get("ISO3"), "continent": f.get("continent"),
                "locode": f.get("LOCODE"), "lat": f.get("lat"), "lon": f.get("lon"),
                "vessel_total": f.get("vessel_count_total"),
                "vessel_container": f.get("vessel_count_container"),
                "vessel_dry_bulk": f.get("vessel_count_dry_bulk"),
                "vessel_general_cargo": f.get("vessel_count_general_cargo"),
                "vessel_roro": f.get("vessel_count_RoRo"),
                "vessel_tanker": f.get("vessel_count_tanker"),
                "industry_top1": f.get("industry_top1"), "industry_top2": f.get("industry_top2"),
                "industry_top3": f.get("industry_top3"),
                "share_country_maritime_import": f.get("share_country_maritime_import"),
                "share_country_maritime_export": f.get("share_country_maritime_export"),
            },
            "confidence": "高",
            "is_estimate": False,
            "notes": "IMF PortWatch ports database；portid 与 LOCODE 为本数据集主键口径",
        })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    with_cn = sum(1 for r in records if r["fields"]["iso3"] == "CHN")
    lo = sum(1 for r in records if r["fields"]["locode"])
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "IMF PortWatch·全球港口主数据库（%d 港）" % len(records),
        "publisher": "IMF PortWatch（国际货币基金组织）",
        "kind": "other",
        "source_url": "https://portwatch.imf.org/datasets/acc668d199d1472abaaf2467133d4ca4_0/about",
        "urls": [SERVICE + "?where=1=1&outFields=*&f=json"],
        "retrieved_at": captured,
        "as_of": captured[:10],
        "captured_by": "agent:data-expansion",
        "license_or_tos": "IMF PortWatch 数据开放使用（CC BY 4.0 口径），需署名 IMF PortWatch",
        "confidence": "高",
        "fields": ["portid", "portname", "fullname", "country", "iso3", "continent", "locode", "lat", "lon",
                   "vessel_total", "vessel_container", "vessel_dry_bulk", "vessel_general_cargo", "vessel_roro",
                   "vessel_tanker", "industry_top1", "industry_top2", "industry_top3",
                   "share_country_maritime_import", "share_country_maritime_export"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"port": "LOCODE 或 portid；country=ISO3"},
        "known_gaps": ["船舶计数是静态快照（非时序）", "无泊位吃水/岸线长度等工程属性",
                       "%d/%d 个港口无 LOCODE（%.0f%%），需与 UN/LOCODE 人工补齐"
                       % (len(records) - lo, len(records), 100.0 * (len(records) - lo) / max(1, len(records)))],
        "notes": "港口主数据；中国港口 %d 个；带 LOCODE 的 %d 个" % (with_cn, lo),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 中国港口=%d 有LOCODE=%d dir_sha256=%s" % (len(records), with_cn, lo, dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())