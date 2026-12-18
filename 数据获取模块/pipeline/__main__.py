# -*- coding: utf-8 -*-
"""``python -m 数据获取模块.pipeline`` —— 采集编排层 CLI。

    list                                     已注册源、最近状态、游标、行数
    fetch --source <id> [...]                单源采集+解析落盘（不写业务库）
    adopt --source <id>                     把旧落盘归一到 raw/<dataset_id>/ 规范目录
    run-day [--sources a,b] [--build]        每日增量（逐源，失败不阻塞）
    verify                                   v4 自检 + 管道层（records/登记/摘要）自检
    report [--date]                          打印当天运行摘要
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import report, runner, state
from .httpc import now_iso
from .spec import get


def _print(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def cmd_list(args: argparse.Namespace) -> int:
    rows = runner.list_sources()
    if args.json:
        _print(rows)
        return 0
    print(f"{'源':16s}{'方式':8s}{'增量键':16s}{'行数':>8s}  {'状态':4s}  {'最近运行':20s}  游标")
    for r in rows:
        print(f"{r['source_id']:16s}{r['integration_mode']:8s}{r['incremental_key']:16s}"
              f"{r['rows']:8d}  {str(r['last_status'] or '-'):4s}  "
              f"{str(r['last_run_at'] or '-'):20s}  {r['cursor'] or '-'}")
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    get(args.source)   # 未注册直接报错
    res = runner.fetch_one(args.source, since=args.since, until=args.until, limit=args.limit,
                           dry_run=args.dry_run, refresh=args.refresh, timeout_s=args.timeout)
    _print(res)
    return 0 if res.get("status") in ("ok", "partial", "dry-run") else 1


def cmd_adopt(args: argparse.Namespace) -> int:
    from . import adapters

    spec = get(args.source)
    ctx = adapters.Ctx(adapters.HttpClient(), dry_run=args.dry_run)
    res = adapters.adopt(spec, ctx)
    res["duration_s"] = 0.0
    empties = res.pop("empty_ids", {}) or {}
    if empties and not args.dry_run:
        st = state.load_state(args.source)
        merged = dict(st.get("empty_ids") or {})
        merged.update(empties)
        st["empty_ids"] = merged
        state.save_state(st)
    # 接管是一次性迁移，不进每日运行摘要（否则「今日新增」会被历史数据撑爆）
    state.log(args.source, f"adopt {res['status']} rows={res.get('rows_total')} "
                           f"empty={len(empties)} from={spec.legacy}")
    res["empty_ids_migrated"] = len(empties)
    _print(res)
    return 0 if res.get("status") in ("ok", "dry-run") else 1


def cmd_reparse(args: argparse.Namespace) -> int:
    from . import adapters

    spec = get(args.source)
    ctx = adapters.Ctx(adapters.HttpClient(), dry_run=args.dry_run)
    res = adapters.reparse(spec, ctx)
    res["duration_s"] = 0.0
    state.log(args.source, f"reparse {res['status']} changed={res.get('rows_new')}")
    _print(res)
    return 0 if res.get("status") in ("ok", "dry-run") else 1


def cmd_run_day(args: argparse.Namespace) -> int:
    sources = [s.strip() for s in (args.sources or "").split(",") if s.strip()] or None
    day = args.date or now_iso()[:10]
    summary = runner.run_day(day=day, sources=sources, since=args.since, until=args.until,
                             limit=args.limit, timeout_s=args.timeout, build=args.build,
                             verify=args.verify, dry_run=args.dry_run, refresh=args.refresh)
    data = report.load(day)
    print(report.render(data))
    failed = [r["source_id"] for r in summary["sources"] if r.get("status") == "failed"]
    if args.verify and not (summary.get("verify") or {}).get("ok", True):
        return 1
    return 0 if not failed else 1


def cmd_verify(args: argparse.Namespace) -> int:
    wh = runner._run_module("数据存储模块.warehouse.verify", "--json")
    pipe = runner.pipeline_checks(args.date)
    payload = {"warehouse": wh, "pipeline": pipe,
               "ok": bool(wh.get("ok")) and bool(pipe.get("ok"))}
    if args.json:
        _print(payload)
    else:
        print("== 仓库自检 ==", "通过" if wh.get("ok") else "未通过")
        for c in pipe["checks"]:
            print(f"  {'OK ' if c['ok'] else 'BAD'} {c['check']}: {c['detail']}")
        print("== 结论 ==", "通过" if payload["ok"] else "有未通过项")
    return 0 if payload["ok"] else 1


def cmd_intake(args: argparse.Namespace) -> int:
    """A 交付数据集扫描：manifest↔磁盘↔06 登记，写 intake_report.json。"""
    from . import intake

    rep = intake.scan()
    if not args.no_write:
        intake.write_report(rep)
    if args.json:
        _print(rep)
    else:
        print(intake.render(rep))
        if not args.no_write:
            print("报告：", intake.REPORT_PATH)
    s = rep["summary"]
    if args.strict:
        return 0 if (s["invalid"] == 0 and s["unregistered"] == 0 and s["changed"] == 0) else 1
    return 0 if s["invalid"] == 0 else 1


def cmd_report(args: argparse.Namespace) -> int:
    data = report.load(args.date)
    if not data.get("sources"):
        print(f"无 {args.date or now_iso()[:10]} 的运行摘要：{report.run_path(args.date)}")
        return 1
    if args.json:
        _print(data)
    else:
        print(report.render(data))
        print("摘要文件：", report.run_path(args.date))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m 数据获取模块.pipeline",
                                 description="出海罗盘采集编排层（fetch → raw/records → build）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="列出已注册源与最近状态")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("fetch", help="单源采集+解析落盘")
    p.add_argument("--source", required=True)
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--limit", type=int)
    p.add_argument("--timeout", type=int, default=runner.DEFAULT_TIMEOUT)
    p.add_argument("--refresh", action="store_true", help="忽略已抓集合，按 --limit 重抓（周期刷新）")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("adopt", help="旧落盘 → raw/<dataset_id>/ 规范目录")
    p.add_argument("--source", required=True)
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("reparse", help="用新解析规则重算已有记录（不重新下载）")
    p.add_argument("--source", required=True)
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("run-day", help="每日增量（逐源）")
    p.add_argument("--date")
    p.add_argument("--sources", help="逗号分隔，缺省跑 auto=True 的源")
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--limit", type=int)
    p.add_argument("--timeout", type=int, default=runner.DEFAULT_TIMEOUT)
    p.add_argument("--build", action="store_true", help="跑完后重建 v4")
    p.add_argument("--verify", action="store_true", help="跑完后自检")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("verify", help="仓库 + 管道自检")
    p.add_argument("--date")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("intake", help="扫描 A 交付数据集：manifest↔磁盘↔06 登记一致性")
    p.add_argument("--json", action="store_true")
    p.add_argument("--strict", action="store_true", help="有 changed/unregistered 也返回非 0")
    p.add_argument("--no-write", action="store_true", help="不写 intake_report.json")

    p = sub.add_parser("report", help="打印运行摘要")
    p.add_argument("--date")
    p.add_argument("--json", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = build_parser().parse_args(argv)
    return {"list": cmd_list, "fetch": cmd_fetch, "adopt": cmd_adopt,
            "reparse": cmd_reparse, "run-day": cmd_run_day, "verify": cmd_verify,
            "intake": cmd_intake, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())