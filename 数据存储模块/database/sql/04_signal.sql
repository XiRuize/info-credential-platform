-- 04 信号库：公告 + 招标 + 中标结果
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS announcement (
  ann_id       TEXT PRIMARY KEY,             -- 巨潮 announcementId
  company_id   TEXT,
  sec_code     TEXT,
  sec_name     TEXT,
  title        TEXT NOT NULL,
  pub_date     TEXT,
  category     TEXT,                         -- 境外投资/中标合同/知识产权/境外融资/增资扩产/其他
  keywords     TEXT,                         -- 命中检索词，逗号分隔
  url          TEXT,                         -- 公告详情页
  pdf_url      TEXT,                         -- 原文 PDF
  captured_at  TEXT,
  content_sha  TEXT,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_ann_company ON announcement(company_id);
CREATE INDEX IF NOT EXISTS idx_ann_cat ON announcement(category);
CREATE INDEX IF NOT EXISTS idx_ann_date ON announcement(pub_date);

CREATE TABLE IF NOT EXISTS tender (
  tender_id    TEXT PRIMARY KEY,
  country      TEXT, tender_no TEXT, title TEXT, owner TEXT,
  category     TEXT, category_group TEXT,
  status_raw   TEXT, status_group TEXT,
  due_date     TEXT, publish_date TEXT, bid_bond TEXT,
  platform     TEXT, confidence TEXT, source_url TEXT,
  is_active    INTEGER DEFAULT 0, due_state TEXT,
  importance   REAL DEFAULT 0,
  raw_json     TEXT, source_sheet TEXT, source_row INTEGER,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_tender_country ON tender(country);
CREATE INDEX IF NOT EXISTS idx_tender_status ON tender(status_group);
CREATE INDEX IF NOT EXISTS idx_tender_due ON tender(due_date);

CREATE TABLE IF NOT EXISTS award (
  award_id     TEXT PRIMARY KEY,
  tender_id    TEXT,
  company_id   TEXT,
  company_name TEXT,
  country      TEXT,
  title        TEXT,
  amount_text  TEXT,
  award_date   TEXT,
  source_url   TEXT,
  evidence_id  TEXT,
  counterparty TEXT,                          -- 业主/发包人/中标人（正文抽取）
  amount_usd_low REAL,                        -- 百万美元（正文抽取，±15% 区间）
  amount_usd_high REAL,
  basis        TEXT,                          -- title=标题口径 / pdf=正文口径
  doc_evidence_id TEXT                        -- 正文证据（条款级）
);
CREATE INDEX IF NOT EXISTS idx_award_company ON award(company_id);
CREATE INDEX IF NOT EXISTS idx_award_country ON award(country);

-- 公告正文（PDF 抽取）：一条公告一条；条款级字段是 02/04 里 award/odi 的「更硬」口径来源
CREATE TABLE IF NOT EXISTS announcement_doc (
  ann_id       TEXT PRIMARY KEY,
  company_id   TEXT,
  sec_code     TEXT,
  sec_name     TEXT,
  category     TEXT,
  title        TEXT,
  pub_date     TEXT,
  pdf_url      TEXT,
  pdf_sha256   TEXT,                          -- 原文 PDF 哈希（可回放到 originals/）
  text_sha256  TEXT,                          -- 抽取文本哈希（可回放到 texts/）
  pdf_pages    INTEGER,
  text_chars   INTEGER,
  has_text     INTEGER,                       -- 0=扫描件/加密件，未 OCR
  parse_error  TEXT,
  amount_text  TEXT,
  amount_usd_low REAL,
  amount_usd_high REAL,
  amount_kind  TEXT,                          -- 命中的金额口径词（合同金额/投资总额…）
  amount_confidence TEXT,
  country      TEXT,                          -- 主目的地国
  countries    TEXT,                          -- 正文中出现的全部目的地（逗号分隔）
  counterparty TEXT,
  subject      TEXT,                          -- 标的（合同/协议标的物）
  overseas_entity TEXT,                       -- 正文提到的境外主体名
  captured_at  TEXT,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_doc_company ON announcement_doc(company_id);
CREATE INDEX IF NOT EXISTS idx_doc_cat ON announcement_doc(category);

-- ---------------------------------------------------------------- 公司风险/出海信号（2026-12-18，A 交付第二批）
-- 口径：巨潮 3 集同构（标题关键词命中，非正文逐条核对）→ 统一事件流 ann_signal，PK (domain, ann_id)。
-- 归属：仅 6 位证券代码且命中 01 主库才写 company_id；港股（5 位）/ 基金（6 位未匹配）company_id=NULL，
--       不按简称回退（避免港股「中国神华」误挂 A 股）。market 记录归属判定结果。
CREATE TABLE IF NOT EXISTS ann_signal (
  domain       TEXT NOT NULL,                -- ip 知识产权 / legal_risk 司法监管 / overseas 出海动作
  ann_id       TEXT NOT NULL,                -- 巨潮 announcementId（单域内唯一；跨域可重复）
  company_id   TEXT,                         -- A 股主体（01 主库 CN:xxxxxx.XX）；未归属为 NULL
  sec_code     TEXT,
  sec_name     TEXT,
  org_id       TEXT,
  market       TEXT,                         -- A股 / 港股 / 其他 / 未知
  title        TEXT,
  pub_date     TEXT,                         -- YYYY-MM-DD
  pub_ts       INTEGER,                      -- 毫秒时间戳
  keywords     TEXT,                         -- JSON 数组：该域命中关键词
  keyword_count INTEGER,
  announcement_type TEXT,                    -- 巨潮公告类型编码（|| 分隔）
  adjunct_url  TEXT,
  source_pdf_url TEXT,
  captured_at  TEXT,
  evidence_id  TEXT,
  PRIMARY KEY (domain, ann_id)
);
CREATE INDEX IF NOT EXISTS idx_annsig_company ON ann_signal(company_id);
CREATE INDEX IF NOT EXISTS idx_annsig_domain_date ON ann_signal(domain, pub_date);
CREATE INDEX IF NOT EXISTS idx_annsig_ann ON ann_signal(ann_id);
CREATE INDEX IF NOT EXISTS idx_annsig_code ON ann_signal(sec_code);

-- 破产重整公告（全国企业破产重整案件信息网，按证券简称标题检索）
-- PK (sec_code, pccz_id)：pccz_id 是公告 ID，同一公告可被多家公司简称命中 → 不能单独做主键。
CREATE TABLE IF NOT EXISTS bankruptcy_notice (
  sec_code      TEXT NOT NULL,
  pccz_id       TEXT NOT NULL,               -- 公告 ID，详情页 ggxq?id=<pccz_id>
  company_id    TEXT,                        -- 01 主库主体（sec_code 精确匹配）
  sec_name      TEXT,
  query_keyword TEXT,                        -- 检索用证券简称
  title         TEXT,
  case_no       TEXT,                        -- 案号
  notice_type   TEXT,                        -- 破产案件 / 破产审查案件 / 强制清算案件 …
  publish_date  TEXT,                        -- YYYY-MM-DD
  manager       TEXT,                        -- 管理人
  subject       TEXT,                        -- 案号后第一主体段
  likely_issuer INTEGER,                     -- 1=主体段为公司全称且非申请人/债权人（直指发行人），0=关联/同名/提及
  name_in_title TEXT,
  captured_at   TEXT,
  evidence_id   TEXT,
  PRIMARY KEY (sec_code, pccz_id)
);
CREATE INDEX IF NOT EXISTS idx_bankruptcy_company ON bankruptcy_notice(company_id);
CREATE INDEX IF NOT EXISTS idx_bankruptcy_direct ON bankruptcy_notice(likely_issuer, publish_date);

-- 司法拍卖公告（人民法院诉讼资产网，按证券简称标题检索）
-- PK (sec_code, detail_url)：同一标的公告可被多家公司简称命中 → 不能单独用 URL 做主键。
CREATE TABLE IF NOT EXISTS auction_notice (
  sec_code      TEXT NOT NULL,
  detail_url    TEXT NOT NULL,
  company_id    TEXT,
  sec_name      TEXT,
  query_keyword TEXT,
  auction_title TEXT,
  publish_unit  TEXT,                        -- 处置法院 / 拍卖机构
  publish_date  TEXT,
  asset_keywords TEXT,                       -- 标题标记：股票/股权/房产/土地…（关键词标记，不等于司法认定）
  captured_at   TEXT,
  evidence_id   TEXT,
  PRIMARY KEY (sec_code, detail_url)
);
CREATE INDEX IF NOT EXISTS idx_auction_company ON auction_notice(company_id);
CREATE INDEX IF NOT EXISTS idx_auction_date ON auction_notice(publish_date);

-- 检索覆盖台账（负证据）：全 A 股 6,193 家逐一检索的状态与命中数；一行一公司，不逐行造证据，
-- 以 coverage.jsonl 文件 sha256 留痕（表内 file_sha256 可回 raw/<dataset_id>/coverage.jsonl 复算）。
-- status='error' 表示检索超时未取得结果（不是「无记录」）。
CREATE TABLE IF NOT EXISTS risk_screen_coverage (
  dataset_id    TEXT NOT NULL,               -- ds_pccz_bankruptcy / ds_rmfysszc_auction
  sec_code      TEXT NOT NULL,
  company_id    TEXT,
  keyword       TEXT,                        -- 检索关键词（证券简称）
  status        TEXT NOT NULL,               -- ok / error
  hits_total    INTEGER,                     -- 源侧报告命中数（pccz=total，auction=第 1 页 hits）
  rows_fetched  INTEGER,                     -- 实际落盘行数（pccz=fetched，auction=第 1 页 hits）
  pages         INTEGER,                     -- pccz=pages，auction=pages_total
  likely_issuer_hits INTEGER,                -- 仅 pccz 有
  error         TEXT,
  captured_at   TEXT,
  file_sha256   TEXT,                        -- coverage.jsonl 摘要
  PRIMARY KEY (dataset_id, sec_code)
);
CREATE INDEX IF NOT EXISTS idx_rscov_company ON risk_screen_coverage(company_id);

-- 证监会行政处罚决定书（官方列表，2,049 条）
-- 源侧无证券代码字段：company_id 由「01 主库公司全称在 标题/摘要 中精确子串命中」派生（最长名称优先），
-- matched_name/match_field 记录归属依据；未命中 company_id=NULL（多为个人/非上市/中介机构）。
CREATE TABLE IF NOT EXISTS regulatory_penalty (
  csrc_id      TEXT PRIMARY KEY,             -- 证监会稿件 ID
  company_id   TEXT,                         -- A 股主体（全称命中）；未命中 NULL
  matched_name TEXT,                         -- 命中的公司全称（最长匹配）
  match_field  TEXT,                         -- title / memo / none
  title        TEXT,
  pub_date     TEXT,                         -- YYYY-MM-DD
  doc_no       TEXT,                         -- 决定书文号〔年份〕号（1,483 条源侧缺失）
  department   TEXT,
  memo_head    TEXT,                         -- 决定书摘要开头（仅近 566 条有；未抓正文全文）
  channel_name TEXT,
  source       TEXT,
  index_no     TEXT,
  url          TEXT,
  captured_at  TEXT,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_penalty_company ON regulatory_penalty(company_id);
CREATE INDEX IF NOT EXISTS idx_penalty_date ON regulatory_penalty(pub_date);

-- 交易所监管措施/纪律处分（上交所监管信息公开，5,590 条；仅沪市）
-- stock_code 6 位 → 01 主库；部分记录涉及对象为中介机构/董监高，解读须看 subject_type；
-- doc_url 为决定书直链（764 条源侧缺失），doc_id 跨栏目唯一。
CREATE TABLE IF NOT EXISTS exchange_measure (
  doc_id       TEXT PRIMARY KEY,             -- 上交所文档 ID
  company_id   TEXT,                         -- 01 主库主体（stock_code 精确匹配）；非上市/未匹配 NULL
  stock_code   TEXT,
  company_short TEXT,
  exchange     TEXT,                         -- SSE（上交所）
  measure_type TEXT,                         -- 监管工作函/通报批评/监管警示/监管关注/公开谴责/公开认定…
  subject_type TEXT,                         -- 涉及对象：上市公司/一般股东/董秘/董事/中介机构及其相关人员…
  title        TEXT,
  pub_date     TEXT,                         -- YYYY-MM-DD
  doc_url      TEXT,                         -- 决定书原文直链（pdf/doc）
  channel_id   TEXT,
  captured_at  TEXT,
  evidence_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_measure_company ON exchange_measure(company_id);
CREATE INDEX IF NOT EXISTS idx_measure_date ON exchange_measure(pub_date);
CREATE INDEX IF NOT EXISTS idx_measure_type ON exchange_measure(measure_type);

CREATE TABLE IF NOT EXISTS signal_meta (
  key TEXT PRIMARY KEY, value TEXT
);