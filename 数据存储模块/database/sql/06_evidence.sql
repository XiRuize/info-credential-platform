-- 06 证据与审计库（只追加；哈希链 + 数据集封存）
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS dataset (
  dataset_id      TEXT PRIMARY KEY,
  name            TEXT NOT NULL,
  kind            TEXT,
  path            TEXT,
  rows            INTEGER DEFAULT 0,
  captured_at     TEXT,
  as_of           TEXT,
  sha256          TEXT,
  confidence      TEXT,
  integration_mode TEXT,
  evidence_digest TEXT,
  audit_event_id  TEXT,
  notes           TEXT
);

CREATE TABLE IF NOT EXISTS evidence (
  evidence_id    TEXT PRIMARY KEY,
  dataset_id     TEXT NOT NULL,
  source_file    TEXT,
  sheet          TEXT,
  row_no         INTEGER,
  url            TEXT,
  captured_at    TEXT,
  excerpt        TEXT,
  raw_json       TEXT,
  content_sha256 TEXT NOT NULL,
  reliability    TEXT,
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ev_ds ON evidence(dataset_id);
CREATE INDEX IF NOT EXISTS idx_ev_sha ON evidence(content_sha256);

CREATE TABLE IF NOT EXISTS audit_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT UNIQUE,
  occurred_at TEXT NOT NULL,
  actor TEXT, action TEXT, object_type TEXT, object_id TEXT,
  payload_json TEXT, prev_hash TEXT, payload_hash TEXT, chain_hash TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS build_run (
  run_id       TEXT PRIMARY KEY,
  started_at   TEXT,
  finished_at  TEXT,
  status       TEXT,
  counts_json  TEXT,
  manifest_json TEXT,
  db_digests_json TEXT
);

CREATE TABLE IF NOT EXISTS data_gap (
  gap_id       TEXT PRIMARY KEY,
  dataset_id   TEXT,
  gap_type     TEXT,
  detail       TEXT,
  affected_rows INTEGER,
  action       TEXT
);

CREATE TABLE IF NOT EXISTS quarantine (
  quarantine_id TEXT PRIMARY KEY,
  dataset_id    TEXT,
  source_file   TEXT,
  source_row    INTEGER,
  reason        TEXT,
  raw_json      TEXT,
  created_at    TEXT
);
-- 兼容视图：早期脚本/校验器按 datasets 命名访问，此处只做别名，不复制数据
CREATE VIEW IF NOT EXISTS datasets AS SELECT * FROM dataset;
