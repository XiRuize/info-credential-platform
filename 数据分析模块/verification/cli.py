#!/usr/bin/env python
"""C6 CLI —— 断网状态下验证证据包。

用法：
    python -m 数据分析模块.verification.cli verify <package.json> --anchor-key <hex>

输出：逐条检查结果 + 总判定；exit code 0 = pass，1 = fail。
零网络依赖：不 import 任何请求/HTTP 库。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .verify import verify_evidence_package


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ICP 证据包离线验证器")
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="验证证据包")
    v.add_argument("package", help="证据包 JSON 文件路径")
    v.add_argument("--anchor-key", required=True, help="锚点密钥（hex），演示后端为 HMAC-SHA256 密钥")
    args = parser.parse_args(argv)

    pkg = json.loads(Path(args.package).read_text(encoding="utf-8"))
    result = verify_evidence_package(pkg, bytes.fromhex(args.anchor_key))

    print(f"证据包验证：{result['status'].upper()}")
    for c in result["checks"]:
        mark = "PASS" if c["ok"] else "FAIL"
        print(f"  [{mark}] {c['check']}" + (f" — {c['detail']}" if c["detail"] else ""))
    subject = result.get("subject")
    if subject:
        print(f"主体：{subject['obj_id']} ({subject['obj_type']}) obj_hash={subject['obj_hash'][:26]}…")
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
