# -*- coding: utf-8 -*-
"""采集编排层（v4 正式入口）。

职责边界：
- 采集（fetch）→ 原始响应落盘 + sha256 + captured_at；
- 解析（parse）→ 规范化记录落 ``数据存储模块/raw/<dataset_id>/records.jsonl``；
- 状态/断点/并发锁（state）；
- 每日运行、运行摘要（run-day / report）。

入库（build）与自检（verify）仍由 ``数据存储模块.warehouse`` 负责；本层不直接写业务库，
保证「采集可重跑、入库可重建、证据可回放」三段解耦。
"""

__all__ = ["spec", "httpc", "store", "state", "parsers", "adapters", "runner", "report"]