# -*- coding: utf-8 -*-
"""编排：单源采集（带锁/状态/日志）、每日增量、运行摘要、管道自检。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from 数据分析模块.core.config import DB_DIR, PLATFORM_DIR

from . import adapters, report
from .httpc import HttpClient, now_iso
from .spec import LOG_DIR, RAW, get, all_sources, auto_sources, records_path
from .state import FileLock, load_state, log, remember, save_state
from .store import iter_records

DEFAULT_TIMEOUT = 1800


def fetch_one(source_id: str, *, since: str | None = None, until: str | None = None,
              limit: int | None = None, dry_run: bool = False, refresh: bool = False,
              timeout_s: int | None = DEFAULT_TIMEOUT,
              client: HttpClient | None = None) -> dict[str, Any]:
    spec = get(source_id)
    state = load_state(source_id)
    ctx = adapters.Ctx(client or HttpClient(), since, until, limit, dry_run, refresh, timeout_s,
                       state=state)
    t0 = time.time()
    lock = nullcontext() if dry_run else FileLock(source_id)
    with lock:
        result = adapters.fetch(spec, ctx)
    result["duration_s"] = round(time.time() - t0, 1)
    if ctx.client.failures and not result.get("failures"):
        result["failures"] = ctx.client.failures[:200]
    result.setdefault("failures", [])

    if not dry_run:
        state["last_run_at"] = result["at"]
        state["last_status"] = result["status"]
        state["last_rows_new"] = int(result.get("rows_new") or 0)
        state["rows_total"] = int(result.get("rows_total") or 0)
        state["cursor"] = until or state.get("cursor")
        if ctx.state.get("empty_ids"):
            state["empty_ids"] = ctx.state["empty_ids"]
        if result["status"] in ("ok", "partial"):
            state["last_success_at"] = result["at"]
        state["failures"] = (result.get("failures") or [])[:200]
        runs = state.get("runs") or []
        runs.append({"at": result["at"], "status": result["status"],
                     "rows_new": state["last_rows_new"], "failed": int(result.get("failed") or 0),
                     "duration_s": result["duration_s"]})
        state["runs"] = runs[-30:]
        remember(state, _new_ids(spec.dataset_id))
        save_state(state)
        report.record_source(result)
        log(source_id, f"{result['status']} new={result.get('rows_new')} dup={result.get('dup')} "
                       f"total={result.get('rows_total')} failed={result.get('failed')} "
                       f"{result['duration_s']}s")
    return result


def _new_ids(dataset_id: str) -> list[str]:
    """最近一批记录的主键（只用于 state 展示，去重仍以 records.jsonl 为准）。"""
    ids: list[str] = []
    path = records_path(dataset_id)
    if not path.exists():
        return ids
    from .store import record_key

    for rec in iter_records(path):
        ids.append(record_key(rec))
        if len(ids) >= 200_000:
            break
    return ids


def run_day(*, day: str | None = None, sources: list[str] | None = None,
            since: str | None = None, until: str | None = None, limit: int | None = None,
            timeout_s: int = DEFAULT_TIMEOUT, build: bool = False,
            verify: bool = False, dry_run: bool = False, refresh: bool = False) -> dict[str, Any]:
    ids = sources or [s.source_id for s in auto_sources()]
    results: list[dict[str, Any]] = []

    # 先看 A 有没有新交付/更新（自动化：不靠人记得跑 intake）
    if not dry_run:
        try:
            from . import intake

            int_rep = intake.scan()
            intake.write_report(int_rep)
            report.record_stage("intake", int_rep["summary"], day=day)
            s = int_rep["summary"]
            print(f"== intake == 数据集 {s['datasets']}：已入库 {s['integrated']} · "
                  f"有更新 {s['changed']} · 未接入 {s['unregistered']} · 有问题 {s['invalid']}",
                  flush=True)
        except Exception as e:  # noqa: BLE001 - intake 扫描失败不影响采集
            log("intake", f"scan failed: {type(e).__name__}: {e}")

    for sid in ids:
        try:
            res = fetch_one(sid, since=since, until=until, limit=limit, refresh=refresh,
                            timeout_s=timeout_s, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001 - 单源失败不得丢整批
            res = {"source_id": sid, "dataset_id": get(sid).dataset_id, "status": "failed",
                   "rows_new": 0, "rows_total": 0, "failed": 1, "duration_s": 0.0,
                   "error": f"{type(e).__name__}: {e}"}
            log(sid, f"failed: {res['error']}")
            if not dry_run:
                report.record_source(res)
        results.append(res)
        print(f"  {sid:16s} {res['status']:8s} new={res.get('rows_new', 0):>6} "
              f"total={res.get('rows_total', 0):>7} failed={res.get('failed', 0):>4} "
              f"{res.get('duration_s', 0):>6}s", flush=True)

    summary = {"sources": results}
    if build and not dry_run:
        print("== build ==", flush=True)
        summary["build"] = _run_module("数据存储模块.warehouse.build")
        report.record_stage("build", summary["build"], day=day)
    if verify and not dry_run:
        print("== verify ==", flush=True)
        summary["verify"] = _run_module("数据存储模块.warehouse.verify", "--json")
        report.record_stage("verify", summary["verify"], day=day)
    return summary


def _run_module(module: str, *args: str) -> dict[str, Any]:
    """跑子进程模块，并把**完整** stdout/stderr 落盘。

    只回传 stderr 尾部 800 字是不够的：build 的失败往往夹杂长栈，尾部只剩一句
    「sqlite3.OperationalError」，看不到是哪条 SQL。现在全量写
    ``数据存储模块/cache/logs/<module>_<时间>.log``，结果里给路径 + 尾部摘要。
    """
    t0 = time.time()
    proc = subprocess.run([sys.executable, "-m", module, *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    payload: Any = out
    parsed = False
    try:
        payload = json.loads(out)
        parsed = True
    except json.JSONDecodeError:
        pass
    ok = proc.returncode == 0
    if module.endswith("verify") and isinstance(payload, dict):
        ok = bool(payload.get("ok")) and ok

    stamp = now_iso().replace(":", "").replace("-", "")[:15]
    log_file = LOG_DIR / f"{module.split('.')[-1]}_{stamp}.log"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file.write_text(
        f"# {module} {' '.join(args)}\n# returncode={proc.returncode} "
        f"duration={round(time.time() - t0, 1)}s\n\n=== STDOUT ===\n{out}\n\n=== STDERR ===\n{err}\n",
        encoding="utf-8")
    return {
        "ok": ok,
        "returncode": proc.returncode,
        "duration_s": round(time.time() - t0, 1),
        "result": payload,
        "result_parsed": parsed,
        "stdout_tail": out[-1500:],
        "stderr_tail": err[-2000:],
        "log_path": str(log_file),
    }


# ---------------------------------------------------------------- 展示与自检
def list_sources() -> list[dict[str, Any]]:
    rows = []
    for spec in all_sources():
        st = load_state(spec.source_id)
        path = records_path(spec.dataset_id)
        rows.append({
            "source_id": spec.source_id,
            "dataset_id": spec.dataset_id,
            "access": spec.access,
            "integration_mode": spec.integration_mode,
            "incremental_key": spec.incremental_key,
            "auto": spec.auto,
            "records": str(path.relative_to(PLATFORM_DIR)).replace("\\", "/"),
            "rows": sum(1 for _ in iter_records(path)),
            "last_run_at": st.get("last_run_at"),
            "last_status": st.get("last_status"),
            "cursor": st.get("cursor"),
            "failures": len(st.get("failures") or []),
        })
    return rows


def pipeline_checks(day: str | None = None) -> dict[str, Any]:
    """管道层自检：records 落盘、数据集登记、摘要一致、运行摘要可读。"""
    import sqlite3

    checks: list[dict[str, Any]] = []
    ev_db = DB_DIR / "06_evidence.sqlite3"
    datasets: dict[str, dict] = {}
    if ev_db.exists():
        con = sqlite3.connect(f"file:///{ev_db.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            for r in con.execute("SELECT * FROM dataset"):
                datasets[r["dataset_id"]] = dict(r)
        finally:
            con.close()

    for spec in all_sources():
        path = records_path(spec.dataset_id)
        exists = path.exists()
        rows = sum(1 for _ in iter_records(path)) if exists else 0
        checks.append({"check": f"{spec.source_id} records.jsonl 存在", "ok": exists,
                       "detail": f"{rows} 行 · {path.relative_to(PLATFORM_DIR)}"})
        from 数据分析模块.core.registry import BY_ID as REGISTRY

        checks.append({"check": f"{spec.source_id} 已在 registry 分级", "ok": spec.source_id in REGISTRY,
                       "detail": spec.grade})
        if not exists:
            continue
        meta = datasets.get(spec.dataset_id)
        checks.append({"check": f"{spec.source_id} 已在 06 登记数据集", "ok": meta is not None,
                       "detail": spec.dataset_id})
        if meta and meta.get("sha256"):
            from 数据存储模块.warehouse.build import file_sha

            actual = file_sha(path)
            checks.append({"check": f"{spec.source_id} 数据集摘要与 records 一致",
                           "ok": actual == meta.get("sha256"),
                           "detail": f"db={str(meta.get('sha256'))[:16]} file={actual[:16]}"})

    day_report = report.load(day)
    checks.append({"check": "运行摘要可读", "ok": bool(day_report.get("date")),
                   "detail": str(report.run_path(day).relative_to(PLATFORM_DIR))})

    # ---- intake：A 交付数据集的一致性与「序列摘要」可复算性 ----
    from . import intake

    int_rep = intake.scan()
    s = int_rep["summary"]
    checks.append({"check": "intake：交付 manifest 与磁盘一致（invalid=0）",
                   "ok": s["invalid"] == 0,
                   "detail": f"invalid={s['invalid']} / 共 {s['datasets']} 个数据集"})
    checks.append({"check": "intake：交付数据集全部已登记（unregistered=0）",
                   "ok": s["unregistered"] == 0,
                   "detail": f"unregistered={s['unregistered']}"})
    checks.append({"check": "intake：库内摘要与交付文件一致（changed=0）",
                   "ok": s["changed"] == 0,
                   "detail": f"changed={s['changed']}"})
    dg = intake.verify_digests()
    checks.append({"check": "序列摘要证据可用 records.jsonl 复算一致",
                   "ok": dg["ok"],
                   "detail": f"{dg['checked_series']} 条序列"
                             + ("" if dg["ok"] else "；不一致：" + "; ".join(dg["mismatch"][:2]))})
    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "datasets_registered": len(datasets)}