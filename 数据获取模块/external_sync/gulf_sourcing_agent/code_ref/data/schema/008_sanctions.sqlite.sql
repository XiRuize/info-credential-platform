-- ============================================================================
-- 风险名单：制裁名单名称库（当前接 UN 安理会综合名单）
-- 由 data/sources/un_sanctions/adapter.py 全量重建；一个当事人可有多个别名。
-- ============================================================================

CREATE TABLE IF NOT EXISTS sanctions_name (
    source           TEXT NOT NULL,
    dataid           TEXT NOT NULL,
    name             TEXT NOT NULL,
    name_norm        TEXT,
    entity_type      TEXT,      -- individual | entity
    list_type        TEXT,      -- 名单分组，如 DRC / IRQ / Taliban
    reference_number TEXT,
    listed_on        TEXT,
    is_alias         INTEGER NOT NULL DEFAULT 0,
    fetched_at       TEXT,
    PRIMARY KEY (source, dataid, name_norm)
);
CREATE INDEX IF NOT EXISTS idx_sanctions_norm ON sanctions_name(name_norm);
