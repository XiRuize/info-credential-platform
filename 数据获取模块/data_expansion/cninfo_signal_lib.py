# -*- coding: utf-8 -*-
"""巨潮资讯（CNINFO）公告标题检索 —— 三个信号数据集的共享采集库。

设计：
  - 每个 keyword 按日期窗口翻页，原始响应逐页原样落盘到 originals/<slug>/pNNN.json
  - 同一 announcementId 可能命中多个关键词，记录级合并为一个 keyword 列表
  - 所有记录带 raw_ref（对应某页响应文件）与 raw_sha256，可逐条回溯

不依赖任何第三方库。
"""
from __future__ import annotations

import hashlib, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

BASE = "http://www.cninfo.com.cn/new/fulltextSearch/full"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
    "Referer": "http://www.cninfo.com.cn/new/fulltextSearch",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}
CST = timezone(timedelta(hours=8))
UNTIL_DEFAULT = "2026-12-18"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def clean_title(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t or "")).strip()


def slug(kw: str) -> str:
    return "kw_" + hashlib.sha1(kw.encode("utf-8")).hexdigest()[:10]


def fetch_page(keyword: str, since: str, until: str, page: int, tries: int = 4) -> dict:
    q = urllib.parse.urlencode({
        "searchkey": keyword, "sdate": since, "edate": until,
        "isfulltext": "false", "sortName": "pubdate", "sortType": "desc",
        "pageNum": str(page),
    })
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(BASE + "?" + q, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("请求失败 %s p%d: %s" % (keyword, page, last))


def run_dataset(dataset_id: str, keywords: list[tuple[str, str, int]], out_root: str | None = None) -> dict:
    """keywords: [(keyword, since, cap_pages)]；until 统一为 UNTIL_DEFAULT。"""
    raw_dir = os.path.join(out_root or os.path.join(ROOT, "数据存储模块", "raw"), dataset_id)
    orig_dir = os.path.join(raw_dir, "originals")
    os.makedirs(orig_dir, exist_ok=True)
    captured = now_iso()

    files: list[dict] = []
    by_id: dict[str, dict] = {}
    stats = []

    for keyword, since, cap in keywords:
        folder = slug(keyword)
        os.makedirs(os.path.join(orig_dir, folder), exist_ok=True)
        page, total_pages, total_num, got = 1, 1, None, 0
        while page <= total_pages and page <= cap:
            data = fetch_page(keyword, since, UNTIL_DEFAULT, page)
            if page == 1:
                total_pages = int(data.get("totalpages") or 0)
                total_num = data.get("totalRecordNum")
            blob = json.dumps(data, ensure_ascii=False).encode("utf-8")
            rel = "originals/%s/p%03d.json" % (folder, page)
            with open(os.path.join(raw_dir, rel), "wb") as fh:
                fh.write(blob)
            files.append({"path": rel, "bytes": len(blob), "sha256": sha(blob),
                          "url": BASE + "?" + urllib.parse.urlencode({"searchkey": keyword, "sdate": since, "edate": UNTIL_DEFAULT, "pageNum": page, "isfulltext": "false"})})
            for a in (data.get("announcements") or []):
                aid = str(a.get("announcementId") or "")
                if not aid:
                    continue
                got += 1
                if aid in by_id:
                    by_id[aid]["keywords"].add(keyword)
                    continue
                ts = a.get("announcementTime")
                pub = datetime.fromtimestamp(ts / 1000, CST).strftime("%Y-%m-%d") if ts else ""
                by_id[aid] = {
                    "ann_id": aid, "sec_code": a.get("secCode") or "", "sec_name": a.get("secName") or "",
                    "org_id": a.get("orgId") or "", "title": clean_title(a.get("announcementTitle") or ""),
                    "pub_date": pub, "pub_ts": int(ts) if ts else None,
                    "announcement_type": a.get("announcementType") or "",
                    "adjunct_url": ("http://static.cninfo.com.cn/" + (a.get("adjunctUrl") or "")).strip("/"),
                    "keywords": {keyword}, "raw_ref": rel,
                }
            if not data.get("announcements"):
                break
            page += 1
            time.sleep(0.22)
        stats.append({"keyword": keyword, "since": since, "until": UNTIL_DEFAULT,
                      "reported_total": total_num, "reported_pages": total_pages,
                      "pages_fetched": min(page - 1, cap), "rows_seen": got,
                      "truncated": bool(total_pages > cap)})
        print("  %-8s total=%-7s pages=%-5s fetched=%-4s seen=%s%s" %
              (keyword, total_num, total_pages, min(page - 1, cap), got, " [CAPPED]" if total_pages > cap else ""), flush=True)

    # ---- build records ----
    records = []
    for aid, r in by_id.items():
        raw_ref = r.pop("raw_ref")
        fsha = next(f["sha256"] for f in files if f["path"] == raw_ref)
        r["keywords"] = sorted(r["keywords"])
        fields = {
            "ann_id": r["ann_id"], "sec_code": r["sec_code"], "sec_name": r["sec_name"],
            "org_id": r["org_id"], "title": r["title"], "pub_date": r["pub_date"],
            "pub_ts": r["pub_ts"], "keywords": r["keywords"], "keyword_count": len(r["keywords"]),
            "announcement_type": r["announcement_type"], "adjunct_url": r["adjunct_url"],
            "source_pdf_url": ("http://static.cninfo.com.cn/" + (r["adjunct_url"].split("static.cninfo.com.cn/")[-1])) if r["adjunct_url"] else "",
        }
        rid = "CN_" + hashlib.sha256((dataset_id + "|" + aid).encode()).hexdigest()[:20]
        records.append({
            "record_id": rid, "dataset_id": dataset_id,
            "source_url": "http://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=" + urllib.parse.quote(r["keywords"][0]),
            "captured_at": captured, "as_of": r["pub_date"],
            "raw_ref": raw_ref, "raw_sha256": fsha,
            "company_hint": {"name": r["sec_name"], "secucode": r["sec_code"], "unified_social_credit_code": ""},
            "title": r["title"], "fields": fields,
            "confidence": "中", "is_estimate": False,
            "notes": "巨潮资讯公告标题检索命中（isfulltext=false）；信号来自公告标题措辞，非公告正文逐条核对",
        })
    records.sort(key=lambda x: (x["fields"]["pub_date"] or "", x["fields"]["ann_id"]), reverse=True)

    with open(os.path.join(raw_dir, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    dates = sorted(r["fields"]["pub_date"] for r in records if r["fields"]["pub_date"])
    return {"records": records, "files": files, "dir_sha256": dir_sha, "captured_at": captured,
            "stats": stats, "date_min": dates[0] if dates else "", "date_max": dates[-1] if dates else ""}


def write_manifest(dataset_id: str, name: str, publisher: str, source_url: str, res: dict,
                   fields: list[str], join_keys: dict, known_gaps: list[str], notes: str,
                   license_or_tos: str = "巨潮资讯网公开披露信息，仅用于研究；公告原文版权归上市公司/交易所所有") -> None:
    raw_dir = os.path.join(ROOT, "数据存储模块", "raw", dataset_id)
    manifest = {
        "dataset_id": dataset_id, "name": name, "publisher": publisher, "kind": "signal",
        "source_url": source_url,
        "urls": [source_url],
        "retrieved_at": res["captured_at"], "as_of": res["date_max"], "captured_by": "agent:data-expansion",
        "license_or_tos": license_or_tos, "confidence": "中",
        "fields": fields, "rows": len(res["records"]), "files": res["files"],
        "dir_sha256": res["dir_sha256"], "join_keys": join_keys,
        "keyword_stats": res["stats"], "known_gaps": known_gaps, "notes": notes,
    }
    with open(os.path.join(raw_dir, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] %s rows=%d files=%d dir_sha256=%s 日期=%s~%s" %
          (dataset_id, len(res["records"]), len(res["files"]), res["dir_sha256"][:16], res["date_min"], res["date_max"]), flush=True)
