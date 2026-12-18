"""将 UN Comtrade CSV 或抓取结果写入 SQLite。"""
from __future__ import annotations

# 假设：--years 的起止年份都包含在内，伙伴代码按整数解析，商品代码保留原文。
# 既有表没有核验状态列；适配器不新增结论字段。CSV 中空白数值按契约写为
# SQL NULL（待核），不换算为零；来源与抓取时间沿用输入，不自行补造。

import argparse
import csv
import json
import sqlite3
import sys
import time
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing
from os import PathLike
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCHEMA_PATH = _REPO_ROOT / "data" / "schema" / "009_trade_flow.sqlite.sql"

if __package__ in (None, ""):
    # 直接执行文件时也使用仓库内的同一个抓取模块，不依赖当前工作目录。
    sys.path.insert(0, str(_REPO_ROOT))

from data.sources.comtrade.fetch_trade import CSV_FIELDS, fetch_trade

_Path = str | PathLike[str]
_FIELDS = tuple(CSV_FIELDS)
_INTEGER_FIELDS = frozenset(("year", "reporter_code", "partner_code"))
_REAL_FIELDS = frozenset(("net_wgt_kg", "cif_value_usd"))

_UPSERT_SQL = """
INSERT OR REPLACE INTO trade_flow (
    year, reporter_code, hs6, partner_code, partner_name,
    flow, net_wgt_kg, cif_value_usd, source_url, fetched_at
) VALUES (
    :year, :reporter_code, :hs6, :partner_code, :partner_name,
    :flow, :net_wgt_kg, :cif_value_usd, :source_url, :fetched_at
)
"""


def _ensure_schema(conn: sqlite3.Connection) -> None:
    # 使用仓库的 DDL，避免适配器维护的主键或索引定义与迁移文件分叉。
    conn.executescript(_SCHEMA_PATH.read_text(encoding="utf-8"))


def _csv_records(reader: csv.DictReader) -> Iterator[dict[str, object]]:
    headers = reader.fieldnames or []
    missing = [field for field in _FIELDS if field not in headers]
    if missing:
        raise ValueError(f"CSV 缺少必需列：{', '.join(missing)}")
    if len(headers) != len(set(headers)):
        raise ValueError("CSV 列名重复，无法确定对应的原始值")

    for row in reader:
        record: dict[str, object] = {}
        for field in _FIELDS:
            raw = row[field]
            # 短行表示输入缺字段，不能当作来源明确给出的空数值。
            if raw is None:
                raise ValueError(f"CSV 第 {reader.line_num} 行缺少字段 {field}")
            try:
                if field in _INTEGER_FIELDS:
                    record[field] = int(raw)
                elif field in _REAL_FIELDS:
                    record[field] = None if raw == "" else float(raw)
                else:
                    record[field] = raw
            except ValueError as exc:
                raise ValueError(
                    f"CSV 第 {reader.line_num} 行字段 {field} 的数值无效：{raw!r}"
                ) from exc
        yield record


def _write_records(
    conn: sqlite3.Connection, records: Iterable[Mapping[str, object]]
) -> dict[str, int]:
    rows = 0
    upserted = 0
    # 整批提交，避免后续坏行让调用方误以为部分导入已经成功。
    with conn:
        with closing(conn.cursor()) as cursor:
            for record in records:
                cursor.execute(_UPSERT_SQL, {field: record[field] for field in _FIELDS})
                rows += 1
                # 替换已有主键仍算一次写入，不按表的净增行数计数。
                upserted += cursor.rowcount
    return {"rows": rows, "upserted": upserted}


def import_csv(db_path: _Path, path: _Path) -> dict[str, int]:
    """将 path 指向的 UTF-8 CSV 导入 db_path，返回读取与写入行数。

    文件、字段、数值或数据库操作无效时抛出异常；失败批次不保留部分记录。
    """
    with closing(sqlite3.connect(db_path)) as conn:
        _ensure_schema(conn)
        with Path(path).open("r", encoding="utf-8", newline="") as handle:
            return _write_records(conn, _csv_records(csv.DictReader(handle, strict=True)))


def run(
    db_path: _Path,
    *,
    reporter: int,
    years: list[int],
    partners: Iterable[int],
    cmd_codes: Iterable[str],
    flow: str = "M",
    fetch=None,
    sleep=time.sleep,
    cache_dir: _Path | None = None,
    retries: int = 3,
) -> dict[str, int]:
    """按给定代码、年份和流向抓取并写入 db_path，返回记录与写入行数。

    fetch、sleep、cache_dir 和 retries 交给抓取器。抓取、记录缺字段或
    数据库操作失败时抛出异常；失败批次不保留部分记录。
    """
    with closing(sqlite3.connect(db_path)) as conn:
        _ensure_schema(conn)
        # 跨年查询和缓存键生成会反复读取代码，避免一次性迭代器被提前耗尽。
        records = fetch_trade(
            years=years,
            reporter=reporter,
            partners=tuple(partners),
            cmd_codes=tuple(cmd_codes),
            flow=flow,
            fetch=fetch,
            sleep=sleep,
            cache_dir=cache_dir,
            retries=retries,
        )
        return _write_records(conn, records)


def main(argv: list[str]) -> int:
    """解析不含程序名的参数；成功时打印 JSON 并返回 0。

    帮助或用法错误由 argparse 抛出 SystemExit；导入和抓取异常向上传播。
    """
    parser = argparse.ArgumentParser(description="将 UN Comtrade 贸易数据写入 SQLite")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--import-csv", type=Path, metavar="PATH")
    parser.add_argument("--reporter", type=int)
    parser.add_argument("--years", nargs=2, type=int, metavar=("START", "END"))
    parser.add_argument("--partners", nargs="+", type=int)
    parser.add_argument("--cmd", nargs="+")
    parser.add_argument("--flow", default="M")
    parser.add_argument("--cache-dir", type=Path)
    args = parser.parse_args(argv)

    if args.import_csv is not None:
        stats = import_csv(args.db, args.import_csv)
    else:
        # 仅抓取模式需要查询条件，CSV 导入不应依赖这些参数。
        required = (
            ("--reporter", args.reporter),
            ("--years", args.years),
            ("--partners", args.partners),
            ("--cmd", args.cmd),
        )
        missing = [option for option, value in required if value is None]
        if missing:
            parser.error(f"抓取模式缺少必需参数：{', '.join(missing)}")
        start, end = args.years
        if start > end:
            parser.error("--years 的 START 不能大于 END")
        stats = run(
            args.db,
            reporter=args.reporter,
            years=list(range(start, end + 1)),
            partners=args.partners,
            cmd_codes=args.cmd,
            flow=args.flow,
            cache_dir=args.cache_dir,
        )
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
