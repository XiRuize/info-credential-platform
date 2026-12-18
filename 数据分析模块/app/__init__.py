# -*- coding: utf-8 -*-
"""v4 产品与分析应用层（只读消费端）。

- export：从 v4 分域多库实时查询生成快照（数据分析模块/data/v4/snapshot.json + meta.json）
- serve ：只读 HTTP API + v4 静态页面（默认 8788；旧 v3 终端 8787 / 数据分析模块.core.server 不受影响）

本包不写任何数据库文件：所有 SQLite 连接均以 ``mode=ro`` 只读 URI 打开，
并设置 ``PRAGMA query_only=ON``；对外产物只写入 ``数据分析模块/data/v4/``。
"""
from __future__ import annotations

__all__ = ["db", "queries", "export", "serve"]