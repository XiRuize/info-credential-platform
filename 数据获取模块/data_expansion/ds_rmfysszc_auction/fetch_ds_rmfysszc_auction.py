# -*- coding: utf-8 -*-
"""ds_rmfysszc_auction —— 人民法院诉讼资产网·A股公司司法拍卖公告检索

来源：人民法院诉讼资产网（最高人民法院） https://www.rmfysszc.gov.cn/
接口：POST https://www1.rmfysszc.gov.cn/News/Handler.aspx
      (search=标题关键词, fid1/fid2/fid3 法院筛选为空, page=1, include=0) → JSON {html, page}
口径：以 A 股 6,193 家公司的**证券简称**为公告名称关键词检索，抓取第 1 页（最多 20 条/公司）。
警示：命中可能是“公司股票/股权被拍卖”，也可能是“公司名下资产/商标/车辆”，甚至只是产品名（如“众泰牌汽车”）；
      记录保留原始标题与发布法院，供下游按关键词（股权/股票/资产/商标/房产/土地）再分类。
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, threading, time, urllib.parse, urllib.request, queue
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_rmfysszc_auction"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
BASE = "https://www1.rmfysszc.gov.cn/News/Handler.aspx"
REF = "https://www1.rmfysszc.gov.cn/News/Pmgg.shtml"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9", "Referer": REF,
      "X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def search(kw: str, page: int = 1, tries: int = 2) -> str:
    d = urllib.parse.urlencode({"search": kw, "fid1": "", "fid2": "", "fid3": "", "page": str(page), "include": "0"}).encode()
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(BASE, headers=UA, data=d)
            with urllib.request.urlopen(req, timeout=12) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    import gzip
                    b = gzip.decompress(b)
                return b.decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("rmfysszc 请求失败 %s: %s" % (kw, last))


ROW_RE = re.compile(r"<tr class='listtr'>.*?</tr>", re.S)


def parse_rows(html: str):
    out = []
    for tr in ROW_RE.findall(html):
        m = re.search(r"<a href='([^']+)'\s+title='([^']+)'", tr)
        if not m:
            continue
        unit = re.search(r"<span class='n_c_l' title='([^']*)'", tr)
        date = re.search(r"<span class='n_c_r'[^>]*>\s*([^<]*?)\s*</span>", tr)
        d = (date.group(1).strip() if date else "").replace(".", "-")
        out.append({"detail_url": m.group(1), "title": re.sub(r"\s+", " ", m.group(2)).strip(),
                    "publish_unit": (unit.group(1).strip() if unit else ""), "publish_date": d})
    return out


def clean_name(n: str) -> str:
    return re.sub(r"\s+", "", n or "")


def run(workers: int, limit: int | None):
    os.makedirs(ORIG_DIR, exist_ok=True)
    org = []
    with open(os.path.join(ROOT, "数据存储模块", "raw", "ds_f10_org", "records.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line); rec = r.get("record") or {}
            sec = (rec.get("SECURITY_CODE") or "").strip()
            if not sec: continue
            org.append({"sec_code": sec, "secucode": rec.get("SECUCODE") or "",
                        "name": rec.get("ORG_NAME") or "", "short": clean_name(rec.get("SECURITY_NAME_ABBR") or "")})
    if limit: org = org[:limit]
    print("[输入] A股主体 %d 家" % len(org), flush=True)

    q: queue.Queue = queue.Queue()
    for o in org: q.put(o)
    lock = threading.Lock()
    cov, recs, files = [], [], {}
    done = [0]; captured = now_iso()

    def worker():
        while True:
            try: o = q.get_nowait()
            except queue.Empty: return
            kw = o["short"] or re.sub(r"(股份有限公司|有限责任公司|有限公司|集团)$", "", o["name"])
            try:
                raw = search(kw, 1)
                try:
                    j = json.loads(raw); html = j.get("html") or ""
                except Exception:  # noqa: BLE001
                    html = raw; j = {}
                rows = parse_rows(html)
                pages_total = 0
                for n in re.findall(r"post\((\d+)\)", str(j.get("page") or "")):
                    pages_total = max(pages_total, int(n))
            except Exception as e:  # noqa: BLE001
                with lock:
                    cov.append({**{k: o[k] for k in ("sec_code", "name", "short")}, "keyword": kw, "status": "error",
                                "error": str(e)[:160], "hits": 0, "captured_at": now_iso()})
                    done[0] += 1
                    if done[0] % 200 == 0: print("[进度] %d/%d" % (done[0], len(org)), flush=True)
                q.task_done(); continue
            with lock:
                if rows:
                    blob = raw.encode("utf-8")
                    rel = "originals/%s_p1.json" % o["sec_code"]
                    with open(os.path.join(RAW_DIR, rel), "wb") as fh: fh.write(blob)
                    files[rel] = {"path": rel, "bytes": len(blob), "sha256": sha(blob),
                                  "url": BASE + "?" + urllib.parse.urlencode({"search": kw, "page": "1", "include": "0"})}
                    for it in rows:
                        recs.append({
                            "record_id": "PM_" + hashlib.sha256(("|".join([DATASET_ID, it["detail_url"], o["sec_code"]])).encode()).hexdigest()[:20],
                            "dataset_id": DATASET_ID, "source_url": it["detail_url"],
                            "captured_at": captured, "as_of": it["publish_date"],
                            "raw_ref": rel, "raw_sha256": files[rel]["sha256"],
                            "company_hint": {"name": o["name"], "secucode": o["secucode"], "unified_social_credit_code": ""},
                            "title": it["title"],
                            "fields": {"sec_code": o["sec_code"], "sec_name": o["short"] or o["name"],
                                       "query_keyword": kw, "auction_title": it["title"],
                                       "publish_unit": it["publish_unit"], "publish_date": it["publish_date"],
                                       "detail_url": it["detail_url"],
                                       "asset_keywords": "|".join([k for k in ("股权", "股票", "资产", "土地", "房产", "商标", "专利", "车辆", "设备", "债权") if k in it["title"]])},
                            "confidence": "中", "is_estimate": False,
                            "notes": "人民法院诉讼资产网 按证券简称标题检索；命中不等于发行主体被强制执行（可能是子公司资产/公司股票/产品名），需读详情核验",
                        })
                cov.append({**{k: o[k] for k in ("sec_code", "name", "short")}, "keyword": kw, "status": "ok",
                            "hits": len(rows), "pages_total": pages_total, "captured_at": now_iso()})
                done[0] += 1
                if done[0] % 200 == 0:
                    print("[进度] %d/%d 命中公司=%d 公告=%d" % (done[0], len(org), sum(1 for c in cov if c.get("hits")), len(recs)), flush=True)
            q.task_done()

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for t in ts: t.start()
    for t in ts: t.join()

    recs.sort(key=lambda r: (r["fields"]["publish_date"] or "", r["fields"]["sec_code"]), reverse=True)
    cov.sort(key=lambda r: r["sec_code"])
    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in recs: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(RAW_DIR, "coverage.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in cov: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    flist = [files[k] for k in sorted(files)]
    dir_sha = hashlib.sha256("".join(f["sha256"] for f in flist).encode()).hexdigest()
    hits_c = sum(1 for c in cov if c.get("hits"))
    print("[完成] 检索 %d 家，命中公司 %d 家，公告 %d 条，原件 %d 个，dir_sha=%s" % (len(cov), hits_c, len(recs), len(flist), dir_sha[:16]), flush=True)
    return {"records": recs, "coverage": cov, "files": flist, "dir_sha256": dir_sha, "captured_at": captured, "hits_companies": hits_c}


def write_manifest(res):
    dates = sorted(r["fields"]["publish_date"] for r in res["records"] if r["fields"]["publish_date"])
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "人民法院诉讼资产网·A股公司司法拍卖公告检索（%d 家命中）" % res["hits_companies"],
        "publisher": "人民法院诉讼资产网（最高人民法院）",
        "kind": "registry",
        "source_url": "https://www.rmfysszc.gov.cn/",
        "urls": ["https://www1.rmfysszc.gov.cn/News/Handler.aspx"],
        "retrieved_at": res["captured_at"], "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "法院公开信息，仅用于研究；公告原文版权归发布法院/拍卖机构所有",
        "confidence": "中（检索口径，需核验归属）",
        "fields": ["sec_code", "sec_name", "query_keyword", "auction_title", "publish_unit", "publish_date",
                   "detail_url", "asset_keywords"],
        "rows": len(res["records"]), "files": res["files"], "dir_sha256": res["dir_sha256"],
        "coverage_rows": len(res["coverage"]), "hit_companies": res["hits_companies"],
        "coverage_definition": "coverage.jsonl：6,193 家 A 股按证券简称逐一检索第 1 页的命中条数与总页数",
        "join_keys": {"sec_code": "6 位证券代码", "detail_url": "公告详情页，可回溯标的与处置法院"},
        "known_gaps": [
            "仅抓第 1 页（≤20 条/公司），公告很多的公司在 coverage.pages_total>1 时被截断",
            "标题检索会把“子公司资产”“公司股票”“同名产品（如众泰牌汽车）”都算进来；asset_keywords 仅为关键词标记，不等于司法认定",
            "未抓详情页正文，标的评估价/起拍价/竞买人需后续补",
        ],
        "notes": "直连官方源；作为 ds_cninfo_legal_risk 中“司法拍卖”公告信号的官方补充；6,193 家全覆盖（含未命中的负证据）",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d files=%d dir_sha256=%s" % (len(res["records"]), len(res["files"]), res["dir_sha256"]), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    r = run(a.workers, a.limit or None)
    if not a.limit:
        write_manifest(r)
