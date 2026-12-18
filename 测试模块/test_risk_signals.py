# -*- coding: utf-8 -*-
"""公司风险/出海信号（A 交付第三批 7 集）的归属规则与入库契约。

覆盖：
- resolve_listed：只认 6 位 A 股代码；港股（5 位）/基金（6 位未匹配）不归属主体（防同名误挂）；
- attribute_penalty：证监会处罚决定书按公司全称精确子串归属（标题优先、最长名称优先）；
- 入库契约（库已构建时）：ann_signal / bankruptcy_notice / auction_notice / exchange_measure /
  regulatory_penalty / risk_screen_coverage 行数 == A 交付 records 行数、证据链齐全、主键复合。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import unittest
from pathlib import Path

from 数据存储模块.warehouse import build as B

ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "数据存储模块" / "database"
RAW = ROOT / "数据存储模块" / "raw"
MASTER_DB = DB_DIR / "01_master.sqlite3"
SIG_DB = DB_DIR / "04_signal.sqlite3"
EV_DB = DB_DIR / "06_evidence.sqlite3"
WH_DB = DB_DIR / "compass.sqlite3"


def _ro(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect("file:///" + path.resolve().as_posix() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _raw_rows(dataset_id: str) -> int:
    p = RAW / dataset_id / "records.jsonl"
    if not p.exists():
        return -1
    with p.open(encoding="utf-8") as f:
        return sum(1 for _ in f)


@unittest.skipUnless(MASTER_DB.exists(), "v4 master not built")
class ResolveListedTest(unittest.TestCase):
    def test_ashare_matched(self):
        self.assertEqual(("CN:000001.SZ", "A股"), B.resolve_listed("000001", "平安银行"))
        self.assertEqual(("CN:600519.SH", "A股"), B.resolve_listed("600519.SH", "贵州茅台"))

    def test_hk_code_never_attributed(self):
        # 01088 中国神华（港股）不得按简称挂到 A 股 CN:601088.SH
        self.assertEqual((None, "港股"), B.resolve_listed("01088", "中国神华"))

    def test_fund_code_not_attributed(self):
        self.assertEqual((None, "其他"), B.resolve_listed("159509", "纳指科技ETF"))
        self.assertEqual((None, "其他"), B.resolve_listed("165513", "信诚商品LOF"))

    def test_empty_code(self):
        self.assertEqual((None, "未知"), B.resolve_listed("", "某某"))
        self.assertEqual((None, "未知"), B.resolve_listed(None, None))


def _name_index(pairs):
    """与 build.penalty_name_index() 同序：名称长度降序（最长匹配优先）。"""
    return sorted(pairs, key=lambda kv: (-len(kv[0]), kv[0]))


class PenaltyAttributionTest(unittest.TestCase):
    IDX = _name_index([("中国银行股份有限公司", "CN:A"), ("中国银行股份有限公司北京分行", "CN:B")])

    def test_longest_name_first_and_title_priority(self):
        self.assertEqual(("CN:B", "中国银行股份有限公司北京分行", "title"),
                         B.attribute_penalty("关于中国银行股份有限公司北京分行的处罚", "", self.IDX))
        self.assertEqual(("CN:A", "中国银行股份有限公司", "title"),
                         B.attribute_penalty("关于中国银行股份有限公司的处罚", "当事人:某个人", self.IDX))

    def test_memo_fallback_and_none(self):
        self.assertEqual(("CN:A", "中国银行股份有限公司", "memo"),
                         B.attribute_penalty("行政处罚决定书", "当事人:中国银行股份有限公司", self.IDX))
        self.assertEqual((None, None, "none"), B.attribute_penalty("行政处罚决定书", "当事人:张三", self.IDX))

    def test_whitespace_normalized(self):
        idx = [("万科企业股份有限公司", "CN:V")]
        self.assertEqual(("CN:V", "万科企业股份有限公司", "title"),
                         B.attribute_penalty("关于 万科企业 股份有限公司的警示函", "", idx))


SIGNAL_DATASETS = {
    "ds_cninfo_ip_signals": ("ann_signal", "domain='ip'"),
    "ds_cninfo_legal_risk": ("ann_signal", "domain='legal_risk'"),
    "ds_cninfo_overseas_signals": ("ann_signal", "domain='overseas'"),
    "ds_pccz_bankruptcy": ("bankruptcy_notice", None),
    "ds_rmfysszc_auction": ("auction_notice", None),
    "ds_csrc_penalties": ("regulatory_penalty", None),
    "ds_sse_regulatory": ("exchange_measure", None),
}


@unittest.skipUnless(SIG_DB.exists() and EV_DB.exists() and WH_DB.exists(), "v4 warehouse not built")
class RiskSignalWarehouseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sig = _ro(SIG_DB)
        cls.ev = _ro(EV_DB)
        cls.wh = _ro(WH_DB)
        cls.master = _ro(MASTER_DB)

    @classmethod
    def tearDownClass(cls):
        for c in (cls.sig, cls.ev, cls.wh, cls.master):
            c.close()

    def one(self, con, sql, params=()):
        return con.execute(sql, params).fetchone()[0]

    def test_rows_equal_delivery_records(self):
        """库里每张表的行数必须等于 A 交付 records.jsonl 行数（一记录一证据，不丢不重）。"""
        for did, (table, where) in SIGNAL_DATASETS.items():
            n_raw = _raw_rows(did)
            self.assertGreater(n_raw, 0, did)
            sql = f"SELECT COUNT(*) FROM {table}" + (f" WHERE {where}" if where else "")
            self.assertEqual(n_raw, self.one(self.sig, sql), f"{did} → {table}")
            # 06 登记 rows 与证据行数一致
            self.assertEqual(n_raw, self.one(self.ev, "SELECT rows FROM dataset WHERE dataset_id=?", (did,)))
            self.assertEqual(n_raw, self.one(self.ev, "SELECT COUNT(*) FROM evidence WHERE dataset_id=?", (did,)))

    def test_evidence_ids_all_exist_in_06(self):
        con = _ro(SIG_DB)
        try:
            con.execute("ATTACH DATABASE ? AS ev", (str(EV_DB),))
            pairs = (("bankruptcy_notice", "ds_pccz_bankruptcy"),
                     ("auction_notice", "ds_rmfysszc_auction"),
                     ("regulatory_penalty", "ds_csrc_penalties"),
                     ("exchange_measure", "ds_sse_regulatory"))
            for table, did in pairs:
                orphan = con.execute(
                    f"SELECT COUNT(*) FROM {table} t LEFT JOIN ev.evidence e "
                    f"ON e.evidence_id=t.evidence_id WHERE e.evidence_id IS NULL OR e.dataset_id<>?",
                    (did,)).fetchone()[0]
                self.assertEqual(0, orphan, table)
            # ann_signal 三个域各自对应自己的 dataset（共用一张表，证据不串集）
            for dom, did in (("ip", "ds_cninfo_ip_signals"), ("legal_risk", "ds_cninfo_legal_risk"),
                             ("overseas", "ds_cninfo_overseas_signals")):
                bad = con.execute(
                    "SELECT COUNT(*) FROM ann_signal s LEFT JOIN ev.evidence e "
                    "ON e.evidence_id=s.evidence_id WHERE s.domain=? "
                    "AND (e.evidence_id IS NULL OR e.dataset_id<>?)", (dom, did)).fetchone()[0]
                self.assertEqual(0, bad, dom)
        finally:
            con.close()

    def test_ann_signal_keys_and_attribution(self):
        total = self.one(self.sig, "SELECT COUNT(*) FROM ann_signal")
        uniq = self.one(self.sig, "SELECT COUNT(*) FROM (SELECT 1 FROM ann_signal GROUP BY domain, ann_id)")
        self.assertEqual(total, uniq, "PK (domain, ann_id) 必须唯一")
        # 不留 CN:NAME 影子主体：非 A 股代码直接 NULL
        self.assertEqual(0, self.one(self.sig,
                         "SELECT COUNT(*) FROM ann_signal WHERE company_id LIKE 'CN:NAME:%'"))
        self.assertEqual(0, self.one(self.sig,
                         "SELECT COUNT(*) FROM ann_signal WHERE company_id IS NOT NULL AND market<>'A股'"))
        self.assertGreater(self.one(self.sig, "SELECT COUNT(*) FROM ann_signal WHERE company_id IS NULL"), 0)
        # 关键词是合法 JSON 数组
        bad = 0
        for (kw,) in self.sig.execute("SELECT keywords FROM ann_signal LIMIT 200"):
            if not isinstance(json.loads(kw), list):
                bad += 1
        self.assertEqual(0, bad)
        # 归属的主体都在 01 主库
        con = _ro(SIG_DB)
        try:
            con.execute("ATTACH DATABASE ? AS m", (str(MASTER_DB),))
            missing = con.execute(
                "SELECT COUNT(*) FROM ann_signal s LEFT JOIN m.company c ON c.company_id=s.company_id "
                "WHERE s.company_id IS NOT NULL AND c.company_id IS NULL").fetchone()[0]
            self.assertEqual(0, missing)
        finally:
            con.close()

    def test_composite_primary_keys_keep_all_rows(self):
        bk = _raw_rows("ds_pccz_bankruptcy")
        self.assertEqual(bk, self.one(self.sig, "SELECT COUNT(*) FROM bankruptcy_notice"))
        self.assertLess(self.one(self.sig, "SELECT COUNT(DISTINCT pccz_id) FROM bankruptcy_notice"), bk,
                        "pccz_id 跨公司可重复 → 必须用 (sec_code, pccz_id) 复合主键")
        self.assertEqual(9, self.one(self.sig, "SELECT COUNT(*) FROM bankruptcy_notice WHERE likely_issuer=1"))
        au = _raw_rows("ds_rmfysszc_auction")
        self.assertEqual(au, self.one(self.sig, "SELECT COUNT(*) FROM auction_notice"))
        self.assertLess(self.one(self.sig, "SELECT COUNT(DISTINCT detail_url) FROM auction_notice"), au,
                        "同一标的公告可被多家公司简称命中 → 必须用 (sec_code, detail_url) 复合主键")

    def test_risk_screen_coverage(self):
        for did in ("ds_pccz_bankruptcy", "ds_rmfysszc_auction"):
            n = self.one(self.sig, "SELECT COUNT(*) FROM risk_screen_coverage WHERE dataset_id=?", (did,))
            self.assertEqual(6193, n, did)
            sha = hashlib.sha256((RAW / did / "coverage.jsonl").read_bytes()).hexdigest()
            bad = self.one(self.sig, "SELECT COUNT(*) FROM risk_screen_coverage "
                                     "WHERE dataset_id=? AND file_sha256<>?", (did, sha))
            self.assertEqual(0, bad, f"{did} 覆盖台账 file_sha256 应等于 coverage.jsonl 摘要")
        self.assertEqual(960, self.one(self.sig, "SELECT COUNT(*) FROM risk_screen_coverage "
                                                  "WHERE dataset_id='ds_rmfysszc_auction' AND status='error'"))
        self.assertEqual(0, self.one(self.sig, "SELECT COUNT(*) FROM risk_screen_coverage "
                                               "WHERE dataset_id='ds_pccz_bankruptcy' AND status='error'"))

    def test_penalties_and_exchange_measures(self):
        self.assertEqual(_raw_rows("ds_csrc_penalties"), self.one(self.sig, "SELECT COUNT(*) FROM regulatory_penalty"))
        self.assertEqual(_raw_rows("ds_sse_regulatory"), self.one(self.sig, "SELECT COUNT(*) FROM exchange_measure"))
        self.assertEqual(0, self.one(self.sig, "SELECT COUNT(*) FROM exchange_measure "
                                               "WHERE COALESCE(evidence_id,'')='' OR COALESCE(measure_type,'')=''"))
        # 归属标记一致：match_field='none' ⇔ company_id 为空
        self.assertEqual(0, self.one(self.sig, "SELECT COUNT(*) FROM regulatory_penalty "
                                               "WHERE (company_id IS NULL) <> (match_field='none')"))
        self.assertGreater(self.one(self.sig, "SELECT COUNT(*) FROM regulatory_penalty WHERE company_id IS NOT NULL"), 0)
        self.assertGreater(self.one(self.sig, "SELECT COUNT(*) FROM exchange_measure WHERE company_id IS NOT NULL"), 0)

    def test_materialized_profile_and_overview(self):
        self.assertEqual(6193, self.one(self.wh, "SELECT COUNT(*) FROM company_risk_profile"))
        cols = {r[1] for r in self.wh.execute("PRAGMA table_info(company_risk_profile)")}
        for c in ("legal_risk_n", "legal_risk_last", "ip_n", "ip_last", "overseas_n", "overseas_last",
                  "bankruptcy_n", "bankruptcy_direct_n", "bankruptcy_last",
                  "auction_n", "auction_last", "penalty_n", "penalty_last", "measure_n", "measure_last"):
            self.assertIn(c, cols)
        mo = {r["k"]: r["n"] for r in self.wh.execute("SELECT k,n FROM market_overview")}
        self.assertEqual(self.one(self.sig, "SELECT COUNT(*) FROM ann_signal"), mo["ann_signal"])
        self.assertEqual(self.one(self.sig, "SELECT COUNT(*) FROM bankruptcy_notice"), mo["bankruptcy_notice"])
        self.assertEqual(self.one(self.sig, "SELECT COUNT(*) FROM auction_notice"), mo["auction_notice"])
        self.assertEqual(self.one(self.sig, "SELECT COUNT(*) FROM regulatory_penalty"), mo["regulatory_penalty"])
        self.assertEqual(self.one(self.sig, "SELECT COUNT(*) FROM exchange_measure"), mo["exchange_measure"])
        # 画像计数与明细一致
        for col, table, cond in (("measure_n", "exchange_measure", "company_id IS NOT NULL"),
                                 ("penalty_n", "regulatory_penalty", "company_id IS NOT NULL"),
                                 ("bankruptcy_direct_n", "bankruptcy_notice", "likely_issuer=1")):
            self.assertEqual(self.one(self.sig, f"SELECT COUNT(*) FROM {table} WHERE {cond}"),
                             self.one(self.wh, f"SELECT COALESCE(SUM({col}),0) FROM company_risk_profile"),
                             col)


if __name__ == "__main__":
    unittest.main()
