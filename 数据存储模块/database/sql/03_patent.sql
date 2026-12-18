-- 03 国际专利与知识产权库
-- 说明：patent 为书目级表（预留 PCT/US/EP/CN 同族），当前环境直连受限，先建结构；
--       ip_signal 来自交易所公告（可获得、可追溯），是当前可用的事实层。
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS patent (
  patent_id     TEXT PRIMARY KEY,
  company_id    TEXT,
  title         TEXT,
  patent_type   TEXT,                        -- 发明/实用新型/外观设计
  jurisdiction  TEXT,                        -- CN/US/EP/WO/JP/KR...
  app_no        TEXT,
  pub_no        TEXT,
  app_date      TEXT,
  grant_date    TEXT,
  applicant_raw TEXT,
  ipc           TEXT,
  legal_status  TEXT,
  family_id     TEXT,
  source        TEXT,
  source_url    TEXT,
  evidence_id   TEXT
);
CREATE INDEX IF NOT EXISTS idx_pat_company ON patent(company_id);
CREATE INDEX IF NOT EXISTS idx_pat_jur ON patent(jurisdiction);

CREATE TABLE IF NOT EXISTS patent_family (
  family_id   TEXT NOT NULL,
  patent_id   TEXT NOT NULL,
  jurisdiction TEXT,
  PRIMARY KEY (family_id, patent_id)
);

CREATE TABLE IF NOT EXISTS ip_signal (
  signal_id     TEXT PRIMARY KEY,
  company_id    TEXT,
  company_name  TEXT,
  ip_type       TEXT,                        -- 发明专利/国际专利/美国专利/欧洲专利/商标/知识产权
  jurisdiction  TEXT,                        -- 由标题推断，未提及时为 未披露
  title         TEXT NOT NULL,
  announce_date TEXT,
  source_url    TEXT,
  evidence_id   TEXT,
  confidence    TEXT
);
CREATE INDEX IF NOT EXISTS idx_ip_company ON ip_signal(company_id);
CREATE INDEX IF NOT EXISTS idx_ip_date ON ip_signal(announce_date);

CREATE TABLE IF NOT EXISTS patent_meta (
  key TEXT PRIMARY KEY, value TEXT
);