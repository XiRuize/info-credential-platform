-- 02 境外注册与 ODI 库
-- 口径：来源=上市公司公告标题/正文可提取的事实；国别仅在公告明确时填写，否则「未披露」。
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS overseas_entity (
  oe_id           TEXT PRIMARY KEY,
  company_id      TEXT,
  parent_name     TEXT,                      -- 境内投资主体
  name            TEXT NOT NULL,             -- 境外企业（中文名）
  name_en         TEXT,
  host_country    TEXT,
  host_region     TEXT,
  entity_type     TEXT,                      -- 子公司/分公司/代表处/合资/项目公司
  ownership_text  TEXT,                      -- 持股比例原文
  reg_capital_text TEXT,
  established_date TEXT,
  business        TEXT,
  status          TEXT,                      -- 筹划/设立/运营/终止/未披露
  confidence      TEXT,
  announce_date   TEXT,
  source_url      TEXT,
  evidence_id     TEXT
);
CREATE INDEX IF NOT EXISTS idx_oe_company ON overseas_entity(company_id);
CREATE INDEX IF NOT EXISTS idx_oe_country ON overseas_entity(host_country);

CREATE TABLE IF NOT EXISTS odi_event (
  event_id      TEXT PRIMARY KEY,
  company_id    TEXT,
  company_name  TEXT,
  event_type    TEXT,                        -- 设立/增资/收购/备案/终止/其他
  host_country  TEXT,
  amount_text   TEXT,
  currency      TEXT,
  amount_usd_low  REAL,                      -- 百万美元
  amount_usd_high REAL,
  is_estimate   INTEGER DEFAULT 0,
  announce_date TEXT,
  stage         TEXT,                        -- 筹备/落地/运营
  title         TEXT,
  source_url    TEXT,
  evidence_id   TEXT,
  amount_kind   TEXT,                        -- 金额口径（合同金额/投资总额/出资额…）
  basis         TEXT,                        -- title=标题口径 / pdf=正文口径
  doc_evidence_id TEXT                       -- 正文证据（条款级）
);
CREATE INDEX IF NOT EXISTS idx_odi_company ON odi_event(company_id);
CREATE INDEX IF NOT EXISTS idx_odi_country ON odi_event(host_country);
CREATE INDEX IF NOT EXISTS idx_odi_date ON odi_event(announce_date);

CREATE TABLE IF NOT EXISTS country_exposure (
  company_id   TEXT NOT NULL,
  host_country TEXT NOT NULL,
  entity_count INTEGER,
  event_count  INTEGER,
  first_date   TEXT,
  last_date    TEXT,
  score        REAL,
  PRIMARY KEY (company_id, host_country)
);

CREATE TABLE IF NOT EXISTS odi_meta (
  key TEXT PRIMARY KEY, value TEXT
);