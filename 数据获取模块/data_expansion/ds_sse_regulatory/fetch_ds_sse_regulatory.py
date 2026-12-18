# -*- coding: utf-8 -*-
"""ds_sse_regulatory —— 上海证券交易所·监管信息公开（监管措施/纪律处分）

来源：上交所「监管信息公开」 https://www.sse.com.cn/disclosure/credibility/supervision/measures/
接口：GET https://query.sse.com.cn/commonSoaQuery.do
      ?isPagination=true&pageHelp.pageSize=100&pageHelp.pageNo=N&sqlId=BS_KCB_GGLL_NEW&siteId=28
      &channelId=10007,10008,10009,10010&order=createTime|desc,stockcode|asc   （需 Referer: https://www.sse.com.cn/）
口径：逐页原样保存 JSON；记录级按 docId 去重（同一文件可能出现在多个栏目 channelId）。
"""
from __future__ import annotations
import hashlib, json, os, re, sys, time, urllib.request, gzip
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

DATASET_ID = "ds_sse_regulatory"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
API = ("https://query.sse.com.cn/commonSoaQuery.do?jsonCallBack=&isPagination=true&pageHelp.pageSize=100"
       "&pageHelp.pageNo=__PAGE__&pageHelp.beginPage=1&pageHelp.cacheSize=1&pageHelp.endPage=1"
       "&sqlId=BS_KCB_GGLL_NEW&siteId=28&channelId=10007,10008,10009,10010"
       "&order=createTime%7Cdesc,stockcode%7Casc")
CST = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Accept": "application/json, text/javascript, */*; q=0.01", "Accept-Language": "zh-CN,zh;q=0.9",
      "Referer": "https://www.sse.com.cn/", "X-Requested-With": "XMLHttpRequest"}


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    b = gzip.decompress(b)
                return b
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("SSE 请求失败 %s: %s" % (url, last))


def main():
    os.makedirs(ORIG_DIR, exist_ok=True)
    page, total, rows, files, seen = 1, None, [], [], set()
    captured = now_iso()
    while True:
        url = API.replace("__PAGE__", str(page))
        blob = fetch(url)
        data = json.loads(blob.decode("utf-8", "ignore"))
        ph = data.get("pageHelp") or {}
        if total is None:
            total = int(ph.get("total") or 0)
        items = ph.get("data") or []
        rel = "originals/p%03d.json" % page
        with open(os.path.join(RAW_DIR, rel), "wb") as fh:
            fh.write(blob)
        files.append({"path": rel, "bytes": len(blob), "sha256": sha(blob), "url": url})
        for it in items:
            did = str(it.get("docId") or "")
            if not did or did in seen:
                continue
            seen.add(did)
            doc_url = (it.get("docURL") or "").strip()
            if doc_url and not doc_url.startswith("http"):
                doc_url = "https://" + doc_url
            date = (it.get("cmsOpDate") or it.get("createTime") or "")[:10]
            f = {
                "doc_id": did, "title": it.get("docTitle") or "", "stock_code": (it.get("stockcode") or "").strip(),
                "company_short": it.get("extGSJC") or "", "measure_type": (it.get("extWTFL") or "").strip(),
                "subject_type": it.get("extTeacher") or "", "pub_date": date,
                "doc_url": doc_url, "channel_id": it.get("channelId") or "",
                "penalty_org": it.get("extFXJG") or "", "doc_no": it.get("extWENHAO") or "",
                "year_month": it.get("extSSE_YEAR_MONTH_VALUE") or "",
            }
            rec = {
                "record_id": "SSE_" + hashlib.sha256((DATASET_ID + "|" + did).encode()).hexdigest()[:20],
                "dataset_id": DATASET_ID, "source_url": doc_url or "https://www.sse.com.cn/disclosure/credibility/supervision/measures/",
                "captured_at": captured, "as_of": date,
                "raw_ref": rel, "raw_sha256": sha(blob),
                "company_hint": {"name": it.get("extGSJC") or "", "secucode": (it.get("stockcode") or "").strip(),
                                 "unified_social_credit_code": ""},
                "title": f["title"], "fields": f, "confidence": "高", "is_estimate": False,
                "notes": "上交所监管信息公开接口（监管措施/纪律处分）；subject_type 为涉及对象，部分记录主体为中介机构（按客户公司代码归集）",
            }
            rows.append(rec)
        print("[页 %d] total=%d got=%d cum=%d" % (page, total, len(items), len(rows)), flush=True)
        if not items or page * 100 >= total:
            break
        page += 1
        time.sleep(0.2)

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted(r["fields"]["pub_date"] for r in rows if r["fields"]["pub_date"])
    from collections import Counter
    types = Counter(r["fields"]["measure_type"] for r in rows).most_common(12)
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "上海证券交易所·监管信息公开（监管措施/纪律处分，%d 条）" % len(rows),
        "publisher": "上海证券交易所",
        "kind": "registry",
        "source_url": "https://www.sse.com.cn/disclosure/credibility/supervision/measures/",
        "urls": ["https://query.sse.com.cn/commonSoaQuery.do?sqlId=BS_KCB_GGLL_NEW"],
        "retrieved_at": captured, "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "交易所公开信息，仅用于研究",
        "confidence": "高（一手官方）",
        "fields": ["doc_id", "title", "stock_code", "company_short", "measure_type", "subject_type", "pub_date",
                   "doc_url", "channel_id", "penalty_org", "doc_no", "year_month"],
        "rows": len(rows), "files": files, "dir_sha256": dir_sha,
        "measure_type_dist": types,
        "join_keys": {"stock_code": "6 位证券代码（部分为空=非上市公司/中介机构）", "doc_id": "上交所文档 ID"},
        "known_gaps": [
            "仅上交所（SSE）；深交所/北交所监管措施接口未打通（SZSE 页面返回 6 字节、BSE JS 挑战）",
            "部分记录涉及对象为中介机构/董监高，按客户公司 stock_code 归集，解读时需看 subject_type",
            "不含问询函全文（另在监管问询栏目，未抓）",
        ],
        "notes": "官方 JSON 接口逐页留存；监管类型分布见 measure_type_dist；已接入企业出海评分的 ODR 监管维度",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d files=%d dir_sha256=%s dates=%s~%s types=%s" % (len(rows), len(files), dir_sha[:16], dates[0] if dates else "", dates[-1] if dates else "", types[:6]), flush=True)


if __name__ == "__main__":
    main()
