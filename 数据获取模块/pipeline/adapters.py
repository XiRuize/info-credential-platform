# -*- coding: utf-8 -*-
"""各源适配器：把「源配置」翻译成「抓什么、怎么解析、落到哪」。

新增一个源只需要三步：
1. ``spec.SOURCES`` 登记（dataset_id / 增量键 / parser / 频率）；
2. 本文件写一个 ``fetch_<parser>()`` 适配器（绝大多数只是换个 reportName）；
3. ``FETCHERS`` 注册，跑一次 ``python -m 数据获取模块.pipeline fetch --source <id> --dry-run`` 验证。
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable

from 数据分析模块.core.config import DB_DIR, LEGACY_DB, PLATFORM_DIR

from .httpc import FetchError, HttpClient, now_iso, qs
from .parsers import (classify_title, cninfo_records, f10_holders_record, f10_org_record,
                      f10_region_record, merge_cninfo, strip_em)
from .spec import SourceSpec
from . import docparse, pdftext
from .state import log
from .store import AppendResult, DatasetStore, iter_records

MASTER_DB = DB_DIR / "01_master.sqlite3"
EMPTY_SKIP_DAYS = 30   # 源头明确「无数据」的代码，30 天内不再重复撞（到期自动重试）

CNINFO_HEADERS = {
    "Referer": "http://www.cninfo.com.cn/new/fulltextSearch",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}
F10_BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"


@dataclass
class Ctx:
    client: HttpClient
    since: str | None = None
    until: str | None = None
    limit: int | None = None
    dry_run: bool = False
    refresh: bool = False      # True = 忽略「已抓」集合，按 --limit 重抓（用于周期性刷新）
    timeout_s: int | None = None
    started: float = field(default_factory=time.time)
    raw_root: Any = None       # 测试用：把落盘根目录指到临时目录，默认 数据存储模块/raw
    state: dict = field(default_factory=dict)   # 源状态（只在 adapters 内读写 empty_ids）

    def store(self, spec: SourceSpec) -> DatasetStore:
        return DatasetStore(spec.dataset_id, root=self.raw_root)

    def window(self) -> tuple[str, str]:
        until = self.until or date.today().isoformat()
        since = self.since or (date.fromisoformat(until) - timedelta(days=7)).isoformat()
        return since, until

    def expired(self) -> bool:
        """软超时：只在请求之间检查，避免硬杀线程导致半写。"""
        return bool(self.timeout_s) and (time.time() - self.started) > float(self.timeout_s)


def _result(spec: SourceSpec, *, status: str, **kw: Any) -> dict[str, Any]:
    base = {"source_id": spec.source_id, "dataset_id": spec.dataset_id, "status": status,
            "rows_new": 0, "rows_total": 0, "dup": 0, "failed": 0, "originals": 0,
            "duration_s": 0.0, "at": now_iso()}
    base.update(kw)
    return base


def _recent_empty(empty_map: dict[str, str], days: int = EMPTY_SKIP_DAYS) -> set[str]:
    """近 N 天内被判定「源头无数据」的代码：默认不再重复请求。"""
    cutoff = date.today() - timedelta(days=days)
    out: set[str] = set()
    for code, at in (empty_map or {}).items():
        try:
            if date.fromisoformat(str(at)[:10]) >= cutoff:
                out.add(code)
        except ValueError:
            out.add(code)
    return out


def _legacy_empty(spec: SourceSpec) -> dict[str, str]:
    """历史失败清单里的 ``empty`` 认定为「源头无数据」，接管时并入 state，避免首跑重撞。"""
    if not spec.legacy:
        return {}
    path = PLATFORM_DIR / spec.legacy
    if not path.is_file():
        return {}
    fp = path.with_name(path.stem + "_failures.json")
    if not fp.exists():
        return {}
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, str] = {}
    for item in data if isinstance(data, list) else []:
        code = item.get("code") or item.get("secucode")
        err = str(item.get("error") or "")
        if code and "empty" in err:
            out[code] = str(item.get("at") or "")[:10] or date.today().isoformat()
    return out


# ---------------------------------------------------------------- 巨潮公告
def _append_cninfo(store: DatasetStore, merged: list[dict]) -> Any:
    """按 announcementId 去重的追加写。

    为什么不用内容哈希：同一条公告会被多个关键词命中，两天的 ``meta``（sha256/captured_at）
    也不同；若按内容哈希去重就会把同一条公告写成多行，进而让证据行数与公告数对不上。
    口径：**一条公告一行，以首次命中为准**；后续命中的关键词只进日志，不改写既有行
    （改写会改变证据内容哈希，等于凭空多一条证据）。
    """
    existing: dict[str, dict] = {}
    order: list[str] = []
    for rec in iter_records(store.records):
        aid = (rec.get("announcement") or {}).get("announcementId")
        if not aid:
            continue
        if aid not in existing:
            order.append(aid)
        existing[aid] = rec
    res = AppendResult()
    for rec in merged:
        aid = (rec.get("announcement") or {}).get("announcementId")
        if not aid:
            continue
        if aid in existing:
            res.dup += 1
            continue
        existing[aid] = rec
        order.append(aid)
        res.new += 1
    from 数据分析模块.core.normalize import canonical_json

    tmp = store.records.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(canonical_json(existing[a]) + "\n" for a in order), encoding="utf-8")
    tmp.replace(store.records)
    store._ids = None
    store._rows = len(order)
    res.rows = store.rows
    return res


def fetch_cninfo(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    store = ctx.store(spec)
    store.ensure()
    since, until = ctx.window()
    keywords = list(spec.params.get("keywords") or [])
    max_pages = int(spec.params.get("max_pages") or 400)
    collected: list[dict] = []
    originals = 0
    failed = 0
    pages_fetched = 0

    for kw in keywords:
        page, total_pages = 1, 1
        while page <= min(total_pages, max_pages):
            if ctx.expired():
                failed += 1
                log(spec.source_id, f"超时退出：{kw} p{page}")
                break
            url = spec.endpoint + "?" + qs({
                "searchkey": kw, "sdate": since, "edate": until,
                "isfulltext": "false", "sortName": "pubdate", "sortType": "desc",
                "pageNum": str(page),
            })
            if ctx.dry_run:
                log(spec.source_id, f"[dry-run] GET {url}")
                break
            try:
                resp = ctx.client.get(url, headers=CNINFO_HEADERS)
                data = resp.json()
            except (FetchError, json.JSONDecodeError) as e:
                failed += 1
                log(spec.source_id, f"fail {kw} p{page}: {e}")
                break
            pages_fetched += 1
            store.save_original(f"{until}/{kw}_p{page}.json", resp.body)
            originals += 1
            total_pages = int(data.get("totalpages") or 0)
            collected.extend(cninfo_records(data, keyword=kw, meta=resp.meta))
            if not data.get("announcements") or page >= total_pages:
                break
            if ctx.limit and len(collected) >= ctx.limit:
                break
            page += 1
        if ctx.expired():
            break
        if ctx.limit and len(collected) >= ctx.limit:
            break

    merged = merge_cninfo(collected)
    if ctx.dry_run:
        return _result(spec, status="dry-run", rows_new=len(merged), dup=len(collected) - len(merged),
                       rows_total=store.rows, failed=failed, note=f"窗口 {since}~{until}，未落盘")

    res = _append_cninfo(store, merged)
    store.write_manifest(spec, window={"since": since, "until": until},
                         pages_fetched=pages_fetched,
                         originals_saved=originals, parse_mode="cninfo-merge")
    store.ensure_source_md(spec)
    return _result(spec, status="ok" if not failed else "partial", rows_new=res.new, dup=res.dup,
                   rows_total=res.rows, failed=failed, originals=originals,
                   note=f"窗口 {since}~{until}，页 {pages_fetched}")


# ---------------------------------------------------------------- 东财 F10
def _master_codes(limit: int | None = None) -> list[str]:
    if MASTER_DB.exists():
        con = sqlite3.connect(f"file:///{MASTER_DB.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
        try:
            codes = [r[0] for r in con.execute(
                "SELECT secucode FROM company WHERE secucode GLOB '??????????.*' ORDER BY secucode")]
        finally:
            con.close()
        if codes:
            return codes[:limit] if limit else codes
    legacy = LEGACY_DB
    if legacy.exists():
        con = sqlite3.connect(f"file:///{legacy.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
        try:
            codes = [r[0] for r in con.execute(
                "SELECT code FROM a_share_companies WHERE code GLOB '[0-9][0-9][0-9][0-9][0-9][0-9].*' "
                "ORDER BY code")]
        finally:
            con.close()
        return codes[:limit] if limit else codes
    return []


def _f10_query(report: str, code: str, *, page_size: int, sort_columns: str | None) -> list[str]:
    urls = []
    for flt in (f'(SECUCODE="{code}")', f'(SECURITY_CODE="{code.split(".")[0]}")'):
        params = {"reportName": report, "columns": "ALL", "filter": flt,
                  "pageNumber": 1, "pageSize": page_size}
        if sort_columns:
            params["sortColumns"] = sort_columns
            params["sortTypes"] = "-1"
        urls.append(F10_BASE + "?" + qs(params))
    return urls


def _fetch_f10(spec: SourceSpec, ctx: Ctx,
               parse: Callable[..., dict | None], *, report: str, page_size: int,
               sort_columns: str | None = None, periods: int | None = None) -> dict[str, Any]:
    store = ctx.store(spec)
    store.ensure()
    done = set() if ctx.refresh else {rec.get("secucode") for rec in iter_records(store.records)}
    all_codes = _master_codes()
    todo = all_codes if ctx.refresh else [c for c in all_codes if c not in done]
    empty_map = dict(ctx.state.get("empty_ids") or {})
    skip_recent = _recent_empty(empty_map)
    skipped = 0
    if not ctx.refresh:
        before = len(todo)
        todo = [c for c in todo if c not in skip_recent]
        skipped = before - len(todo)
    if ctx.limit:
        todo = todo[:ctx.limit]
    ok = failed = empty = originals = 0
    records: list[dict] = []
    failures: list[dict] = []
    today = date.today().isoformat()
    for code in todo:
        if ctx.expired():
            failed += 1
            failures.append({"secucode": code, "error": "run timeout", "at": now_iso()})
            log(spec.source_id, "超时退出，剩余代码留待下次")
            break
        if ctx.dry_run:
            log(spec.source_id, f"[dry-run] 待抓 {code}（剩余 {len(todo)}）")
            break
        last = "empty"
        for url in _f10_query(report, code, page_size=page_size, sort_columns=sort_columns):
            try:
                resp = ctx.client.get(url)
            except FetchError as e:
                last = e.reason
                continue
            rec = parse(code, resp.json(), resp.meta, **({"periods": periods} if periods else {}))
            if not rec:
                last = "empty result"
                continue
            store.save_original(f"{code}.json", resp.body)
            originals += 1
            records.append(rec)
            ok += 1
            break
        else:
            if last.startswith("empty"):
                # 源头无数据 ≠ 采集失败：不重试、不算失败，30 天内不再来撞
                empty += 1
                empty_map[code] = today
                log(spec.source_id, f"empty {code}")
            else:
                failed += 1
                failures.append({"secucode": code, "error": last, "at": now_iso()})
                log(spec.source_id, f"fail {code}: {last}")
    ctx.state["empty_ids"] = empty_map
    if ctx.dry_run:
        return _result(spec, status="dry-run", rows_new=len(todo), rows_total=store.rows,
                       note=f"待抓 {len(todo)} 个代码（已抓 {len(done)}，近 30 天空结果跳过 {skipped}）")
    res = store.upsert(records, key_field="secucode")
    store.write_manifest(spec, parsed_ok=ok, failed=failed, empty=empty, skipped_empty=skipped,
                         originals_saved=originals, parse_mode=spec.parser)
    store.ensure_source_md(spec)
    return _result(spec, status="ok" if not failed else ("partial" if ok else "failed"),
                   rows_new=res.new, dup=res.dup, rows_total=res.rows, failed=failed,
                   empty=empty, skipped=skipped, originals=originals, failures=failures,
                   note=f"待抓 {len(todo)}，成功 {ok}，空结果 {empty}，失败 {failed}，跳过 {skipped}")


def fetch_f10_org(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    return _fetch_f10(spec, ctx, f10_org_record, report=spec.params["report"], page_size=1)


def fetch_f10_holders(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    return _fetch_f10(spec, ctx, f10_holders_record, report=spec.params["report"],
                      page_size=30, sort_columns="END_DATE")


def fetch_f10_region(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    return _fetch_f10(spec, ctx, f10_region_record, report=spec.params["report"],
                      page_size=200, sort_columns="REPORT_DATE",
                      periods=int(spec.params.get("periods") or 3))


# ---------------------------------------------------------------- 巨潮公告正文
PDF_BASE = "http://static.cninfo.com.cn/"


def _announcement_candidates(categories: set[str]) -> list[dict[str, Any]]:
    """从 ds_cninfo_ann 的标题流里挑「值得读正文」的公告（按类目过滤）。"""
    ann_store = DatasetStore("ds_cninfo_ann")
    out: list[dict[str, Any]] = []
    for rec in iter_records(ann_store.records):
        a = rec.get("announcement") or {}
        aid = a.get("announcementId")
        adj = a.get("adjunctUrl") or ""
        if not aid or not adj:
            continue
        title = strip_em(a.get("announcementTitle"))
        cat, _country = classify_title(title)
        if categories and cat not in categories:
            continue
        pub = ""
        if a.get("announcementTime"):
            try:
                pub = date.fromtimestamp(a["announcementTime"] / 1000).isoformat()
            except (OverflowError, OSError, ValueError):
                pub = ""
        out.append({"aid": str(aid), "adjunct": adj, "title": title, "category": cat,
                    "sec_code": a.get("secCode") or "", "sec_name": a.get("secName") or "",
                    "pub_date": pub})
    return out


def fetch_cninfo_doc(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    """公告标题流 → 下载 PDF 原件 → 抽正文 → 条款级字段（金额/国别/对手方/标的）。

    口径：
    - 一条公告一条记录，``ann_id`` 为业务键；重跑幂等；
    - PDF 原文落 ``originals/<ann_id>.pdf``，抽取文本落 ``texts/<ann_id>.txt``；
    - 扫描件/加密件记 ``has_text=0`` 且不算失败（可后续接 OCR），HTTP 失败才算失败。
    """
    store = ctx.store(spec)
    store.ensure()
    cats = {str(c) for c in (spec.params.get("categories") or [])}
    cand = _announcement_candidates(cats)
    done = set() if ctx.refresh else {str(rec.get("ann_id")) for rec in iter_records(store.records)}
    todo = [c for c in cand if c["aid"] not in done]
    skipped = len(cand) - len(todo)
    if ctx.limit:
        todo = todo[:ctx.limit]

    ok = failed = empty = originals = 0
    records: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for c in todo:
        if ctx.expired():
            failed += 1
            failures.append({"ann_id": c["aid"], "error": "run timeout", "at": now_iso()})
            log(spec.source_id, "超时退出，剩余公告留待下次")
            break
        if ctx.dry_run:
            log(spec.source_id, f"[dry-run] 待抓 {c['aid']} {c['title'][:30]}")
            continue
        url = PDF_BASE + str(c["adjunct"]).lstrip("/")
        try:
            resp = ctx.client.get(url, timeout=max(30, ctx.client.timeout))
        except FetchError as e:
            failed += 1
            failures.append({"ann_id": c["aid"], "error": e.reason, "at": now_iso()})
            log(spec.source_id, f"fail {c['aid']}: {e.reason}")
            continue
        ext = pdftext.extract_text(resp.body)
        store.save_original(f"{c['aid']}.pdf", resp.body)
        originals += 1
        if ext["ok"]:
            store.save_text(f"{c['aid']}.txt", ext["text"])
            fields = docparse.parse_document(ext["text"], title=c["title"],
                                             category=c["category"])
            ok += 1
        else:
            fields = {"amount_text": None, "amount_usd_low": None, "amount_usd_high": None,
                      "amount_kind": None, "amount_confidence": "无", "amounts_found": 0,
                      "country": None, "country_all": [], "counterparty": None,
                      "subject": None, "overseas_entity": None,
                      "overseas_entity_country": None, "text_chars": ext["chars"]}
            empty += 1
            log(spec.source_id, f"no-text {c['aid']}: {ext['error']}")
        records.append({
            "ann_id": c["aid"], "dataset_id": spec.dataset_id,
            "source_url": url, "captured_at": resp.captured_at, "as_of": c["pub_date"],
            "raw_ref": f"originals/{c['aid']}.pdf", "raw_sha256": resp.sha256,
            "text_ref": f"texts/{c['aid']}.txt" if ext["ok"] else "",
            "text_sha256": pdftext.text_sha256(ext["text"]) if ext["ok"] else "",
            "text_head": ext["text"][:1200], "pdf_pages": ext["pages"],
            "text_chars": ext["chars"], "has_text": 1 if ext["ok"] else 0,
            "parse_error": "" if ext["ok"] else ext["error"],
            "sec_code": c["sec_code"], "sec_name": c["sec_name"],
            "title": c["title"], "category": c["category"], "pub_date": c["pub_date"],
            **fields,
        })

    if ctx.dry_run:
        return _result(spec, status="dry-run", rows_new=len(todo), rows_total=store.rows,
                       note=f"待抓 {len(todo)} 篇（已有 {len(done)}，类目过滤后 {len(cand)}）")
    res = store.upsert(records, key_field="ann_id")
    store.write_manifest(spec, ok=ok, empty=empty, failed=failed,
                         originals_saved=originals, parse_mode="pdf-text")
    store.ensure_source_md(spec)
    return _result(spec, status="ok" if not failed else ("partial" if ok or empty else "failed"),
                   rows_new=res.new, dup=res.dup, rows_total=res.rows, failed=failed,
                   empty=empty, skipped=skipped, originals=originals, failures=failures,
                   note=f"待抓 {len(todo)}，解析成功 {ok}，无文本 {empty}，失败 {failed}，跳过 {skipped}")


def reparse(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    """解析器升级后，**不重新下载**：直接读 ``texts/`` 重算字段并就地更新记录。

    采集贵、解析便宜。把「重解析」做成独立动作，调规则时不必再打一遍源站。
    """
    store = ctx.store(spec)
    store.ensure()
    if not store.records.exists():
        return _result(spec, status="failed", note="尚无 records.jsonl，先跑 fetch")
    recs: list[dict[str, Any]] = []
    missing = no_text = 0
    for rec in iter_records(store.records):
        ref = rec.get("text_ref") or ""
        if not ref or not rec.get("has_text"):
            no_text += 1
            recs.append(rec)
            continue
        path = store.dir / ref
        if not path.exists():
            missing += 1
            recs.append(rec)
            continue
        text = path.read_text(encoding="utf-8")
        fields = docparse.parse_document(text, title=rec.get("title"),
                                         category=rec.get("category"))
        recs.append({**rec, **fields})
    if ctx.dry_run:
        return _result(spec, status="dry-run", rows_new=len(recs), rows_total=store.rows,
                       note=f"将重算 {len(recs)} 条（无文本 {no_text}，文本缺失 {missing}）")
    res = store.upsert(recs, key_field="ann_id")
    store.write_manifest(spec, reparsed=len(recs), parse_mode="pdf-text-reparse")
    return _result(spec, status="ok", rows_new=res.new, dup=res.dup, rows_total=res.rows,
                   note=f"重算 {len(recs)} 条，字段变更 {res.new} 条（无文本 {no_text}，文本缺失 {missing}）")


# ---------------------------------------------------------------- 接管旧落盘 / A 交付
def adopt(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    """把历史落盘或 A 交付的数据归一到 ``raw/<dataset_id>/`` 规范目录。

    - 只搬「记录」与「原文」，不改内容语义（同一 raw 记录 → 同一证据哈希）；
    - 幂等：整表重写，重复运行结果逐字节相同；
    - 不删除旧文件（旧 raw 仍在，只是不再是构建入口）。
    """
    store = ctx.store(spec)
    store.ensure()
    if not spec.legacy:
        return _result(spec, status="failed", note="该源没有 legacy 路径，无法接管")

    legacy = PLATFORM_DIR / spec.legacy
    if not legacy.exists():
        return _result(spec, status="failed", note=f"旧落盘不存在：{legacy}")

    records: list[dict] = []
    copied = 0
    if legacy.is_dir():
        files = sorted(legacy.glob("*.jsonl"))
        raw_records: list[dict] = []
        for fp in files:
            raw_records.extend(iter_records(fp))
        records = merge_cninfo(raw_records) if spec.parser == "cninfo" else raw_records
        if not ctx.dry_run:
            for fp in files:
                store.save_original(f"legacy/{fp.name}", fp.read_bytes())
                copied += 1
    else:
        records = list(iter_records(legacy))
        if not ctx.dry_run:
            store.save_original(f"legacy/{legacy.name}", legacy.read_bytes())
            copied += 1

    if ctx.dry_run:
        return _result(spec, status="dry-run", rows_new=len(records), rows_total=store.rows,
                       note=f"将从 {spec.legacy} 接管 {len(records)} 条")

    res = store.rewrite(records)
    store.write_manifest(spec, adopted_from=spec.legacy, originals_saved=copied,
                         parse_mode=f"adopt-{spec.parser}")
    store.ensure_source_md(spec)
    return _result(spec, status="ok", rows_new=res.new, dup=res.dup, rows_total=res.rows,
                   originals=copied, note=f"接管自 {spec.legacy}",
                   empty_ids=_legacy_empty(spec))


def register_only(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    """A 已按规范交付：B 只做体检（行数/摘要）与入库，不重写其文件。"""
    store = ctx.store(spec)
    if not store.records.exists():
        return _result(spec, status="failed", note=f"缺少 {store.records}")
    return _result(spec, status="ok", rows_total=store.rows,
                   note="A 侧交付数据，B 侧只消费（records.jsonl 摘要见 _manifest.json）")


FETCHERS: dict[str, Callable[[SourceSpec, Ctx], dict[str, Any]]] = {
    "cninfo": fetch_cninfo,
    "cninfo_doc": fetch_cninfo_doc,
    "f10_org": fetch_f10_org,
    "f10_holders": fetch_f10_holders,
    "f10_region": fetch_f10_region,
    "gleif_lei": register_only,
}


def fetch(spec: SourceSpec, ctx: Ctx) -> dict[str, Any]:
    fn = FETCHERS.get(spec.parser)
    if fn is None:
        raise KeyError(f"没有适配器：{spec.source_id}（parser={spec.parser}）")
    return fn(spec, ctx)


def legacy_size(rel: str) -> int:
    p = PLATFORM_DIR / rel
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())