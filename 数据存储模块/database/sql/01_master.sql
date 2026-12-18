-- 01 工商主体库（对标爱企查：主体 + 股东 + 主要人员 + 别名 + 标签 + 分地区收入）
-- 金额单位：注册资本为「万元」原币；收入为「元」；时间 ISO-8601；证据只追加。
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS company (
  company_id      TEXT PRIMARY KEY,          -- CN:000001.SZ
  secucode        TEXT UNIQUE,               -- 交易所代码
  credit_code     TEXT,                      -- 统一社会信用代码
  name            TEXT NOT NULL,
  name_en         TEXT,
  former_names    TEXT,                      -- 曾用名，顿号分隔
  legal_person    TEXT,
  chairman        TEXT,
  president       TEXT,
  secretary       TEXT,                      -- 董秘
  independent_dir TEXT,
  reg_capital_wan REAL,                      -- 注册资本（万元）
  currency        TEXT,
  found_date      TEXT,
  listing_date    TEXT,
  company_status  TEXT,                      -- 存续/上市/其他（口径见 docs/数据字典）
  entity_type     TEXT,                      -- 股份有限公司(上市) 等
  board           TEXT,                      -- 沪市主板/科创板/北交所...
  market          TEXT,                      -- 上交所/深交所/北交所
  industry_l1     TEXT,
  industry_l2     TEXT,
  industry_l3     TEXT,
  csrc_industry   TEXT,
  province        TEXT,
  city            TEXT,
  reg_address     TEXT,
  office_address  TEXT,
  postcode        TEXT,
  website         TEXT,
  email           TEXT,
  phone           TEXT,
  fax             TEXT,
  employees       INTEGER,
  business_scope  TEXT,
  main_business   TEXT,
  actual_controller TEXT,
  legal_firm      TEXT,
  audit_firm      TEXT,
  profile         TEXT,
  is_listed       INTEGER DEFAULT 1,
  field_coverage  REAL,                      -- 关键字段完备度 0-1
  source_dataset  TEXT,
  evidence_id     TEXT,
  updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_company_name ON company(name);
CREATE INDEX IF NOT EXISTS idx_company_prov ON company(province);
CREATE INDEX IF NOT EXISTS idx_company_ind ON company(industry_l2);

CREATE TABLE IF NOT EXISTS company_shareholder (
  company_id   TEXT NOT NULL,
  rank         INTEGER,
  holder_name  TEXT NOT NULL,
  holder_code  TEXT,
  holder_type  TEXT,                         -- org / person
  ratio        REAL,                         -- 持股比例 %
  hold_num     REAL,                         -- 持股数（股）
  shares_type  TEXT,
  end_date     TEXT,
  evidence_id  TEXT,
  PRIMARY KEY (company_id, rank, end_date)
);
CREATE INDEX IF NOT EXISTS idx_sh_name ON company_shareholder(holder_name);

CREATE TABLE IF NOT EXISTS company_executive (
  company_id  TEXT NOT NULL,
  name        TEXT NOT NULL,
  role        TEXT NOT NULL,                 -- 法定代表人/董事长/总经理/董秘/独董
  source      TEXT,
  evidence_id TEXT,
  PRIMARY KEY (company_id, name, role)
);

CREATE TABLE IF NOT EXISTS company_alias (
  company_id TEXT NOT NULL,
  alias      TEXT NOT NULL,
  alias_type TEXT,                           -- 曾用名/简称/英文名
  PRIMARY KEY (company_id, alias, alias_type)
);

CREATE TABLE IF NOT EXISTS company_tag (
  company_id  TEXT NOT NULL,
  tag         TEXT NOT NULL,                 -- 出海/中东/EPC/新能源...
  score       REAL,
  basis       TEXT,
  evidence_id TEXT,
  PRIMARY KEY (company_id, tag)
);

CREATE TABLE IF NOT EXISTS industry_dim (
  industry_l1 TEXT, industry_l2 TEXT, industry_l3 TEXT,
  company_count INTEGER
);

CREATE TABLE IF NOT EXISTS region_dim (
  province TEXT PRIMARY KEY, region TEXT, company_count INTEGER
);

CREATE TABLE IF NOT EXISTS master_meta (
  key TEXT PRIMARY KEY, value TEXT
);

-- 分地区收入（主营构成按地区，定期报告口径）：把「出海」从叙事变成刻度
CREATE TABLE IF NOT EXISTS company_region_revenue (
  company_id   TEXT NOT NULL,
  period       TEXT NOT NULL,               -- 报告期 YYYY-MM-DD
  item_name    TEXT NOT NULL,               -- 披露原文地区名
  region_code  TEXT,                        -- 归一代码 CN/HK/US/EU/ASIA/AF/OC/ME/OVERSEAS...
  is_foreign   INTEGER,                     -- 1 境外 / 0 境内 / NULL 无法判定
  income       REAL,                         -- 收入（元，原币）
  cost         REAL,
  profit       REAL,
  ratio        REAL,                        -- 占比 0-1
  evidence_id  TEXT,
  PRIMARY KEY (company_id, period, item_name)
);
CREATE INDEX IF NOT EXISTS idx_creg_period ON company_region_revenue(period);
CREATE INDEX IF NOT EXISTS idx_creg_foreign ON company_region_revenue(is_foreign);

-- 法人识别编码（LEI，GLEIF 官方登记库，CC0）：跨境金融的准入型标识
-- 口径：registered_as = 统一社会信用代码，可与 company.credit_code 精确 join；
--       registration_status = ISSUED 才是「有效在用」，LAPSED 只算「曾有过跨境动作」。
CREATE TABLE IF NOT EXISTS company_lei (
  company_id   TEXT NOT NULL,
  lei          TEXT PRIMARY KEY,              -- 20 位法人识别编码
  legal_name_zh TEXT,
  legal_name_en TEXT,
  registered_as TEXT,                         -- 注册机构登记号（= 统一社会信用代码）
  jurisdiction TEXT,
  legal_form   TEXT,
  entity_status TEXT,
  entity_created TEXT,
  registration_status TEXT,                   -- ISSUED / LAPSED / DUPLICATE
  registration_last_update TEXT,
  legal_city   TEXT,
  legal_country TEXT,
  hq_city      TEXT,
  hq_country   TEXT,
  as_of        TEXT,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_lei_company ON company_lei(company_id);
CREATE INDEX IF NOT EXISTS idx_lei_status ON company_lei(registration_status);