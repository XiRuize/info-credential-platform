-- 08 链路数据域：跨境物流—贸易—资金—合规（v4.4）
-- 来源：数据扩展智能体 A 交付（IMF PortWatch / UN Comtrade / World Bank / SAFE / 中国货币网 / NY Fed / 上航交所 / 部委政策）
-- 口径：每个 dataset 一张表；evidence_id 指向 06_evidence（事件型逐行证据；宏观/物流时间序列按「序列摘要」证据）
PRAGMA journal_mode=WAL;

-- 1. 港口主数据（IMF PortWatch，2,071 港）
CREATE TABLE IF NOT EXISTS port_master (
  portid       TEXT PRIMARY KEY,             -- PortWatch portid（主键，不用港口名）
  portname     TEXT,
  fullname     TEXT,
  country      TEXT,
  iso3         TEXT,
  continent    TEXT,
  locode       TEXT,                         -- UN/LOCODE（覆盖率约 71%）
  lat          REAL,
  lon          REAL,
  vessel_total INTEGER,
  vessel_container INTEGER,
  vessel_dry_bulk INTEGER,
  vessel_general_cargo INTEGER,
  vessel_roro  INTEGER,
  vessel_tanker INTEGER,
  industry_top1 TEXT, industry_top2 TEXT, industry_top3 TEXT,
  share_country_maritime_import REAL,
  share_country_maritime_export REAL,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_port_iso3 ON port_master(iso3);
CREATE INDEX IF NOT EXISTS idx_port_locode ON port_master(locode);

-- 2. 海上卡口日度通行（IMF PortWatch，28 个卡口 × 日）
CREATE TABLE IF NOT EXISTS chokepoint_daily (
  chokepoint_id TEXT NOT NULL,
  chokepoint   TEXT,
  date         TEXT NOT NULL,                -- YYYY-MM-DD
  n_container  INTEGER, n_dry_bulk INTEGER, n_general_cargo INTEGER,
  n_roro       INTEGER, n_tanker INTEGER, n_cargo INTEGER, n_total INTEGER,
  capacity_container INTEGER, capacity_dry_bulk INTEGER, capacity_general_cargo INTEGER,
  capacity_roro INTEGER, capacity_tanker INTEGER, capacity_cargo INTEGER, capacity INTEGER,
  evidence_id  TEXT,
  PRIMARY KEY (chokepoint_id, date)
);
CREATE INDEX IF NOT EXISTS idx_chk_date ON chokepoint_daily(date);

-- 3. 分航线运价指数（上航交所 SCFI/CCFI，周度快照）
CREATE TABLE IF NOT EXISTS freight_index (
  index_type   TEXT NOT NULL,                -- CCFI / SCFI
  section      TEXT NOT NULL,                -- 分航线 / 综合指数
  route        TEXT NOT NULL,
  period       TEXT NOT NULL,                -- 周度日期 YYYY-MM-DD
  point_type   TEXT NOT NULL,                -- prev 上期 / curr 本期
  value        REAL,
  unit         TEXT,
  weight_pct   REAL,
  change       REAL,
  evidence_id  TEXT,
  PRIMARY KEY (index_type, section, route, period, point_type)
);
CREATE INDEX IF NOT EXISTS idx_freight_route ON freight_index(route, period);

-- 4. 人民币资金成本（SHIBOR 8 期限 + LPR 1Y/5Y，日/月度）
CREATE TABLE IF NOT EXISTS funding_rate (
  series       TEXT NOT NULL,                -- SHIBOR / LPR
  tenor        TEXT NOT NULL,                -- ON/1W/…/1Y；1Y/5Y
  date         TEXT NOT NULL,
  rate_pct     REAL,
  frequency    TEXT,
  quote_type   TEXT,                         -- 报价利率 / 贷款定价基准
  evidence_id  TEXT,
  PRIMARY KEY (series, tenor, date)
);
CREATE INDEX IF NOT EXISTS idx_funding_date ON funding_rate(date);

-- 5. 美元无风险利率（NY Fed SOFR / EFFR，日频）
CREATE TABLE IF NOT EXISTS usd_rate (
  series       TEXT NOT NULL,                -- SOFR / EFFR
  date         TEXT NOT NULL,
  rate_pct     REAL,
  p1 REAL, p25 REAL, p75 REAL, p99 REAL,
  volume_bn_usd REAL,
  target_from  REAL, target_to REAL,
  evidence_id  TEXT,
  PRIMARY KEY (series, date)
);

-- 6. 人民币汇率中间价（SAFE，25 币种 × 日频）
CREATE TABLE IF NOT EXISTS fx_parity (
  date         TEXT NOT NULL,
  currency     TEXT NOT NULL,                -- 美元 / 欧元 / …
  year         INTEGER, month INTEGER,
  quote_per_100 REAL,                        -- 每 100 外币的人民币报价
  cny_per_unit REAL,                         -- 折算为 1 外币 = x 人民币
  quote_unit   TEXT,
  evidence_id  TEXT,
  PRIMARY KEY (date, currency)
);
CREATE INDEX IF NOT EXISTS idx_fx_currency ON fx_parity(currency, date);

-- 7. 大宗商品月度价格（World Bank Pink Sheet，71 商品/等级）
CREATE TABLE IF NOT EXISTS commodity_price (
  commodity    TEXT NOT NULL,
  period       TEXT NOT NULL,                -- YYYY-M01…（如 1960M01）
  year         INTEGER, month INTEGER,
  value        REAL,
  unit         TEXT,
  currency     TEXT,
  price_basis  TEXT,                         -- nominal
  evidence_id  TEXT,
  PRIMARY KEY (commodity, period)
);
CREATE INDEX IF NOT EXISTS idx_cprice_period ON commodity_price(period);

-- 8. 大宗商品口径映射（HS6 ↔ 基准价系列 ↔ 单位换算 ↔ 等级对）
CREATE TABLE IF NOT EXISTS commodity_param_map (
  commodity_key TEXT PRIMARY KEY,
  name_zh      TEXT, name_en TEXT,
  hs6          TEXT,                         -- JSON 数组
  pink_sheet_series TEXT,
  series_unit  TEXT,
  quote_basis  TEXT,
  unit_conversion TEXT,
  grade_pairs  TEXT,                         -- JSON
  tradable_gaps TEXT,
  is_manual    INTEGER,
  evidence_id  TEXT
);

-- 9. 商品贸易流（UN Comtrade，13 个 HS6 × 中国年度/月度 + 伙伴）
CREATE TABLE IF NOT EXISTS commodity_trade_flow (
  reporter_code INTEGER NOT NULL,
  partner_code  INTEGER NOT NULL,
  hs6           TEXT NOT NULL,
  flow          TEXT NOT NULL,               -- M 进口 / X 出口
  freq          TEXT NOT NULL,               -- A 年度 / M 月度
  period        TEXT NOT NULL,
  reporter      TEXT, partner TEXT,
  hs_desc       TEXT, commodity_zh TEXT, flow_desc TEXT,
  value_usd     REAL, net_wgt_kg REAL, qty REAL, qty_unit TEXT,
  unit_value_usd_t REAL, cif_usd REAL, fob_usd REAL,
  evidence_id   TEXT,
  PRIMARY KEY (reporter_code, partner_code, hs6, flow, freq, period)
);
CREATE INDEX IF NOT EXISTS idx_ctf_hs6 ON commodity_trade_flow(hs6, period);

-- 10. 物流绩效指数（World Bank LPI 2022，6 维度）
CREATE TABLE IF NOT EXISTS lpi_score (
  country_iso3  TEXT NOT NULL,
  year          TEXT NOT NULL,
  indicator_code TEXT NOT NULL,
  country       TEXT,
  indicator     TEXT,
  score         REAL,
  scale         TEXT,
  evidence_id   TEXT,
  PRIMARY KEY (country_iso3, year, indicator_code)
);

-- 11. 政策与合规条文库（财政部关税司/商务部/税务总局/财政部会计司）
CREATE TABLE IF NOT EXISTS policy_doc (
  record_id     TEXT PRIMARY KEY,
  source        TEXT, source_name TEXT,
  category      TEXT,                        -- 关税 / 贸易救济 / 税收 / 会计 …
  issuer        TEXT,
  doc_no        TEXT,
  title         TEXT,
  pub_date      TEXT,
  effective_date TEXT,
  url           TEXT,
  keywords      TEXT,                        -- JSON
  excerpt       TEXT,
  detail_sha256 TEXT,
  evidence_id   TEXT
);
CREATE INDEX IF NOT EXISTS idx_policy_cat ON policy_doc(category, pub_date);

-- 12. 政策合规状态机（10 个品类：当前状态 / 触发 / 窗口 / 动作 / 突变信号）
CREATE TABLE IF NOT EXISTS policy_state (
  policy_key    TEXT PRIMARY KEY,
  name          TEXT,
  regulator     TEXT,
  scope_hs6     TEXT,                        -- JSON
  scope_commodity TEXT,                      -- JSON
  state_ladder  TEXT,                        -- JSON
  current_code  TEXT,
  current_state TEXT,                        -- JSON
  triggers      TEXT,                        -- JSON
  next_state    TEXT,                        -- JSON
  window        TEXT,                        -- JSON
  compliance_actions TEXT,                   -- JSON
  mutation_signals TEXT,                     -- JSON
  handoff       TEXT,                        -- JSON
  evidence      TEXT,                        -- JSON
  is_manual     INTEGER,
  evidence_id   TEXT
);

CREATE TABLE IF NOT EXISTS chain_meta (key TEXT PRIMARY KEY, value TEXT);
