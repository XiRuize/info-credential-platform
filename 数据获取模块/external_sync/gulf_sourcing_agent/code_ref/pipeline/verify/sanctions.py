# 假设：每次 CLI 调用只输出一份 JSON，因此两种筛查模式互斥。
# 零命中仅表示本次查询没有匹配行，不代表供应商已获合规确认。
# 名单中的 NULL 原样输出为 JSON null，表示该来源字段待核，不补造数据。
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing

from pipeline.resolve.entities import normalize_name


_MATCH_FIELDS = (
    "source",
    "dataid",
    "name",
    "entity_type",
    "list_type",
    "reference_number",
    "listed_on",
    "is_alias",
)

# 将投影和结果键绑定在一起，避免字段错位导致命中记录指向错误的证据。
_MATCH_SQL = (
    f"SELECT {', '.join(_MATCH_FIELDS)} FROM main.sanctions_name "
    "WHERE name_norm = ? ORDER BY is_alias, dataid, source"
)


def _has_sanctions_table(conn: sqlite3.Connection) -> bool:
    with closing(conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?",
        ("sanctions_name",),
    )) as cursor:
        return cursor.fetchone() is not None


def screen_name(conn: sqlite3.Connection, name: str | None) -> dict:
    """用已有连接精确筛查名称，返回归一化键、命中数及名单原始字段。

    空白输入或缺少名单表按契约返回零命中；归一化与数据库错误向调用方传播。
    """
    result = {"name": name or "", "name_norm": "", "match_count": 0, "matches": []}
    if name is None or not name.strip():
        return result

    norm = normalize_name(name)
    result["name_norm"] = norm
    if not _has_sanctions_table(conn):
        return result

    with closing(conn.execute(_MATCH_SQL, (norm,))) as cursor:
        matches = [dict(zip(_MATCH_FIELDS, row)) for row in cursor]
    result["matches"] = matches
    result["match_count"] = len(matches)
    return result


def scan_suppliers(conn: sqlite3.Connection) -> list[dict]:
    """按候选 ID 返回命中者及筛查明细；无命中或缺少名单表时返回空列表。

    名单存在时必须能读取候选表；查询与归一化错误向调用方传播。
    """
    if not _has_sanctions_table(conn):
        return []

    hits = []
    with closing(conn.execute(
        "SELECT id, supplier_name FROM candidate_pool ORDER BY id"
    )) as cursor:
        for supplier_id, supplier_name in cursor:
            result = screen_name(conn, supplier_name)
            if result["match_count"]:
                hits.append({"supplier_id": supplier_id, **result})
    return hits


def main(argv: list[str]) -> int:
    """解析不含程序名的参数，输出筛查 JSON 并返回 0；缺少模式时返回 2。

    其他参数错误由 argparse 报错退出；数据库与输出错误不转成零命中。
    """
    parser = argparse.ArgumentParser(description="按归一化名称精确筛查制裁名单")
    parser.add_argument("--db", required=True, help="SQLite 数据库路径")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--name", help="待筛查的名称")
    mode.add_argument("--scan-suppliers", action="store_true", help="筛查候选供应商")
    args = parser.parse_args(argv)

    if args.name is None and not args.scan_suppliers:
        parser.print_usage(sys.stderr)
        return 2

    with closing(sqlite3.connect(args.db)) as conn:
        if args.name is not None:
            result = screen_name(conn, args.name)
        else:
            result = scan_suppliers(conn)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
