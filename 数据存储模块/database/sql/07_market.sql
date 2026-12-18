-- 07 市场与渠道库（存量资产：富豪映射、商会、渠道、供应商、研究登记）
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS wealth_people (
  person_id TEXT PRIMARY KEY, name_cn TEXT, name_en TEXT, country TEXT,
  region_group TEXT, company TEXT, industry TEXT, generation TEXT,
  wealth_2025_bn REAL, rank_2025 TEXT, trajectory TEXT, source TEXT,
  is_china_related INTEGER DEFAULT 0, is_current INTEGER DEFAULT 1,
  is_legacy_only INTEGER DEFAULT 0, duplicate_name INTEGER DEFAULT 0, evidence_id TEXT
);
CREATE TABLE IF NOT EXISTS wealth_periods (
  person_id TEXT NOT NULL, period TEXT NOT NULL, period_role TEXT,
  wealth_start_bn REAL, rank_start TEXT, wealth_end_bn REAL, rank_end TEXT,
  trajectory TEXT, where_next TEXT, source TEXT, evidence_id TEXT,
  PRIMARY KEY (person_id, period, period_role)
);
CREATE TABLE IF NOT EXISTS chambers (
  chamber_id TEXT PRIMARY KEY, region TEXT, name TEXT, chamber_type TEXT,
  dept_function TEXT, email TEXT, contact_person TEXT, phone TEXT, website TEXT,
  source TEXT, source_url TEXT, collected_at TEXT, confidence TEXT, notes TEXT,
  scope TEXT, evidence_id TEXT
);
CREATE TABLE IF NOT EXISTS channels (
  channel_id TEXT PRIMARY KEY, name TEXT, line TEXT, group_name TEXT, category TEXT,
  detail TEXT, scale TEXT, qualification TEXT, overseas TEXT, finance TEXT,
  contact TEXT, sources_json TEXT, verification TEXT, role TEXT, reason TEXT,
  notes TEXT, evidence_id TEXT
);
CREATE TABLE IF NOT EXISTS gulf_suppliers (
  supplier_id TEXT PRIMARY KEY, name TEXT, name_en TEXT, country TEXT, category TEXT,
  hs_code_cn10 TEXT, hs_code_sa12 TEXT, source_kind TEXT, source_url TEXT,
  verification_state TEXT, is_aeo TEXT, notes TEXT, fetched_at TEXT, evidence_id TEXT
);
CREATE TABLE IF NOT EXISTS contacts (
  contact_id TEXT PRIMARY KEY, entity_id TEXT, company_name TEXT, person_name TEXT,
  email TEXT, email_type TEXT, role TEXT, source TEXT, source_url TEXT,
  confidence TEXT, collected_at TEXT, phone TEXT, website TEXT, notes TEXT, evidence_id TEXT
);
CREATE TABLE IF NOT EXISTS research_datasets (
  dataset_id TEXT PRIMARY KEY, path TEXT, format TEXT, kind TEXT, frequency TEXT,
  status TEXT, status_reason TEXT, coverage_start TEXT, coverage_end TEXT,
  note TEXT, source_id TEXT, caliber_json TEXT, gaps_count INTEGER, consumers_count INTEGER
);
CREATE TABLE IF NOT EXISTS research_sources (
  source_id TEXT PRIMARY KEY, name TEXT, source_type TEXT, tier TEXT, status TEXT,
  status_reason TEXT, coverage TEXT, upstream TEXT
);
CREATE TABLE IF NOT EXISTS research_runs (
  run_id TEXT PRIMARY KEY, title TEXT, family TEXT, created_at TEXT, mode TEXT,
  verdict_code TEXT, verdict_note TEXT, schema_name TEXT, path TEXT
);
CREATE TABLE IF NOT EXISTS analysis_artifacts (
  artifact_id TEXT PRIMARY KEY, tool_id TEXT, label TEXT, target TEXT, period TEXT,
  verdict TEXT, confidence TEXT, sources_count INTEGER, path TEXT, card_json TEXT
);
CREATE TABLE IF NOT EXISTS tool_capabilities (
  tool_id TEXT PRIMARY KEY, name TEXT, provider TEXT, category TEXT, status TEXT,
  mode TEXT, version TEXT, source_path TEXT, stats_json TEXT,
  capabilities_json TEXT, last_synced TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS market_meta (key TEXT PRIMARY KEY, value TEXT);

-- 分地区跨境资金流（月度）：国家外汇管理局分地区表
-- 粒度：dataset × 月份 × 地区 × 收支方向 × 项目；证据按「序列」落 06（一条序列 = 一个 region×section×item）
-- 口径：办理业务的银行所在地，不是企业注册地；金额单位亿美元
CREATE TABLE IF NOT EXISTS region_flow_month (
  dataset_id  TEXT NOT NULL,
  period      TEXT NOT NULL,               -- YYYY-MM；年度累计为 YYYY-CUM
  region      TEXT NOT NULL,               -- 归一后的地区名（如 北京）
  region_raw  TEXT,                        -- 源表原文（如 北京市）
  section     TEXT NOT NULL,               -- 收入 / 支出 / 收支差额 / 结汇 / 售汇 / 差额
  item        TEXT NOT NULL,               -- 项目（如 1.经常账户）
  value       REAL,                        -- 单位见 unit
  unit        TEXT,
  evidence_id TEXT,
  PRIMARY KEY (dataset_id, period, region, section, item)
);
CREATE INDEX IF NOT EXISTS idx_rfm_region ON region_flow_month(region, period);
CREATE INDEX IF NOT EXISTS idx_rfm_item ON region_flow_month(dataset_id, item);

-- ============================================================================
-- 外部复用层（gulf-sourcing-agent 同步，2026-12-17 接入）
-- 数据由 scripts/gulf_sourcing_sync.py 落到 platform/raw/<dataset_id>/records.jsonl，
-- 再由 compass/warehouse/build.py::load_gulf_reuse() 写本库并生成 06 证据行。
-- 口径：只搬运公开/内部授权原始字段，不补造；每条记录指向一条 06 证据。
-- ============================================================================

-- UN 安理会综合制裁名单名称库（一条当事人/别名一行；用途：名称归一后精确筛查）
CREATE TABLE IF NOT EXISTS sanctions_name (
  source           TEXT NOT NULL,
  dataid           TEXT NOT NULL,
  name             TEXT NOT NULL,
  name_norm        TEXT,
  entity_type      TEXT,      -- individual | entity
  list_type        TEXT,      -- DRC / IRQ / Taliban 等名单分组
  reference_number TEXT,
  listed_on        TEXT,
  is_alias         INTEGER NOT NULL DEFAULT 0,
  fetched_at       TEXT,
  evidence_id      TEXT,
  PRIMARY KEY (source, dataid, name_norm)
);
CREATE INDEX IF NOT EXISTS idx_sanctions_norm ON sanctions_name(name_norm);

-- UN Comtrade 贸易流量（国别 × HS6 × 年份 × 伙伴 × 流向；当前为沙特进口 2020-2024）
CREATE TABLE IF NOT EXISTS trade_flow (
  year          INTEGER NOT NULL,
  reporter_code INTEGER NOT NULL,
  hs6           TEXT NOT NULL,
  partner_code  INTEGER NOT NULL,
  flow          TEXT NOT NULL,        -- M=进口 X=出口
  partner_name  TEXT,
  net_wgt_kg    REAL,
  cif_value_usd REAL,
  source_url    TEXT,
  fetched_at    TEXT,
  evidence_id   TEXT,
  PRIMARY KEY (year, reporter_code, hs6, partner_code, flow)
);
CREATE INDEX IF NOT EXISTS idx_trade_flow_hs ON trade_flow(hs6);
CREATE INDEX IF NOT EXISTS idx_trade_flow_year ON trade_flow(year);

-- 中东招标台账·估算表（220 条，估算口径，必须保留 confidence/anchor_basis）
CREATE TABLE IF NOT EXISTS tender_estimate (
  id INTEGER PRIMARY KEY,
  platform TEXT, notice_no TEXT, title TEXT, owner TEXT, base_category TEXT,
  currency TEXT, scale_desc TEXT,
  cost_min_m REAL, cost_max_m REAL, budget_min_m REAL, budget_max_m REAL,
  price_min_m REAL, price_max_m REAL,
  margin_min_pct REAL, margin_max_pct REAL,
  profit_min_m REAL, profit_max_m REAL,
  anchor_basis TEXT, confidence TEXT,
  source_file TEXT, sheet_name TEXT, source_row INTEGER, record_key TEXT,
  ingested_at TEXT, evidence_id TEXT
);

-- 估算基准与锚点（76 条）
CREATE TABLE IF NOT EXISTS estimate_anchor (
  id INTEGER PRIMARY KEY,
  category_code TEXT, platform TEXT, category_name TEXT, feature TEXT, scale_ref TEXT,
  cost_min_m REAL, cost_max_m REAL, currency TEXT,
  margin_min_pct REAL, margin_max_pct REAL,
  anchor_source TEXT, confidence TEXT,
  source_file TEXT, sheet_name TEXT, source_row INTEGER, record_key TEXT,
  ingested_at TEXT, evidence_id TEXT
);

-- 中东主权基金采购通道（96 条）
CREATE TABLE IF NOT EXISTS sovereign_channel (
  id INTEGER PRIMARY KEY,
  platform_fund TEXT, country TEXT, channel TEXT, entry_url TEXT, threshold TEXT,
  confidence TEXT, source TEXT,
  source_file TEXT, sheet_name TEXT, source_row INTEGER, record_key TEXT,
  ingested_at TEXT, evidence_id TEXT
);

-- 招标信源门户台账（257 条）
CREATE TABLE IF NOT EXISTS source_portal (
  id INTEGER PRIMARY KEY,
  country TEXT, platform TEXT, url TEXT, verify_method TEXT,
  local_reachability TEXT, status TEXT, notes TEXT,
  source_file TEXT, sheet_name TEXT, source_row INTEGER, record_key TEXT,
  ingested_at TEXT, evidence_id TEXT
);