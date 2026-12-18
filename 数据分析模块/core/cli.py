# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import os
import sys

from .build import build
from .config import AS_OF, DB_PATH
from .db import connect, counts
from .evidence import EvidenceWriter
from .query import overview


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m 数据分析模块.core.cli", description="出海罗盘 Global Reach Intelligence")
    sub = parser.add_subparsers(dest="cmd")
    p_build = sub.add_parser("build", help="全量重建数据库、证据链、快照与离线前端")
    p_build.add_argument("--no-export", action="store_true", help="只重建数据库，不导出 web")
    p_build.add_argument("--quiet", action="store_true")
    p_serve = sub.add_parser("serve", help="启动只读 API + 产品页面")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8787)
    p_verify = sub.add_parser("verify", help="复算证据链与数据集摘要")
    p_stats = sub.add_parser("stats", help="输出数据库概览")
    p_crawl = sub.add_parser("crawl", help="抓取巨潮公告标题到落地区（不写库）")
    p_crawl.add_argument("--days", type=int, default=30, help="回溯天数")
    p_crawl.add_argument("--end", default="", help="截止日 YYYY-MM-DD")
    p_crawl.add_argument("--columns", default="szse,hke")
    p_crawl.add_argument("--workers", type=int, default=3)
    p_crawl.add_argument("--slice-days", type=int, default=1)
    p_crawl.add_argument("--keyword-pages", type=int, default=4)
    p_crawl.add_argument("--keywords", default="", help="逗号分隔，进入关键词历史通道")
    p_probe = sub.add_parser("probe", help="逐信源探查可达性并写入 source_registry")
    p_probe.add_argument("--persist", action="store_true")
    p_ted = sub.add_parser("ted", help="抓取欧盟 TED 采购公告到落地区")
    p_ted.add_argument("--days", type=int, default=45)
    p_ted.add_argument("--limit", type=int, default=3000)
    p_trace = sub.add_parser("trace", help="打印一条信号/一个主体的七步血缘（答辩现场演示用）")
    p_trace.add_argument("--signal", default="")
    p_trace.add_argument("--entity", default="")
    p_trace.add_argument("--top", type=int, default=5, help="--entity 时取最近 N 条信号逐个展开")
    sub.add_parser("api", help="打印 API 索引")
    args = parser.parse_args(argv)

    if args.cmd == "build":
        # v3 构建已冻结：数据存储模块/legacy_v3/compass.sqlite3 是 v4 构建的 LEGACY 只读输入，
        # 重写它会改变 ds_legacy_chain 的文件哈希，破坏 v4 证据链可复算性。
        if os.getenv("COMPASS_ALLOW_V3_BUILD", "") not in ("1", "true", "True"):
            print(
                "v3 构建已冻结：现行版本为 v4 分域多库。\n"
                "  重建：python -m 数据存储模块.warehouse.build\n"
                "  自检：python -m 数据存储模块.warehouse.verify\n"
                "数据存储模块/legacy_v3/compass.sqlite3 只作 v4 的 LEGACY 只读输入与冻结的 v3 页面快照；\n"
                "如确需重建 v3 演示库，请设置环境变量 COMPASS_ALLOW_V3_BUILD=1。",
                file=sys.stderr,
            )
            return 2
        build(export=not args.no_export, verbose=not args.quiet)
        return 0
    if args.cmd == "serve":
        from .server import serve
        serve(args.host, args.port)
        return 0
    if args.cmd == "verify":
        conn = connect(DB_PATH)
        result = EvidenceWriter(conn).verify_chain()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        conn.close()
        return 0 if result["ok"] else 1
    if args.cmd == "stats":
        conn = connect(DB_PATH)
        print(json.dumps({"as_of": AS_OF, "db": str(DB_PATH), "counts": counts(conn)},
                         ensure_ascii=False, indent=2))
        conn.close()
        return 0
    if args.cmd == "crawl":
        from 数据获取模块.ingest import announcements as ann
        kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
        entry = ann.crawl(
            days=args.days, end=args.end or None,
            columns=tuple(c.strip() for c in args.columns.split(",") if c.strip()),
            workers=args.workers, slice_days=args.slice_days,
            keywords=kws or None, keyword_pages=args.keyword_pages,
        )
        print(json.dumps({k: entry[k] for k in ("run_id", "mode", "window", "pages", "new_rows", "cache_rows")},
                         ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "probe":
        from .probe import run
        results = run(save=args.persist)
        print(json.dumps({k: {"http": v["status"], "ms": v["ms"], "detail": v["detail"]}
                          for k, v in results.items()}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "ted":
        from 数据获取模块.ingest import eu
        rows, meta = eu.fetch(days=args.days, limit=args.limit)
        print(json.dumps({"fetched_last_batch": len(rows), "kept_total": meta.get("kept"),
                          "cache_rows": len(eu.read_cache()),
                          "total_available": meta.get("total"), "pages": meta.get("pages"),
                          "skipped_pages": meta.get("skipped_pages"), "error": meta.get("error", "")},
                         ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "trace":
        from .lineage import explain_stage, trace_signal
        conn = connect(DB_PATH)
        if args.signal:
            out = trace_signal(conn, args.signal)
            if not out:
                print("未找到该信号：%s" % args.signal)
                return 1
            print("信号：%s" % out["object"]["title"])
            for i, step in enumerate(out["steps"], 1):
                print("  %d. %-6s %s" % (i, step["k"], step["v"]))
            conn.close()
            return 0
        if args.entity:
            out = explain_stage(conn, args.entity)
            e = out.get("entity") or {}
            print("主体：%s · %s（%s）" % (e.get("name", args.entity), out.get("stage"), out.get("stage_label")))
            print("规则：%s" % out["rule"])
            for s in out["supporting"][: args.top]:
                chain = trace_signal(conn, s["signal_id"])
                print("\n  · %s [%s] %s" % ((s["event_date"] or "")[:10], s["stage"], s["title"][:60]))
                if chain:
                    for i, step in enumerate(chain["steps"], 1):
                        print("      %d. %-6s %s" % (i, step["k"], step["v"]))
            conn.close()
            return 0
        print("请指定 --signal 或 --entity")
        return 2
    if args.cmd == "api":
        from .server import API_INDEX
        print(json.dumps(API_INDEX, ensure_ascii=False, indent=2))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
