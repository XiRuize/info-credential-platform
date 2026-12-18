# -*- coding: utf-8 -*-
"""Paths and environment-driven configuration.

The source rooms are large and intentionally kept outside this repository.
Override any path with an environment variable when the repo is moved.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# --- 顶层功能模块目录（2026-12-17 整理） ------------------------------------
STORAGE_DIR = ROOT / "数据存储模块"
ANALYSIS_DIR = ROOT / "数据分析模块"
FRONTEND_DIR = ROOT / "前端模块"
TEMP_DIR = ROOT / "临时工作目录"

# 数据存储：分域多库、原始落盘、缓存/状态、导出、v3 冻结库
PLATFORM_DIR = STORAGE_DIR            # 兼容旧名：数据存储根
DB_DIR = STORAGE_DIR / "database"
LEGACY_DIR = STORAGE_DIR / "legacy_v3"
LEGACY_DB = LEGACY_DIR / "compass.sqlite3"
DB_PATH = Path(os.getenv("COMPASS_DB", str(LEGACY_DB)))
EXPORT_DIR = STORAGE_DIR / "exports"
SNAPSHOT_PATH = EXPORT_DIR / "snapshot.json"
SCHEMA_PATH = LEGACY_DIR / "schema.sql"
RAW_DIR = Path(os.getenv("COMPASS_RAW", str(STORAGE_DIR / "raw")))
CACHE_DIR = Path(os.getenv("COMPASS_CACHE", str(STORAGE_DIR / "cache")))

# 前端：v4 现行 + v3 旧终端 + v0 demo
WEB_TEMPLATE = FRONTEND_DIR / "v3_legacy" / "compass.template.html"
WEB_CSS = FRONTEND_DIR / "v3_legacy" / "compass.css"
WEB_JS = FRONTEND_DIR / "v3_legacy" / "compass.js"
WEB_OUT = FRONTEND_DIR / "v3_legacy" / "compass.html"
WEB_V4_DIR = FRONTEND_DIR / "v4"

AS_OF = os.getenv("COMPASS_AS_OF", "2026-12-15")
CAPTURE_TIME = os.getenv("COMPASS_CAPTURED_AT", "2026-12-15T15:00:00+08:00")

DESKTOP = Path(os.getenv("COMPASS_DESKTOP", r"C:\Users\生升\Desktop"))
DATAROOM = Path(os.getenv("COMPASS_DATAROOM", str(DESKTOP / "dataroom")))
FUTURE = Path(os.getenv("COMPASS_FUTURE", str(DESKTOP / "未来")))
PRODUCT_DATA = ANALYSIS_DIR / "data"

# --- live acquisition (v3 data hub) ---------------------------------------
ANN_CACHE = CACHE_DIR / "announcements.jsonl"      # 公告标题流（采集产物，可重建）
ANN_CRAWL_LOG = CACHE_DIR / "announcements.crawl.json"
LIVE_SWITCH = os.getenv("COMPASS_LIVE", "1") not in ("0", "false", "False", "")

# 出海进度与金融需求的可配置口径
HOT_DAYS = 30          # 热点窗口：最近 N 天内的动作算"新发生"
OPEN_TENDER_DAYS = 90  # 招标到期提醒窗口

SOURCES = {
    "wealth_mapping": {
        "name": "全球富豪 Mapping（2000–2025）",
        "kind": "wealth",
        "path": os.getenv(
            "COMPASS_WEALTH_XLSX",
            str(DATAROOM / "全球富豪mapping研究" / "01_交付物" / "全球富豪mapping_2000-2025.xlsx"),
        ),
        "as_of": "2025-12-31",
        "captured_at": "2026-12-15",
        "confidence": "中",
        "integration_mode": "bulk_xlsx",
    },
    "sovereign_tenders": {
        "name": "中东主权国家与主权基金招标扫描台账（26 国）",
        "kind": "tender",
        "path": os.getenv(
            "COMPASS_TENDER_XLSX",
            str(DATAROOM / "央企海外中标尽调" / "03_交付物"
                / "中东主权国家与主权基金在招标的扫描台账_2026-12-07.xlsx"),
        ),
        "as_of": "2026-12-07",
        "captured_at": "2026-12-15",
        "confidence": "高/中（逐条标注）",
        "integration_mode": "bulk_xlsx",
    },
    "a_share_contacts": {
        "name": "全量池 A 股公司邮箱（6193 家）",
        "kind": "contact",
        "path": os.getenv(
            "COMPASS_EMAIL_MASTER_XLSX",
            str(DATAROOM / "央企海外中标尽调" / "出海企业邮箱台账" / "全量池_A股公司邮箱_20261208.xlsx"),
        ),
        "as_of": "2026-12-08",
        "captured_at": "2026-12-15",
        "confidence": "中",
        "integration_mode": "bulk_xlsx",
    },
    "outbound_email_ledger": {
        "name": "出海企业邮箱台账（已核验动态）",
        "kind": "contact_signal",
        "path": os.getenv(
            "COMPASS_EMAIL_OVERSEAS_XLSX",
            str(DATAROOM / "央企海外中标尽调" / "出海企业邮箱台账" / "出海企业邮箱台账.xlsx"),
        ),
        "as_of": "2026-12-08",
        "captured_at": "2026-12-15",
        "confidence": "高",
        "integration_mode": "bulk_xlsx",
    },
    "chamber_ledger": {
        "name": "商会邮箱台账（国内 + 中东）",
        "kind": "contact_channel",
        "path": os.getenv(
            "COMPASS_CHAMBER_XLSX",
            str(DATAROOM / "央企海外中标尽调" / "商会邮箱台账" / "商会邮箱台账.xlsx"),
        ),
        "as_of": "2026-12-08",
        "captured_at": "2026-12-15",
        "confidence": "高",
        "integration_mode": "bulk_xlsx",
    },
    "existing_entities": {
        "name": "已有企业画像与项目证据（15 个集团 / 44 个项目）",
        "kind": "derived",
        "path": str(PRODUCT_DATA / "entities.json"),
        "as_of": "2026-11-29",
        "captured_at": "2026-12-15",
        "confidence": "高/中/低（逐条）",
        "integration_mode": "derived_json",
    },
    "existing_channels": {
        "name": "中东炼糖厂在华采购渠道台账（171 条）",
        "kind": "derived",
        "path": str(PRODUCT_DATA / "channels.json"),
        "as_of": "2026-12-07",
        "captured_at": "2026-12-15",
        "confidence": "已核验/部分核验/未核验",
        "integration_mode": "derived_json",
    },
    "gulf_sourcing": {
        "name": "gulf-sourcing-agent 候选供给池",
        "kind": "tool",
        "path": os.getenv(
            "COMPASS_GULF_DB",
            str(DATAROOM / "gulf-sourcing-agent" / ".repo-gulf-sourcing-agent" / "data" / "gulf_sourcing.sqlite3"),
        ),
        "as_of": "2026-12-11",
        "captured_at": "2026-12-15",
        "confidence": "候选池，逐条核验状态",
        "integration_mode": "tool_db",
    },
    "qrg_governance": {
        "name": "quant-research-governance 数据集登记与数据湖",
        "kind": "research",
        "path": os.getenv(
            "COMPASS_QRG_DATASETS",
            str(FUTURE / "量化研究" / "数据源" / "lake" / "datasets.json"),
        ),
        "as_of": "2026-12-08",
        "captured_at": "2026-12-15",
        "confidence": "治理登记（口径另见 spec）",
        "integration_mode": "research_registry",
    },
    "valuesight": {
        "name": "ValueSight V5.4.6 提示词体系与样例结论卡",
        "kind": "research",
        "path": os.getenv("COMPASS_VALUESIGHT", str(FUTURE / "ValueSight提示词体系")),
        "as_of": "2026-12-06",
        "captured_at": "2026-12-15",
        "confidence": "样例演示数据",
        "integration_mode": "prompt_registry",
    },
    "browser_tool": {
        "name": "dsh-browser-tool 浏览器采集通道",
        "kind": "tool",
        "path": os.getenv(
            "COMPASS_BROWSER_TOOL",
            str(FUTURE / "浏览器操作工具" / "dsh-browser-tool"),
        ),
        "as_of": "2026-12-15",
        "captured_at": "2026-12-15",
        "confidence": "运行时能力（非离线数据）",
        "integration_mode": "capability_registry",
    },
}

FX_TO_USD = {
    "USD": 1.0,
    "CNY": float(os.getenv("COMPASS_FX_CNY", "7.10")),
    "SGD": float(os.getenv("COMPASS_FX_SGD", "1.35")),
    "HKD": float(os.getenv("COMPASS_FX_HKD", "7.80")),
    "EUR": float(os.getenv("COMPASS_FX_EUR", "0.92")),
    "GBP": float(os.getenv("COMPASS_FX_GBP", "0.79")),
    "THB": float(os.getenv("COMPASS_FX_THB", "34.5")),
    "BRL": float(os.getenv("COMPASS_FX_BRL", "5.40")),
    "JPY": float(os.getenv("COMPASS_FX_JPY", "155.0")),
}

PRODUCT_LINES = [
    ("settlement", "跨境结算与账户", "transaction", "跨境收付、多币种账户、全球账户体系"),
    ("fx", "外汇避险", "markets", "远期结售汇、期权、汇率风险管理"),
    ("trade_finance", "贸易融资", "trade", "信用证、福费廷、保理、买方信贷"),
    ("cash_mgmt", "现金管理", "transaction", "多国资金归集、流动性管理、支付工厂"),
    ("ma_project", "并购和项目融资", "financing", "项目贷、银团、出口信贷、跨境并购"),
    ("guarantee", "保函（前置需求）", "trade", "投标/履约/预付款保函，不占六条产品线，但常是 EPC 第一道门槛"),
]
