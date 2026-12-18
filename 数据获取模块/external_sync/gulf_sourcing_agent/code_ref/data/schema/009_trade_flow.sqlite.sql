-- ============================================================================
-- UN Comtrade 贸易流量（国别 × HS6 × 年份 × 伙伴 × 流向）
-- 由 data/sources/comtrade/adapter.py 从 API 或既有 CSV 写入（UPSERT，幂等）。
-- ============================================================================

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
    PRIMARY KEY (year, reporter_code, hs6, partner_code, flow)
);
CREATE INDEX IF NOT EXISTS idx_trade_flow_hs ON trade_flow(hs6);
CREATE INDEX IF NOT EXISTS idx_trade_flow_year ON trade_flow(year);
