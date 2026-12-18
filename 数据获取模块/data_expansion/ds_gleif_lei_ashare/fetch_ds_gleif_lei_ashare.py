# -*- coding: utf-8 -*-
"""
ds_gleif_lei_ashare —— GLEIF 全球法人识别编码（LEI）与 6,193 家 A 股的定向匹配

来源：GLEIF（Global Legal Entity Identifier Foundation）公开 REST API
      https://api.gleif.org/api/v1/lei-records
      Golden Copy 每日发布；本数据集以 master 库 6,193 家的统一社会信用代码为主键逐家反查
      filter[entity.registeredAs]=<统一社会信用代码>（中国 LEI 由 RA000092 发放，registeredAs 即信用代码）

价值：给 A 股主体补「是否有国际法人标识 / LEI 状态 / 登记状态 / 法律形式 / 成立日期 / 英文名」，
      是跨境支付、衍生品交易、国际银团与 KYC 的准入型信号；未命中的公司同样是有意义的负证据。

用法（在仓库根目录执行）：
  python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --limit 20
  python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --workers 8
  python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --no-download   # 只用已有原件重算
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_gleif_lei_ashare"
API = "https://api.gleif.org/api/v1/lei-records"
MASTER_DB = "数据存储模块/database/01_master.sqlite3"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals", "responses")
WORK_DIR = os.path.join(ROOT, "数据获取模块", "data_expansion", DATASET_ID)
STATE = os.path.join(WORK_DIR, "state.json")
UA = {"User-Agent": "compass-data-expansion/1.0 (research; public LEI query)",
      "Accept": "application/vnd.api+json"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def query_url(credit_code: str) -> str:
    return API + "?" + urllib.parse.urlencode({"filter[entity.registeredAs]": credit_code, "page[size]": 5})


def fetch_one(credit_code: str, tries: int = 3) -> tuple[int, bytes]:
    url = query_url(credit_code)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2.0 * (i + 1))
                continue
            return e.code, b""
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("查询失败 %s: %s" % (credit_code, last))


def load_companies(limit: int = 0):
    con = sqlite3.connect(MASTER_DB)
    sql = ("SELECT secucode, name, credit_code, province, industry_l1 FROM company "
           "WHERE credit_code IS NOT NULL AND length(credit_code)=18 ORDER BY secucode")
    rows = list(con.execute(sql))
    con.close()
    return rows[:limit] if limit else rows


def parse_hits(body: bytes) -> list[dict]:
    try:
        d = json.loads(body)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for item in d.get("data") or []:
        a = item.get("attributes") or {}
        ent = a.get("entity") or {}
        reg = a.get("registration") or {}
        addr = ent.get("legalAddress") or {}
        hq = ent.get("headquartersAddress") or {}
        names = ent.get("otherNames") or []
        en = next((n.get("name") for n in names if n.get("language") == "en"), "")
        out.append({
            "lei": a.get("lei") or item.get("id"),
            "legal_name_zh": (ent.get("legalName") or {}).get("name", ""),
            "legal_name_en": en,
            "registered_as": ent.get("registeredAs") or "",
            "jurisdiction": ent.get("jurisdiction") or "",
            "legal_form_id": (ent.get("legalForm") or {}).get("id") or "",
            "entity_category": ent.get("category") or "",
            "entity_status": ent.get("status") or "",
            "entity_created": (ent.get("creationDate") or "")[:10],
            "registration_status": reg.get("status") or "",
            "registration_initial": (reg.get("initialRegistrationDate") or "")[:10],
            "registration_last_update": (reg.get("lastUpdateDate") or "")[:10],
            "legal_city": addr.get("city") or "",
            "legal_region": addr.get("region") or "",
            "legal_country": addr.get("country") or "",
            "hq_city": hq.get("city") or "",
            "hq_country": hq.get("country") or "",
            "managing_lou": reg.get("managingLou") or "",
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--no-download", action="store_true", help="只用 originals 里已落盘响应重建 records")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    os.makedirs(WORK_DIR, exist_ok=True)
    companies = load_companies(args.limit)
    print("[输入] 待查 A 股主体 %d 家（master 库 credit_code 18 位）" % len(companies))

    retrieved_at = now_iso()
    t0 = time.time()

    if args.no_download:
        bodies = {}
        for sec, name, code, prov, ind in companies:
            p = os.path.join(ORIG_DIR, code + ".json")
            if os.path.exists(p):
                bodies[code] = open(p, "rb").read()
    else:
        q: queue.Queue = queue.Queue()
        for row in companies:
            if os.path.exists(os.path.join(ORIG_DIR, row[2] + ".json")):
                continue          # 断点续跑
            q.put(row)
        total = q.qsize()
        done = [0]
        lock = threading.Lock()
        errs: list[str] = []

        def worker():
            while True:
                try:
                    sec, name, code, prov, ind = q.get_nowait()
                except queue.Empty:
                    return
                try:
                    status, body = fetch_one(code)
                except Exception as e:  # noqa: BLE001
                    with lock:
                        errs.append("%s %s" % (code, str(e)[:60]))
                    continue
                with open(os.path.join(ORIG_DIR, code + ".json"), "wb") as fh:
                    fh.write(body)
                with lock:
                    done[0] += 1
                    if done[0] % 200 == 0:
                        el = time.time() - t0
                        print("[进度] %d/%d  %.0fs  预计剩余 %.0fs" % (done[0], total, el, el / done[0] * (total - done[0])))
                time.sleep(0.05)

        ths = [threading.Thread(target=worker, daemon=True) for _ in range(args.workers)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        if errs:
            print("[失败] %d 条：%s" % (len(errs), errs[:5]))
        bodies = {}
        for sec, name, code, prov, ind in companies:
            p = os.path.join(ORIG_DIR, code + ".json")
            if os.path.exists(p):
                bodies[code] = open(p, "rb").read()

    print("[落盘] 已取得响应 %d 份，用时 %.0fs" % (len(bodies), time.time() - t0))

    records, coverage = [], []
    for sec, name, code, prov, ind in companies:
        body = bodies.get(code)
        if body is None:
            coverage.append({"secucode": sec, "credit_code": code, "name": name, "status": "no_response", "hits": 0})
            continue
        # captured_at 取该份响应实际落盘时间（批次跨 40 分钟，不能用批次开始时间糊在一起）
        p = os.path.join(ORIG_DIR, code + ".json")
        ts = datetime.fromtimestamp(os.path.getmtime(p), CST).isoformat(timespec="seconds")
        hits = parse_hits(body)
        coverage.append({"secucode": sec, "credit_code": code, "name": name,
                         "status": "matched" if hits else "no_lei", "hits": len(hits), "captured_at": ts})
        for h in hits:
            rid = "LEI_" + hashlib.sha256(("|".join([DATASET_ID, code, h["lei"]])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid,
                "dataset_id": DATASET_ID,
                "source_url": query_url(code),
                "captured_at": ts,
                "as_of": h["registration_last_update"] or retrieved_at[:10],
                "raw_ref": "originals/responses/%s.json#data[lei=%s]" % (code, h["lei"]),
                "raw_sha256": sha256_bytes(body),
                "company_hint": {"name": name, "secucode": sec, "unified_social_credit_code": code},
                "title": "%s（%s）LEI=%s 状态=%s" % (h["legal_name_zh"], sec, h["lei"], h["entity_status"]),
                "fields": dict(h, province=prov, industry_l1=ind),
                "confidence": "高",
                "is_estimate": False,
                "notes": "GLEIF Golden Copy；中国注册机构 RA000092；registeredAs 即统一社会信用代码",
            })

    matched = sum(1 for c in coverage if c["status"] == "matched")
    print("[匹配] 命中公司 %d/%d = %.1f%%，LEI 记录 %d 条" %
          (matched, len(coverage), 100.0 * matched / max(1, len(coverage)), len(records)))
    if args.limit:
        for r in records[:2]:
            print(json.dumps(r, ensure_ascii=False)[:300])
        return 0

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(RAW_DIR, "coverage.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for c in coverage:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    # 原始响应逐份哈希（6,193 份，按文件名排序）
    files = []
    for fn in sorted(os.listdir(ORIG_DIR)):
        p = os.path.join(ORIG_DIR, fn)
        b = open(p, "rb").read()
        files.append({"path": "originals/responses/" + fn, "bytes": len(b), "sha256": sha256_bytes(b)})
    dir_sha = hashlib.sha256("".join(f["sha256"] for f in files).encode()).hexdigest()

    status_dist: dict[str, int] = {}
    for c in coverage:
        status_dist[c["status"]] = status_dist.get(c["status"], 0) + 1
    lei_status: dict[str, int] = {}
    for r in records:
        k = r["fields"]["entity_status"] + "/" + r["fields"]["registration_status"]
        lei_status[k] = lei_status.get(k, 0) + 1

    manifest = {
        "dataset_id": DATASET_ID,
        "name": "GLEIF 法人识别编码（LEI）· A 股 6,193 家定向匹配",
        "publisher": "GLEIF（Global Legal Entity Identifier Foundation）",
        "kind": "company",
        "source_url": API,
        "urls": [API + "?filter[entity.registeredAs]=<统一社会信用代码>"],
        "retrieved_at": retrieved_at,
        "as_of": retrieved_at[:10],
        "captured_by": "agent:data-expansion",
        "license_or_tos": "GLEIF 数据为 CC0 1.0（公共领域）；API 供公开查询，未限制再利用，须注明来源",
        "confidence": "高（官方登记库一手数据；中国注册机构 RA000092）",
        "fields": ["lei", "legal_name_zh", "legal_name_en", "registered_as", "jurisdiction", "legal_form_id",
                   "entity_status", "entity_created", "registration_status", "registration_last_update",
                   "legal_city", "legal_region", "legal_country"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"company": "unified_social_credit_code（=entity.registeredAs，一一对应）；secucode 随记录给出"},
        "query_coverage": {
            "queried_companies": len(coverage),
            "matched_companies": matched,
            "hit_rate": round(matched / max(1, len(coverage)), 4),
            "status_dist": status_dist,
            "lei_entity_registration_status": lei_status,
        },
        "known_gaps": [
            "只覆盖 master 库 6,193 家 A 股（含少量已退市/无信用代码者已排除）",
            "LEI 是自愿申领，未命中不代表公司无跨境业务，只代表未登记 LEI",
            "未递归抓取 LEI 的直接母公司/最终母公司关系（relationship 接口需逐 LEI 再请求）",
            "GLEIF 只给法律实体，不含财报与业务数据",
        ],
        "notes": "以统一社会信用代码反查；每家一份原始响应原件；coverage.jsonl 记录命中/未命中，未命中为负证据",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"finished_at": retrieved_at, "rows": len(records), "matched": matched,
                   "queried": len(coverage)}, fh, ensure_ascii=False)
    print("[封存] rows=%d dir_sha256=%s" % (len(records), dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())