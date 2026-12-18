# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any

from 数据分析模块.core.config import CAPTURE_TIME
from 数据分析模块.core.db import insert
from .common import source_meta


def ingest(conn: sqlite3.Connection) -> dict[str, Any]:
    gulf = conn.execute("SELECT * FROM gulf_suppliers").fetchone()
    # Counts are read from what was actually ingested, not hard-coded claims.
    gulf_rows = int(conn.execute("SELECT COUNT(*) FROM gulf_suppliers").fetchone()[0])
    vs_stats = {
        "systems": 1,
        "prompt_files": int(conn.execute("SELECT COUNT(*) FROM datasets WHERE dataset_id='valuesight'").fetchone()[0] and 0),
    }
    # Recover stats from audit payloads (single source of truth for build stats).
    audit_by_dataset: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT object_id,payload_json FROM audit_events WHERE action='dataset.seal'"):
        try:
            audit_by_dataset[row["object_id"]] = json.loads(row["payload_json"])
        except Exception:
            pass

    qrg = audit_by_dataset.get("qrg_governance", {})
    vs = audit_by_dataset.get("valuesight", {})
    browser = audit_by_dataset.get("browser_tool", {})
    gulf_seal = audit_by_dataset.get("gulf_sourcing", {})

    tools = [
        {
            "tool_id": "gulf_sourcing_agent",
            "name": "Gulf Sourcing Agent",
            "provider": "gulf-sourcing-agent",
            "category": "供应链 / 寻源",
            "status": "数据已接入",
            "mode": "候选供给池 + 审计事件 + 拒绝记录",
            "version": "repo @2026-12-11",
            "source_path": source_meta("gulf_sourcing")["path"],
            "stats": {
                "suppliers": gulf_rows,
                "audit_events": gulf_seal.get("audit_events", 0),
                "refusals": gulf_seal.get("refusals", 0),
            },
            "capabilities": [
                "把 221 条候选供给映射到主数据，保留核验状态与来源 URL",
                "接入 223 条 append-only 审计事件与 2 条拒绝记录",
                "按 HS 编码/品类查看候选池，作为生态链供给侧证据",
            ],
            "notes": "当前接入的是候选池与审计，不等同于已完成认证/报价；认证、报价表为空是明确缺口。",
        },
        {
            "tool_id": "valuesight",
            "name": "ValueSight",
            "provider": "ValueSight 提示词体系 V5.4.6",
            "category": "A股公司分析 / 投研",
            "status": "模板与样例已接入",
            "mode": "提示词目录 + 结论卡样例；执行器通过 DSH 调用",
            "version": "V5.4.6",
            "source_path": source_meta("valuesight")["path"],
            "stats": {
                "systems": vs.get("systems", 0),
                "domains": vs.get("domains", 0),
                "agents": vs.get("agents", 0),
                "prompt_files": vs.get("prompt_files", 0),
                "sample_cards": vs.get("sample_cards", 0),
            },
            "capabilities": [
                "行业 → 公司 → 造假识别 → 基本面 → 估值 → 审计的 L1 流水线模板",
                "8 个模块样例结论卡（天齐锂业，演示数据）与 DataChainID/信源等级结构",
                "报告卡片校验规则与 PDF 渲染工具可在外部运行",
            ],
            "notes": "系统索引 runnable=false，且样例卡是演示数据；本平台不把样卡当实时研究结论。",
        },
        {
            "tool_id": "qrg",
            "name": "QRG 量化研究治理",
            "provider": "quant-research-governance",
            "category": "数据治理 / 量化研究",
            "status": "治理目录已接入",
            "mode": "数据集登记 + 研究轮次 + 数据源状态",
            "version": "v0.24.0",
            "source_path": source_meta("qrg_governance")["path"],
            "stats": {
                "datasets": qrg.get("datasets", 0),
                "sources": qrg.get("sources", 0),
                "runs": qrg.get("runs", 0),
            },
            "capabilities": [
                "统一查看 217 个数据集的格式、覆盖期、状态、缺口与口径",
                "查看 14 个数据源的 ACTIVE/PLANNED/BLOCKED 状态",
                "查看 212 个研究 run 的结论码、家族与审计路径",
            ],
            "notes": "目录已接入；原始 parquet 数据湖不复制进本 demo，仍在外部治理库按权限访问。",
        },
        {
            "tool_id": "browser_tool",
            "name": "DSH Browser Tool",
            "provider": "@future/dsh-browser-tool",
            "category": "浏览器采集 / 证据",
            "status": "运行时可用",
            "mode": "API → RSS/静态 → 渲染 的无状态取数阶梯",
            "version": str(browser.get("version", "0.9.1")),
            "source_path": source_meta("browser_tool")["path"],
            "stats": {"tools": browser.get("tools", 18), "mode": "runtime"},
            "capabilities": [
                "browser_fetch ladder：官方 API → RSS/Atom → 静态 HTML → 动态渲染",
                "browser_collect/paginate：批量采集、断点续采与内容缓存",
                "截图/HTML/网络响应/DOM 快照落盘，形成可追溯证据",
            ],
            "notes": "验证码/登录始终留给人；批量采集只取有权访问的公开页面，不绕风控。",
        },
    ]
    for t in tools:
        insert(conn, "tool_capabilities", {
            "tool_id": t["tool_id"], "name": t["name"], "provider": t["provider"],
            "category": t["category"], "status": t["status"], "mode": t["mode"],
            "version": t["version"], "source_path": t["source_path"],
            "stats_json": json.dumps(t["stats"], ensure_ascii=False),
            "capabilities_json": json.dumps(t["capabilities"], ensure_ascii=False),
            "last_synced": CAPTURE_TIME, "notes": t["notes"],
        })
    return {"tools": len(tools)}
