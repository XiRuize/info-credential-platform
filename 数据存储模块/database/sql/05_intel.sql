-- 05 情报库：阶段推断 + 统一事件 + 跨境金融需求
-- 规则全部可复算：每条 need_score 必须带 basis 与 evidence_id。
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS product_line (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT,
  description TEXT, sort_order INTEGER
);

CREATE TABLE IF NOT EXISTS stage_rule (
  rule_id     TEXT PRIMARY KEY,
  stage       TEXT NOT NULL,                 -- S0-S4
  stage_label TEXT,
  signal_type TEXT,                           -- ann/odi/patent/tender/award/any
  category    TEXT,
  weight      REAL,
  note        TEXT
);

CREATE TABLE IF NOT EXISTS company_stage (
  company_id   TEXT PRIMARY KEY,
  name         TEXT,
  stage        TEXT,
  stage_label  TEXT,
  score        REAL,
  signal_count INTEGER,
  odi_count    INTEGER,
  patent_count INTEGER,
  countries    TEXT,
  latest_event TEXT,
  drivers_json TEXT,
  as_of        TEXT
);
CREATE INDEX IF NOT EXISTS idx_stage_stage ON company_stage(stage);

CREATE TABLE IF NOT EXISTS signal_event (
  event_id      TEXT PRIMARY KEY,
  company_id    TEXT,
  company_name  TEXT,
  event_type    TEXT,                        -- announcement/odi/patent/tender/award
  event_subtype TEXT,
  title         TEXT,
  event_date    TEXT,
  host_country  TEXT,
  stage         TEXT,
  amount_usd_low  REAL,
  amount_usd_high REAL,
  source_url    TEXT,
  evidence_id   TEXT
);
CREATE INDEX IF NOT EXISTS idx_ev_company ON signal_event(company_id);
CREATE INDEX IF NOT EXISTS idx_ev_type ON signal_event(event_type);
CREATE INDEX IF NOT EXISTS idx_ev_date ON signal_event(event_date);

CREATE TABLE IF NOT EXISTS need_score (
  company_id   TEXT NOT NULL,
  product_line TEXT NOT NULL,
  label        TEXT,
  strength     REAL,                         -- 0-100
  est_low_usd  REAL,                         -- 百万美元
  est_high_usd REAL,
  basis        TEXT NOT NULL,
  is_estimate  INTEGER DEFAULT 1,
  confidence   TEXT,
  evidence_id  TEXT,
  PRIMARY KEY (company_id, product_line)
);
CREATE INDEX IF NOT EXISTS idx_need_line ON need_score(product_line);

CREATE TABLE IF NOT EXISTS entity_profile (
  company_id   TEXT PRIMARY KEY,
  name         TEXT,
  heat         REAL,
  stage        TEXT,
  countries    TEXT,
  signal_count INTEGER,
  need_total_low  REAL,
  need_total_high REAL,
  updated_at   TEXT
);

CREATE TABLE IF NOT EXISTS intel_meta (
  key TEXT PRIMARY KEY, value TEXT
);

-- 境外收入刻度：最新报告期境外收入占比，用于把「出海进度」量化
CREATE TABLE IF NOT EXISTS overseas_revenue (
  company_id      TEXT NOT NULL,
  period          TEXT NOT NULL,              -- 最新可得报告期
  overseas_income REAL,                       -- 境外收入（元）
  overseas_ratio  REAL,                       -- 境外收入占比 0-1
  total_income    REAL,
  top_regions     TEXT,                       -- 境外主要地区，按收入降序，逗号分隔
  region_count    INTEGER,
  band            TEXT,                       -- 无/试水<5%/成长5-20%/深度>20%
  quality         TEXT,                       -- ok / 仅单行披露（占比待核）
  evidence_id     TEXT,
  PRIMARY KEY (company_id)
);