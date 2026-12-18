-- 出海罗盘 2.0 · SQLite schema
-- 说明：SQLite 用于本地可复现 demo；生产环境的等价物为 PostgreSQL。
-- 金额统一使用「百万美元」；时间统一 ISO-8601；证据只追加、不改写。

PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS datasets (
  dataset_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT,
  path TEXT,
  sheet TEXT,
  rows INTEGER DEFAULT 0,
  fields_json TEXT,
  captured_at TEXT,
  as_of TEXT,
  sha256 TEXT,
  confidence TEXT,
  integration_mode TEXT,
  evidence_digest TEXT,
  audit_event_id TEXT,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS evidence (
  evidence_id TEXT PRIMARY KEY,
  dataset_id TEXT NOT NULL,
  source_file TEXT,
  sheet TEXT,
  row_no INTEGER,
  url TEXT,
  captured_at TEXT,
  excerpt TEXT,
  raw_json TEXT,
  content_sha256 TEXT NOT NULL,
  reliability TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_dataset ON evidence(dataset_id);
CREATE INDEX IF NOT EXISTS idx_evidence_sha ON evidence(content_sha256);

CREATE TABLE IF NOT EXISTS entities (
  entity_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  name_en TEXT,
  entity_type TEXT,             -- group / listed / private
  ownership TEXT,
  country TEXT,
  industry TEXT,
  ticker TEXT,
  website TEXT,
  profile TEXT,
  stage TEXT,
  stage_label TEXT,
  heat REAL DEFAULT 0,
  is_target INTEGER DEFAULT 1,
  is_group INTEGER DEFAULT 0,
  source_dataset TEXT,
  evidence_id TEXT,
  meta_json TEXT,
  created_at TEXT NOT NULL,
  -- v3 additions
  source_grade TEXT,            -- 该主体最强证据的信源等级
  risk_level TEXT,              -- low / watch / high（来自司法与合规风险事件）
  risk_score INTEGER DEFAULT 0,
  first_seen TEXT,
  last_seen TEXT,
  signal_count INTEGER DEFAULT 0,
  country_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS signals (
  signal_id TEXT PRIMARY KEY,
  entity_id TEXT,
  entity_name TEXT,
  signal_type TEXT,             -- overseas_project / overseas_dynamic / overseas_award / overseas_invest / overseas_build / overseas_operate / overseas_risk
  title TEXT,
  summary TEXT,
  country TEXT,
  sector TEXT,
  stage TEXT,
  stage_label TEXT,
  event_date TEXT,
  detected_at TEXT,
  amount_text TEXT,
  amount_usd_low REAL,          -- 百万美元
  amount_usd_high REAL,
  is_estimate INTEGER DEFAULT 0,
  confidence TEXT,
  source TEXT,
  source_url TEXT,
  evidence_id TEXT,
  raw_json TEXT,
  -- v3 additions
  action TEXT,                  -- award / contract / invest / ma / build / operate / finance / patent / risk
  action_label TEXT,
  matched TEXT,                 -- 命中的规则短语，用于解释"为什么打这个标"
  source_grade TEXT,            -- L1..L4
  is_hot INTEGER DEFAULT 0      -- 是否落在最近 HOT_DAYS 天内
);
CREATE INDEX IF NOT EXISTS idx_signals_entity ON signals(entity_id);
CREATE INDEX IF NOT EXISTS idx_signals_stage ON signals(stage);
CREATE INDEX IF NOT EXISTS idx_signals_date ON signals(event_date);
CREATE INDEX IF NOT EXISTS idx_signals_action ON signals(action);
CREATE INDEX IF NOT EXISTS idx_signals_country ON signals(country);

CREATE TABLE IF NOT EXISTS needs (
  entity_id TEXT NOT NULL,
  product_line TEXT NOT NULL,
  label TEXT,
  strength INTEGER,             -- 0-100
  est_low_usd REAL,             -- 百万美元
  est_high_usd REAL,
  basis TEXT,
  is_estimate INTEGER DEFAULT 1,
  confidence TEXT,
  evidence_id TEXT,
  PRIMARY KEY (entity_id, product_line)
);

CREATE TABLE IF NOT EXISTS product_lines (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT,
  description TEXT,
  sort_order INTEGER
);

CREATE TABLE IF NOT EXISTS tenders (
  tender_id TEXT PRIMARY KEY,
  country TEXT,
  tender_no TEXT,
  title TEXT,
  owner TEXT,
  category TEXT,
  category_group TEXT,
  status_raw TEXT,
  status_group TEXT,            -- active / awarded / closed / history / other
  due_date TEXT,
  publish_date TEXT,
  bid_bond TEXT,
  platform TEXT,
  confidence TEXT,
  source_url TEXT,
  is_active INTEGER DEFAULT 0,
  due_state TEXT,               -- open / expired / unknown
  importance REAL DEFAULT 0,
  raw_json TEXT,
  source_sheet TEXT,
  source_row INTEGER,
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_tenders_country ON tenders(country);
CREATE INDEX IF NOT EXISTS idx_tenders_status ON tenders(status_group);
CREATE INDEX IF NOT EXISTS idx_tenders_due ON tenders(due_date);
CREATE INDEX IF NOT EXISTS idx_tenders_cat ON tenders(category_group);

CREATE TABLE IF NOT EXISTS wealth_people (
  person_id TEXT PRIMARY KEY,
  name_cn TEXT,
  name_en TEXT,
  country TEXT,
  region_group TEXT,
  company TEXT,
  industry TEXT,
  generation TEXT,
  wealth_2025_bn REAL,
  rank_2025 TEXT,
  trajectory TEXT,
  source TEXT,
  is_china_related INTEGER DEFAULT 0,
  is_current INTEGER DEFAULT 1,
  is_legacy_only INTEGER DEFAULT 0,
  duplicate_name INTEGER DEFAULT 0,
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_wealth_country ON wealth_people(country);
CREATE INDEX IF NOT EXISTS idx_wealth_region ON wealth_people(region_group);

CREATE TABLE IF NOT EXISTS wealth_periods (
  person_id TEXT NOT NULL,
  period TEXT NOT NULL,
  period_role TEXT,             -- current / history
  wealth_start_bn REAL,
  rank_start TEXT,
  wealth_end_bn REAL,
  rank_end TEXT,
  trajectory TEXT,
  where_next TEXT,
  source TEXT,
  evidence_id TEXT,
  PRIMARY KEY (person_id, period, period_role)
);

CREATE TABLE IF NOT EXISTS a_share_companies (
  code TEXT PRIMARY KEY,
  abbr TEXT,
  full_name TEXT,
  board TEXT,
  industry TEXT,
  csrc_industry TEXT,
  province TEXT,
  secretary TEXT,
  secretary_rep TEXT,
  email TEXT,
  phone TEXT,
  website TEXT,
  office TEXT,
  confidence TEXT,
  source TEXT,
  collected TEXT,
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_ashare_name ON a_share_companies(abbr);

CREATE TABLE IF NOT EXISTS contacts (
  contact_id TEXT PRIMARY KEY,
  entity_id TEXT,
  company_name TEXT,
  person_name TEXT,
  email TEXT,
  email_type TEXT,
  role TEXT,
  source TEXT,
  source_url TEXT,
  confidence TEXT,
  collected_at TEXT,
  phone TEXT,
  website TEXT,
  notes TEXT,
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_contacts_entity ON contacts(entity_id);
CREATE INDEX IF NOT EXISTS idx_contacts_email ON contacts(email);

CREATE TABLE IF NOT EXISTS chambers (
  chamber_id TEXT PRIMARY KEY,
  region TEXT,
  name TEXT,
  chamber_type TEXT,
  dept_function TEXT,
  email TEXT,
  contact_person TEXT,
  phone TEXT,
  website TEXT,
  source TEXT,
  source_url TEXT,
  collected_at TEXT,
  confidence TEXT,
  notes TEXT,
  scope TEXT,                   -- domestic / middle_east
  evidence_id TEXT
);

CREATE TABLE IF NOT EXISTS channels (
  channel_id TEXT PRIMARY KEY,
  name TEXT,
  line TEXT,
  group_name TEXT,
  category TEXT,
  detail TEXT,
  scale TEXT,
  qualification TEXT,
  overseas TEXT,
  finance TEXT,
  contact TEXT,
  sources_json TEXT,
  verification TEXT,
  role TEXT,                    -- channel / excluded
  reason TEXT,
  notes TEXT,
  evidence_id TEXT
);

CREATE TABLE IF NOT EXISTS gulf_suppliers (
  supplier_id TEXT PRIMARY KEY,
  name TEXT,
  name_en TEXT,
  country TEXT,
  category TEXT,
  hs_code_cn10 TEXT,
  hs_code_sa12 TEXT,
  source_kind TEXT,
  source_url TEXT,
  verification_state TEXT,
  is_aeo TEXT,
  notes TEXT,
  fetched_at TEXT,
  evidence_id TEXT
);

CREATE TABLE IF NOT EXISTS tool_capabilities (
  tool_id TEXT PRIMARY KEY,
  name TEXT,
  provider TEXT,
  category TEXT,
  status TEXT,
  mode TEXT,
  version TEXT,
  source_path TEXT,
  stats_json TEXT,
  capabilities_json TEXT,
  last_synced TEXT,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS research_datasets (
  dataset_id TEXT PRIMARY KEY,
  path TEXT,
  format TEXT,
  kind TEXT,
  frequency TEXT,
  status TEXT,
  status_reason TEXT,
  coverage_start TEXT,
  coverage_end TEXT,
  note TEXT,
  source_id TEXT,
  caliber_json TEXT,
  gaps_count INTEGER,
  consumers_count INTEGER
);

CREATE TABLE IF NOT EXISTS research_sources (
  source_id TEXT PRIMARY KEY,
  name TEXT,
  source_type TEXT,
  tier TEXT,
  status TEXT,
  status_reason TEXT,
  coverage TEXT,
  upstream TEXT
);

CREATE TABLE IF NOT EXISTS research_runs (
  run_id TEXT PRIMARY KEY,
  title TEXT,
  family TEXT,
  created_at TEXT,
  mode TEXT,
  verdict_code TEXT,
  verdict_note TEXT,
  schema_name TEXT,
  path TEXT
);

CREATE TABLE IF NOT EXISTS analysis_artifacts (
  artifact_id TEXT PRIMARY KEY,
  tool_id TEXT,
  label TEXT,
  target TEXT,
  period TEXT,
  verdict TEXT,
  confidence TEXT,
  sources_count INTEGER,
  path TEXT,
  card_json TEXT
);

CREATE TABLE IF NOT EXISTS quarantine (
  quarantine_id TEXT PRIMARY KEY,
  dataset_id TEXT,
  source_sheet TEXT,
  source_row INTEGER,
  reason TEXT,
  raw_json TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS data_gaps (
  gap_id TEXT PRIMARY KEY,
  dataset_id TEXT,
  gap_type TEXT,
  detail TEXT,
  affected_rows INTEGER,
  action TEXT
);

CREATE TABLE IF NOT EXISTS audit_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT UNIQUE,
  occurred_at TEXT NOT NULL,
  actor TEXT,
  action TEXT,
  object_type TEXT,
  object_id TEXT,
  payload_json TEXT,
  prev_hash TEXT,
  payload_hash TEXT,
  chain_hash TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS build_runs (
  run_id TEXT PRIMARY KEY,
  started_at TEXT,
  finished_at TEXT,
  status TEXT,
  counts_json TEXT,
  manifest_json TEXT,
  db_sha256 TEXT
);

-- ===========================================================================
-- v3 数据中枢（Data Hub）：可插拔信源 + 一手公告流 + 派生主体/风险/进度
-- ===========================================================================

-- 信源注册表：每个源一个等级（L1-L4）、一种接入方式和一次真实探针结果
CREATE TABLE IF NOT EXISTS source_registry (
  source_id TEXT PRIMARY KEY,
  name TEXT,
  cls TEXT,                     -- announcement / tender / mdb / registry / judicial / patent / job / master / wealth / channel / discovery
  grade TEXT,                   -- L1 / L2 / L3 / L4
  grade_label TEXT,
  grade_score INTEGER,
  grade_reason TEXT,
  access TEXT,                  -- api / html / bulk / manual / blocked / derived
  endpoint TEXT,
  status TEXT,                  -- live / degraded / blocked / manual / bulk
  status_detail TEXT,
  freq TEXT,
  license TEXT,
  note TEXT,
  probe_http INTEGER DEFAULT 0,
  probe_ms INTEGER DEFAULT 0,
  probe_at TEXT,
  rows_seen INTEGER DEFAULT 0
);

-- 每次采集一批一行：请求数、字节、HTTP 分布、快照目录、截断情况
CREATE TABLE IF NOT EXISTS crawl_runs (
  run_id TEXT PRIMARY KEY,
  source_id TEXT,
  mode TEXT,
  window_start TEXT,
  window_end TEXT,
  started_at TEXT,
  finished_at TEXT,
  status TEXT,                  -- ok / partial / blocked / failed
  requests INTEGER DEFAULT 0,
  bytes INTEGER DEFAULT 0,
  rows INTEGER DEFAULT 0,
  new_rows INTEGER DEFAULT 0,
  http_codes TEXT,
  snapshots TEXT,
  errors TEXT,
  detail_json TEXT,
  evidence_id TEXT
);

-- 一手公告（标题级；PDF 链接保留，供二级深读）
CREATE TABLE IF NOT EXISTS announcements (
  ann_id TEXT PRIMARY KEY,
  source_id TEXT,
  market TEXT,                  -- 沪深A股 / 港股
  sec_code TEXT,
  sec_name TEXT,
  org_id TEXT,
  title TEXT,
  published_at TEXT,
  url TEXT,
  pdf_url TEXT,
  announcement_type TEXT,
  via TEXT,                     -- sweep / keyword:<词>
  action TEXT,
  action_label TEXT,
  matched TEXT,
  countries TEXT,               -- 逗号分隔的规范国别
  region TEXT,
  sector TEXT,
  is_overseas INTEGER DEFAULT 0,
  amount_text TEXT,
  amount_usd_low REAL,
  amount_usd_high REAL,
  stage TEXT,
  entity_id TEXT,
  evidence_id TEXT,
  raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_ann_overseas ON announcements(is_overseas);
CREATE INDEX IF NOT EXISTS idx_ann_date ON announcements(published_at);
CREATE INDEX IF NOT EXISTS idx_ann_entity ON announcements(entity_id);
CREATE INDEX IF NOT EXISTS idx_ann_action ON announcements(action);

-- 境外主体（工商登记层）。来源被 WAF 阻断时，标注为 L2 派生并写明派生依据
CREATE TABLE IF NOT EXISTS overseas_entities (
  oe_id TEXT PRIMARY KEY,
  entity_id TEXT,
  parent_name TEXT,
  name TEXT,
  name_local TEXT,
  country TEXT,
  city TEXT,
  role TEXT,                    -- subsidiary / branch / jv / spv / project_co / rep_office
  reg_no TEXT,
  established TEXT,
  capital_text TEXT,
  ownership_pct TEXT,
  basis TEXT,                   -- 派生依据（公告标题/台账业主/招标方）
  grade TEXT,
  source_id TEXT,
  evidence_id TEXT,
  first_seen TEXT,
  last_seen TEXT,
  status TEXT
);
CREATE INDEX IF NOT EXISTS idx_oe_entity ON overseas_entities(entity_id);
CREATE INDEX IF NOT EXISTS idx_oe_country ON overseas_entities(country);

-- 司法/信用/合规风险事件（含代理指标 proxy=1）
CREATE TABLE IF NOT EXISTS risk_events (
  risk_id TEXT PRIMARY KEY,
  entity_id TEXT,
  entity_name TEXT,
  risk_type TEXT,               -- litigation / arbitration / execution / dishonest / bankruptcy / penalty / sanction / guarantee
  direction TEXT,               -- outbound / domestic / unknown
  title TEXT,
  counterparty TEXT,
  court TEXT,
  case_no TEXT,
  amount_text TEXT,
  amount_usd_m REAL,
  occurred_at TEXT,
  grade TEXT,
  source_id TEXT,
  proxy INTEGER DEFAULT 0,      -- 1 = 由公告披露代理，非直接查询司法库
  evidence_id TEXT,
  raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_risk_entity ON risk_events(entity_id);
CREATE INDEX IF NOT EXISTS idx_risk_type ON risk_events(risk_type);

-- 知识产权（海外布局强度）
CREATE TABLE IF NOT EXISTS patents (
  patent_id TEXT PRIMARY KEY,
  entity_id TEXT,
  entity_name TEXT,
  title TEXT,
  jurisdiction TEXT,
  app_no TEXT,
  pub_no TEXT,
  filed_at TEXT,
  granted_at TEXT,
  ipc TEXT,
  status TEXT,
  overseas INTEGER DEFAULT 0,
  grade TEXT,
  source_id TEXT,
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_pat_entity ON patents(entity_id);

-- 招聘信号（L4 线索；被 WAF 阻断的通道只登记不伪造）
CREATE TABLE IF NOT EXISTS job_signals (
  job_id TEXT PRIMARY KEY,
  entity_id TEXT,
  entity_name TEXT,
  title TEXT,
  country TEXT,
  city TEXT,
  channel TEXT,
  posted_at TEXT,
  url TEXT,
  hint TEXT,
  grade TEXT,
  status TEXT,                  -- found / verified / expired / blocked
  evidence_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_entity ON job_signals(entity_id);

-- 多边开发银行招标（L1 结构化 API）
CREATE TABLE IF NOT EXISTS mdb_notices (
  notice_id TEXT PRIMARY KEY,
  bank TEXT,
  project_name TEXT,
  project_id TEXT,
  notice_type TEXT,
  country TEXT,
  sector TEXT,
  deadline TEXT,
  published_at TEXT,
  url TEXT,
  amount_text TEXT,
  grade TEXT,
  open_flag INTEGER DEFAULT 0,
  due_soon INTEGER DEFAULT 0,
  evidence_id TEXT,
  raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_mdb_country ON mdb_notices(country);
CREATE INDEX IF NOT EXISTS idx_mdb_deadline ON mdb_notices(deadline);

-- 实体解析：别名表（简称/全称/英文名/曾用名 → 同一 entity_id）
CREATE TABLE IF NOT EXISTS entity_aliases (
  alias_id TEXT PRIMARY KEY,
  entity_id TEXT,
  alias TEXT,
  normalized TEXT,
  kind TEXT,                    -- short / full / en / old / subsidiary
  source TEXT,
  confidence TEXT
);
CREATE INDEX IF NOT EXISTS idx_alias_norm ON entity_aliases(normalized);

-- 集团-成员关系（谁是谁的并表范围，决定"客户是集团还是项目公司"）
CREATE TABLE IF NOT EXISTS entity_links (
  link_id TEXT PRIMARY KEY,
  parent_entity_id TEXT,
  parent_name TEXT,
  child_entity_id TEXT,
  child_name TEXT,
  relation TEXT,                -- group_member / subsidiary / jv / project_company
  ownership_pct TEXT,
  country TEXT,
  basis TEXT,
  evidence_id TEXT
);

-- 进度迁移史（同一主体阶段随时间怎么变，用于"看得懂 + 走得稳"）
CREATE TABLE IF NOT EXISTS stage_events (
  se_id TEXT PRIMARY KEY,
  entity_id TEXT,
  stage TEXT,
  stage_label TEXT,
  observed_at TEXT,
  basis_signal TEXT,
  matched TEXT,
  country TEXT,
  evidence_id TEXT,
  is_transition INTEGER DEFAULT 0,
  prev_stage TEXT
);
CREATE INDEX IF NOT EXISTS idx_stage_entity ON stage_events(entity_id);

-- 分国别需求评分（产品线 × 国别 × 依据）
CREATE TABLE IF NOT EXISTS demand_scores (
  entity_id TEXT NOT NULL,
  product_line TEXT NOT NULL,
  country TEXT NOT NULL,
  strength INTEGER,
  band TEXT,                    -- high / medium / watch
  drivers_json TEXT,
  est_low_usd REAL,
  est_high_usd REAL,
  confidence TEXT,
  is_estimate INTEGER DEFAULT 1,
  basis TEXT,
  evidence_id TEXT,
  PRIMARY KEY (entity_id, product_line, country)
);
CREATE INDEX IF NOT EXISTS idx_demand_country ON demand_scores(country);
