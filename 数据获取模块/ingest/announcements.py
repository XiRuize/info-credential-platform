# -*- coding: utf-8 -*-
"""Exchange announcement collector (巨潮资讯 · cninfo).

Two channels, on purpose:

``sweep``    pull every announcement title in a date window, then filter locally.
             Complete but costs one request per 30 titles.
``keywords`` pull a title-keyword matrix over a longer window.
             Cheap and gives history that the sweep window cannot reach.

Titles are stored first (raw cache + evidence), so classification rules can be
improved later and the whole history re-scored offline without re-crawling.
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from 数据分析模块.core.config import ANN_CACHE, ANN_CRAWL_LOG, CACHE_DIR
from 数据分析模块.core.net import Fetcher

API = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
REFERER = "http://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/notice"
PAGE_CAP = 100          # cninfo 深分页在 100 页（3,000 条）后不再返回新数据

COLUMNS = {"szse": "沪深A股", "hke": "港股"}

# 历史通道的关键词矩阵：地域词 + 动作词，按词检索公告标题。
HISTORY_KEYWORDS = [
    "海外", "境外", "境外子公司", "境外投资", "对外投资", "出海",
    "沙特", "阿联酋", "卡塔尔", "阿曼", "科威特", "巴林", "埃及", "摩洛哥",
    "土耳其", "伊拉克", "约旦", "以色列", "突尼斯", "阿尔及利亚", "伊朗",
    "印尼", "越南", "泰国", "马来西亚", "新加坡", "印度", "巴基斯坦",
    "乌兹别克", "哈萨克", "巴西", "墨西哥", "智利", "秘鲁", "匈牙利",
    "波兰", "塞尔维亚", "南非", "尼日利亚", "肯尼亚", "埃塞俄比亚", "吉布提",
]


def _fetcher() -> Fetcher:
    return Fetcher("cninfo_ann", min_interval=0.38, timeout=35, retries=3,
                   headers={"Referer": REFERER, "X-Requested-With": "XMLHttpRequest",
                            "Accept": "application/json, text/javascript, */*; q=0.01"})


def _query(f: Fetcher, *, page: int, column: str, start: str, end: str, key: str = "") -> dict[str, Any]:
    payload = {
        "pageNum": str(page), "pageSize": "30", "column": column, "tabName": "fulltext",
        "searchkey": key, "seDate": "%s~%s" % (start, end), "sortName": "", "sortType": "",
        "isHLtitle": "true",
    }
    r = f.post_form(API, payload, suffix="json")
    if not r.ok:
        return {"_error": r.error or ("HTTP %s" % r.status), "_status": r.status}
    try:
        return r.json()
    except Exception as e:  # noqa: BLE001
        return {"_error": "JSON 解析失败: %s" % e, "_status": r.status}


def _normalize(item: dict[str, Any], column: str) -> dict[str, Any] | None:
    ann_id = str(item.get("announcementId") or "").strip()
    title = (item.get("announcementTitle") or "").replace("<em>", "").replace("</em>", "").strip()
    if not ann_id or not title:
        return None
    ts = item.get("announcementTime")
    published = ""
    if isinstance(ts, (int, float)):
        published = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    adj = item.get("adjunctUrl") or ""
    return {
        "ann_id": ann_id,
        "market": COLUMNS.get(column, column),
        "column": column,
        "sec_code": str(item.get("secCode") or ""),
        "sec_name": (item.get("secName") or item.get("tileSecName") or "").strip(),
        "org_id": str(item.get("orgId") or ""),
        "title": title,
        "published_at": published,
        "pdf_url": ("http://static.cninfo.com.cn/" + adj) if adj else "",
        "announcement_type": item.get("announcementType") or "",
        "page_column": item.get("pageColumn") or "",
    }


def _load_seen() -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    if ANN_CACHE.exists():
        with ANN_CACHE.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("ann_id"):
                    seen[rec["ann_id"]] = rec
    return seen


def _append(records: Iterable[dict[str, Any]]) -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    with ANN_CACHE.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    return n


def _log(entry: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    log = {"runs": []}
    if ANN_CRAWL_LOG.exists():
        try:
            log = json.loads(ANN_CRAWL_LOG.read_text(encoding="utf-8"))
        except Exception:
            log = {"runs": []}
    log["runs"].append(entry)
    log["last"] = entry
    ANN_CRAWL_LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")


def crawl(
    *,
    days: int = 30,
    end: str | None = None,
    columns: tuple[str, ...] = ("szse", "hke"),
    max_pages: int = 0,
    keywords: list[str] | None = None,
    keyword_pages: int = 4,
    slice_days: int = 1,
    workers: int = 2,
    snapshot_pages: int = 1,
    verbose: bool = True,
) -> dict[str, Any]:
    """Pull announcement titles into the local cache. Idempotent by ann_id.

    cninfo 深分页在 3,000 条处截断，因此按 ``slice_days`` 天切片查询，
    每片独立翻页；切片之间用 ``workers`` 个线程并行（每线程仍保持
    min_interval 间隔与串行翻页），既不越限也不丢量。

    ``snapshot_pages``：每个切片只把前 N 页原始响应落盘，其余页仅保留解析后的
    标题行（全部字段都在 announcements.jsonl 里）。半年全量约有 30 万条标题、
    上万次请求，逐页存盘会写掉数 GB，而可复核性由标题行 + sha 摘要已足够。
    """
    end_d = date.fromisoformat(end) if end else date.today()
    start_d = end_d - timedelta(days=max(1, days))
    start, stop = start_d.isoformat(), end_d.isoformat()
    seen = _load_seen()
    fresh: list[dict[str, Any]] = []
    errors: list[str] = []
    pages_done = 0
    per_column: dict[str, int] = {}
    truncated: list[str] = []
    lock = threading.Lock()
    fetchers: list[Fetcher] = []

    def _track(f: Fetcher) -> Fetcher:
        with lock:
            fetchers.append(f)
        return f

    def _absorb(j: dict[str, Any], column: str, tag: str) -> int:
        nonlocal pages_done
        added = 0
        items = j.get("announcements") or []
        for it in items:
            rec = _normalize(it, column)
            if rec is None:
                continue
            with lock:
                if rec["ann_id"] in seen:
                    continue
                rec["via"] = tag
                seen[rec["ann_id"]] = rec
                fresh.append(rec)
                added += 1
        with lock:
            pages_done += 1
        return added

    if keywords:
        def job(key: str) -> None:
            f = _track(_fetcher())
            got = 0
            for page in range(1, keyword_pages + 1):
                j = _query(f, page=page, column="szse", start=start, end=stop, key=key)
                if "_error" in j:
                    with lock:
                        errors.append("%s p%s: %s" % (key, page, j["_error"]))
                    break
                got += _absorb(j, "szse", "keyword:%s" % key)
                if not j.get("hasMore") or not (j.get("announcements") or []):
                    break
            with lock:
                per_column["keyword:" + key] = got
            if verbose:
                print("    keyword %-12s +%-5d" % (key, got), flush=True)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(job, keywords))
    else:
        slices: list[tuple[str, str, str]] = []
        cur = start_d
        step = max(1, slice_days)
        while cur <= end_d:
            nxt = min(end_d, cur + timedelta(days=step - 1))
            for column in columns:
                slices.append((cur.isoformat(), nxt.isoformat(), column))
            cur = nxt + timedelta(days=1)

        def job(sl: tuple[str, str, str]) -> None:
            s, e, column = sl
            f = _track(_fetcher())
            fq = _track(_fetcher())
            fq.save = False
            got = 0
            page = 1
            while True:
                if max_pages and page > max_pages:
                    break
                j = _query(f if page <= snapshot_pages else fq, page=page, column=column, start=s, end=e)
                if "_error" in j:
                    with lock:
                        errors.append("%s %s p%s: %s" % (column, s, page, j["_error"]))
                    break
                got += _absorb(j, column, "sweep")
                items = j.get("announcements") or []
                if not items or not j.get("hasMore"):
                    break
                if page >= PAGE_CAP:
                    with lock:
                        truncated.append("%s %s..%s 在第 %d 页截断（源站深分页上限）" % (column, s, e, page))
                    break
                page += 1
            with lock:
                per_column[column] = per_column.get(column, 0) + got
                if verbose:
                    print("    %-5s %s..%s +%-5d (cache %d)" % (column, s, e, got, len(seen)), flush=True)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(job, slices))

    if fresh:
        _append(fresh)
    merged = {"requests": 0, "bytes": 0, "http_codes": {}}
    for f in fetchers:
        st = f.stats()
        merged["requests"] += st.get("requests", 0)
        merged["bytes"] += st.get("bytes", 0)
        for code, n in (st.get("http_codes") or {}).items():
            merged["http_codes"][code] = merged["http_codes"].get(code, 0) + n
    entry = {
        "run_id": "ann_%s" % datetime.now().strftime("%Y%m%dT%H%M%S"),
        "mode": "keywords" if keywords else "sweep",
        "window": [start, stop],
        "columns": list(columns),
        "pages": pages_done,
        "new_rows": len(fresh),
        "cache_rows": len(seen),
        "per_column": per_column,
        "truncated": truncated[:20],
        "errors": errors[:20],
        "fetcher": merged,
        "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    _log(entry)
    if verbose:
        print("    crawl done: pages=%s new=%s cache=%s errors=%s" % (
            pages_done, len(fresh), len(seen), len(errors)), flush=True)
    return entry


def read_cache() -> list[dict[str, Any]]:
    if not ANN_CACHE.exists():
        return []
    out = []
    with ANN_CACHE.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    return out


def cache_state() -> dict[str, Any]:
    if not ANN_CRAWL_LOG.exists():
        return {"runs": 0, "rows": 0, "window": ["", ""]}
    try:
        log = json.loads(ANN_CRAWL_LOG.read_text(encoding="utf-8"))
    except Exception:
        return {"runs": 0, "rows": 0, "window": ["", ""]}
    runs = log.get("runs") or []
    return {
        "runs": len(runs),
        "rows": runs[-1].get("cache_rows", 0) if runs else 0,
        "window": runs[-1].get("window", ["", ""]) if runs else ["", ""],
        "last": log.get("last", {}),
    }