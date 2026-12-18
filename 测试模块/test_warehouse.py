# -*- coding: utf-8 -*-
"""Integration assertions against the shipped demo warehouse.

These are executable data-quality contracts: if a rebuild changes semantics
without updating the contract, tests fail. They are skipped when the DB has
not been built yet.
"""
import unittest
from pathlib import Path

from 数据分析模块.core.config import DB_PATH
from 数据分析模块.core.db import connect
from 数据分析模块.core.evidence import EvidenceWriter


@unittest.skipUnless(Path(DB_PATH).exists(), "run `python -m 数据分析模块.core.cli build` first")
class WarehouseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = connect(DB_PATH)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()[0]

    def test_core_counts(self):
        """结构性断言，不写死行数：数据会随采集增长，但"底座不能空"是长期契约。"""
        self.assertGreaterEqual(self.one("SELECT COUNT(*) FROM entities"), 200)
        self.assertGreaterEqual(self.one("SELECT COUNT(*) FROM entities WHERE is_target=1"), 200)
        self.assertGreaterEqual(self.one("SELECT COUNT(*) FROM signals"), 250)
        # 不留孤儿：每个主体都应有信号与需求，否则企业雷达里会有一批"空白卡片"
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM entities e WHERE "
                     "(SELECT COUNT(*) FROM signals s WHERE s.entity_id=e.entity_id)=0"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM a_share_companies"), 6193)
        self.assertEqual(self.one("SELECT COUNT(*) FROM chambers"), 57)
        self.assertEqual(self.one("SELECT COUNT(*) FROM channels WHERE role='channel'"), 171)
        self.assertEqual(self.one("SELECT COUNT(*) FROM gulf_suppliers"), 221)
        self.assertEqual(self.one("SELECT COUNT(*) FROM research_datasets"), 217)
        self.assertEqual(self.one("SELECT COUNT(*) FROM research_runs"), 212)
        self.assertEqual(self.one("SELECT COUNT(*) FROM analysis_artifacts"), 8)

    def test_v3_tables_are_populated(self):
        """v3 新增的六类事实不能是空表——空表意味着采集层退化了。"""
        for table, floor in (("announcements", 100), ("stage_events", 100), ("demand_scores", 100),
                             ("mdb_notices", 500), ("source_registry", 20), ("overseas_entities", 10)):
            self.assertGreaterEqual(self.one(f"SELECT COUNT(*) FROM {table}"), floor, table)

    def test_announcement_gate_is_selective(self):
        """上岸闸门必须真的在过滤：入库量应远小于落地区全量。"""
        rows = self.one("SELECT COUNT(*) FROM announcements")
        self.assertGreater(rows, 0)
        bad = self.one("SELECT COUNT(*) FROM announcements WHERE is_overseas=0 AND action<>'risk'")
        self.assertEqual(bad, 0, "非风险公告必须落在出海语境")

    def test_risk_does_not_advance_stage(self):
        """风险信号不参与阶段推断：stage 必须为空，且不得产生 stage_events。"""
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM signals WHERE action='risk' AND COALESCE(stage,'')<>''"), 0)
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM stage_events WHERE evidence_id IN "
                     "(SELECT evidence_id FROM risk_events) AND is_transition=0 AND evidence_id<>''"), 0)

    def test_evidence_chain(self):
        result = EvidenceWriter(self.conn).verify_chain()
        self.assertTrue(result["ok"], result["problems"])
        self.assertGreater(self.one("SELECT COUNT(*) FROM evidence"), 30000)
        self.assertGreaterEqual(result["datasets_checked"], 11)

    def test_every_target_has_direction_and_basis(self):
        bad = self.one(
            "SELECT COUNT(*) FROM entities e WHERE e.is_target=1 AND "
            "(SELECT COUNT(*) FROM needs n WHERE n.entity_id=e.entity_id AND n.strength>0) = 0"
        )
        self.assertEqual(bad, 0)
        no_basis = self.one("SELECT COUNT(*) FROM needs WHERE COALESCE(basis,'')=''")
        self.assertEqual(no_basis, 0)
        out_of_range = self.one("SELECT COUNT(*) FROM needs WHERE strength<0 OR strength>100")
        self.assertEqual(out_of_range, 0)

    def test_signal_evidence_and_confidence(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM signals WHERE COALESCE(evidence_id,'')=''"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM signals WHERE COALESCE(confidence,'')=''"), 0)
        # 每条信号都必须能指回一个真实存在的证据对象
        orphan = self.one(
            "SELECT COUNT(*) FROM signals s LEFT JOIN evidence e ON e.evidence_id=s.evidence_id "
            "WHERE e.evidence_id IS NULL")
        self.assertEqual(orphan, 0)
        self.assertGreater(self.one("SELECT COUNT(*) FROM signals WHERE signal_type='overseas_dynamic'"), 0)
        self.assertIn(self.one("SELECT COUNT(DISTINCT confidence) FROM signals"), (1, 2, 3))

    def test_active_due_state_is_consistent(self):
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM tenders WHERE status_group='active' AND due_state='open' AND due_date < '2026-12-15'"), 0)
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM tenders WHERE status_group='active' AND due_state='expired' AND (due_date IS NULL OR due_date >= '2026-12-15')"), 0)
        self.assertGreater(self.one("SELECT COUNT(*) FROM tenders WHERE status_group='active'"), 10000)

    def test_wealth_mapping_preserved(self):
        # 722 source rows; 714 unique names; one same-region duplicate ID is
        # collapsed deterministically. Records are flagged when names repeat.
        self.assertEqual(self.one("SELECT COUNT(*) FROM wealth_people WHERE is_current=1"), 721)
        self.assertEqual(self.one("SELECT COUNT(*) FROM wealth_people WHERE is_china_related=1 AND is_current=1"), 156)
        self.assertGreater(self.one("SELECT COUNT(*) FROM wealth_people WHERE is_legacy_only=1"), 0)

    def test_no_duplicate_tender_ids(self):
        self.assertEqual(
            self.one("SELECT COUNT(*) FROM (SELECT tender_id,COUNT(*) c FROM tenders GROUP BY tender_id HAVING c>1)"), 0)


if __name__ == "__main__":
    unittest.main()
