# -*- coding: utf-8 -*-
"""Read-only access to the v4 domain databases and materialized warehouse."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_DIR = ROOT / "数据存储模块" / "database"
DEFAULT_OUT_DIR = ROOT / "数据分析模块" / "data" / "v4"
DEFAULT_WEB_DIR = ROOT / "前端模块" / "v4"

# 逻辑别名 -> 物理文件名（v4 分域多库 + 只读物化总库）
DB_FILES = {
    "master": "01_master.sqlite3",
    "odi": "02_odi.sqlite3",
    "patent": "03_patent.sqlite3",
    "signal": "04_signal.sqlite3",
    "intel": "05_intel.sqlite3",
    "evidence": "06_evidence.sqlite3",
    "market": "07_market.sqlite3",
    "chain": "08_chain.sqlite3",
    "warehouse": "compass.sqlite3",
}

# 附着到总库连接上的域库别名（总库自身不设别名，直接用表名）
ATTACH_ALIASES = ("master", "odi", "patent", "signal", "intel", "evidence", "market", "chain")


def resolve_db_dir(directory: str | os.PathLike | None = None) -> Path:
    """解析 v4 数据库目录；可用环境变量 COMPASS_V4_DB_DIR 覆盖。"""
    if directory:
        return Path(directory)
    return Path(os.environ.get("COMPASS_V4_DB_DIR") or DEFAULT_DB_DIR)


def ro_uri(path: str | os.PathLike) -> str:
    """SQLite 只读 URI（Windows 中文路径同样可用）。"""
    p = Path(path).resolve().as_posix()
    return "file:" + p + "?mode=ro"


def connect_ro(path: str | os.PathLike) -> sqlite3.Connection:
    """以只读方式打开单个 SQLite 库。任何写操作都会被 SQLite 拒绝。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(
            "v4 数据库不存在：%s（请先运行 python -m 数据存储模块.warehouse.build）" % p
        )
    con = sqlite3.connect(ro_uri(p), uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    return con


@contextmanager
def open_v4(directory: str | os.PathLike | None = None):
    """打开 v4 只读连接，并把 8 个域库 ATTACH 为别名（master/odi/patent/signal/intel/evidence/market/chain）。

    用法::

        with open_v4() as con:
            con.execute("SELECT COUNT(*) FROM company_360").fetchone()[0]
            con.execute("SELECT COUNT(*) FROM intel.need_score").fetchone()[0]
    """
    d = resolve_db_dir(directory)
    con = connect_ro(d / DB_FILES["warehouse"])
    try:
        for alias in ATTACH_ALIASES:
            p = d / DB_FILES[alias]
            if p.exists():
                con.execute("ATTACH DATABASE ? AS " + alias, (ro_uri(p),))
        yield con
    finally:
        con.close()


def db_exists(directory: str | os.PathLike | None = None) -> bool:
    d = resolve_db_dir(directory)
    return (d / DB_FILES["warehouse"]).exists()