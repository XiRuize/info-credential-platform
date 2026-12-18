# -*- coding: utf-8 -*-
"""ds_csrc_penalties —— 中国证监会·行政处罚决定书（官方 JSON 列表接口）

来源：中国证监会官网「政务信息 > 行政执法 > 行政处罚」
列表页：http://www.csrc.gov.cn/csrc/c101928/common_list.shtml
接口：  GET http://www.csrc.gov.cn/searchList/<channelid>?_isAgg=true&_isJson=true&_pageSize=20&_template=index&page=N
口径：channelid=28de6b87eda140cb93de4dd10d11867d（行政处罚栏目），逐页原样保存 JSON，记录级按 manuscriptId/url 去重。
"""
from __future__ import annotations
import hashlib, json, os, re, sys, time, urllib.request, gzip
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_csrc_penalties"
CHANNEL = "28de6b87eda140cb93de4dd10d11867d"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
API = "http://www.csrc.gov.cn/searchList/%s?_isAgg=true&_isJson=true&_pageSize=20&_template=index&_rangeTimeGte=&_channelName=&page=%d" % (CHANNEL, 1)
CST = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Accept": "application/json, text/javascript, */*; q=0.01", "Accept-Language": "zh-CN,zh;q=0.9",
      "Referer": "http://www.csrc.gov.cn/csrc/c101928/common_list.shtml", "X-Requested-With": "XMLHttpRequest"}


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
    raise RuntimeError("CSRC 请求失败 %s: %s" % (url, last))


def flatten_meta(it):
    out = {}
    for dm in it.get("domainMetaList") or []:
        for x in dm.get("resultList") or []:
            k = x.get("name") or ""
            if k and x.get("value") not in (None, "", "null"):
                out[k] = x.get("value")
    return out


def main():
    os.makedirs(ORIG_DIR, exist_ok=True)
    page, total, rows, files, seen = 1, None, [], [], set()
    captured = now_iso()
    while True:
        url = API.replace("page=1", "page=%d" % page)
        blob = fetch(url)
        data = json.loads(blob.decode("utf-8", "ignore"))
        d = data.get("data") or {}
        if total is None:
            total = int(d.get("total") or 0)
        results = d.get("results") or []
        rel = "originals/p%03d.json" % page
        with open(os.path.join(RAW_DIR, rel), "wb") as fh:
            fh.write(blob)
        files.append({"path": rel, "bytes": len(blob), "sha256": sha(blob), "url": url})
        for it in results:
            key = it.get("manuscriptId") or it.get("url") or ""
            if not key or key in seen:
                continue
            seen.add(key)
            meta = flatten_meta(it)
            memo = (it.get("memo") or "").strip()
            doc_no = ""
            m = re.match(r"^\s*(〔\d{4}〕\s*\d+\s*号|\[\d{4}\]\s*\d+\s*号)", memo)
            if m:
                doc_no = m.group(1)
            pub = (it.get("publishedTimeStr") or meta.get("发文日期") or "")[:10]
            rec = {
                "record_id": "CSRC_" + hashlib.sha256((DATASET_ID + "|" + str(key)).encode()).hexdigest()[:20],
                "dataset_id": DATASET_ID,
                "source_url": it.get("url") or "",
                "captured_at": captured, "as_of": pub,
                "raw_ref": rel, "raw_sha256": sha(blob),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": it.get("title") or "",
                "fields": {"csrc_id": str(key), "title": it.get("title") or "", "url": it.get("url") or "",
                           "pub_date": pub, "doc_no": doc_no, "memo_head": memo[:1500],
                           "channel_name": it.get("channelName") or "", "department": meta.get("部门") or "",
                           "source": meta.get("来源") or "", "index_no": meta.get("索引号") or ""},
                "confidence": "高", "is_estimate": False,
                "notes": "中国证监会官网行政处罚栏目官方 JSON 列表；memo_head 为决定书摘要开头（含文号与当事人）",
            }
            rows.append(rec)
        print("[页 %d] total=%d got=%d cum=%d" % (page, total, len(results), len(rows)), flush=True)
        if not results or page * 20 >= total:
            break
        page += 1
        time.sleep(0.2)

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted(r["fields"]["pub_date"] for r in rows if r["fields"]["pub_date"])
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "中国证监会·行政处罚决定书（官方列表 %d 条）" % len(rows),
        "publisher": "中国证券监督管理委员会",
        "kind": "registry",
        "source_url": "http://www.csrc.gov.cn/csrc/c101928/common_list.shtml",
        "urls": ["http://www.csrc.gov.cn/searchList/%s" % CHANNEL],
        "retrieved_at": captured, "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "政府公开信息，仅用于研究",
        "confidence": "高（一手官方）",
        "fields": ["csrc_id", "title", "url", "pub_date", "doc_no", "memo_head", "channel_name", "department", "source", "index_no"],
        "rows": len(rows), "files": files, "dir_sha256": dir_sha,
        "join_keys": {"csrc_id": "证监会稿件 ID", "doc_no": "决定书文号（〔年份〕号）", "全称匹配": "标题/摘要含 A 股公司全称时由分析层按全称归属"},
        "known_gaps": [
            "列表只含“行政处罚”栏目（channelid=28de6b87...），不含市场禁入（c101927）与行政复议（c101929）",
            "未抓正文 HTML 全文，只存摘要 memo_head（前 400 字）；罚款金额需解析正文",
            "更早年份的处罚决定可能不在该栏目或分页不完整",
        ],
        "notes": "官方 JSON 接口逐页留存；与巨潮公告的“行政处罚”信号互为补充：本数据集是监管机构原始决定书清单",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d files=%d dir_sha256=%s dates=%s~%s" % (len(rows), len(files), dir_sha[:16], dates[0] if dates else "", dates[-1] if dates else ""), flush=True)


if __name__ == "__main__":
    main()
