# -*- coding: utf-8 -*-
"""CLI: python -m 数据分析模块.app export | serve

    python -m 数据分析模块.app export [--db-dir PATH] [--out-dir PATH]
    python -m 数据分析模块.app serve  [--host 127.0.0.1] [--port 8788] [--db-dir PATH] [--no-refresh]
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m 数据分析模块.app",
        description="出海罗盘 v4 产品与分析层（只读消费 数据存储模块/database 的 v4 分域多库）",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_exp = sub.add_parser("export", help="从 v4 库实时查询生成 数据分析模块/data/v4/snapshot.json 与 meta.json")
    p_exp.add_argument("--db-dir", default=None, help="v4 数据库目录（默认 数据存储模块/database）")
    p_exp.add_argument("--out-dir", default=None, help="输出目录（默认 数据分析模块/data/v4）")
    p_exp.add_argument("--quiet", action="store_true")

    p_srv = sub.add_parser("serve", help="启动 v4 只读 API + 静态页面（默认端口 8788）")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8788)
    p_srv.add_argument("--db-dir", default=None)
    p_srv.add_argument("--out-dir", default=None, help="快照目录（默认 数据分析模块/data/v4）")
    p_srv.add_argument("--no-refresh", action="store_true", help="启动时不重新导出快照")

    args = parser.parse_args(argv)
    if args.cmd == "export":
        from .export import export
        export(out_dir=args.out_dir, db_dir=args.db_dir, quiet=args.quiet)
        return 0
    if args.cmd == "serve":
        from .serve import serve
        try:
            serve(host=args.host, port=args.port, db_dir=args.db_dir, out_dir=args.out_dir,
                  refresh=not args.no_refresh)
        except OSError as exc:
            print("启动失败：%s（端口 %s 可能已被占用）" % (exc, args.port), file=sys.stderr)
            return 1
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())