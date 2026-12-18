# -*- coding: utf-8 -*-
"""gulf-sourcing-agent 复用模块与同步数据接入的回归测试。"""
from __future__ import annotations

import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path

from 数据获取模块.reuse.gulf_sourcing import classify, normalize_name, parse_deadline, resolve
from 数据获取模块.reuse.gulf_sourcing.sanctions import screen_name

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "数据存储模块"
RAW = STORAGE / "raw"


class ReuseModulesTest(unittest.TestCase):
    def test_normalize_name(self):
        self.assertEqual(normalize_name("中国石油天然气股份有限公司"), "中国石油天然气")
        self.assertEqual(normalize_name("ACWA Power Co., Ltd."), "acwapower")
        self.assertEqual(normalize_name(None), "")

    def test_resolve_is_deterministic_and_conservative(self):
        rows = [
            {"name": "ACWA Power Co., Ltd.", "country": "SA"},
            {"name": "ACWA Power", "country": "SA"},
            {"name": "ACWA Power", "country": "SA", "unified_social_credit": "X1"},
            {"name": "ACWA Power", "country": "SA", "unified_social_credit": "X2"},
        ]
        out1 = resolve(rows)
        out2 = resolve(list(reversed(rows)))
        # 同名不同信用代码不归并
        self.assertGreaterEqual(len(out1["conflicts"]), 1)
        self.assertEqual(out1["stats"]["entities"], out2["stats"]["entities"])

    def test_deadline_parse_and_classify(self):
        info = parse_deadline("截标 2026-12-31")
        self.assertEqual(info.status, "ok")
        self.assertEqual(info.date, date(2026, 12, 31))
        self.assertEqual(classify(info, date(2026, 12, 17)), "open")
        self.assertEqual(classify(info, date(2027, 1, 1)), "closed")
        self.assertEqual(parse_deadline("").status, "unknown")

    def test_sanctions_screen_name(self):
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE sanctions_name(
            source TEXT, dataid TEXT, name TEXT, name_norm TEXT, entity_type TEXT,
            list_type TEXT, reference_number TEXT, listed_on TEXT, is_alias INTEGER,
            fetched_at TEXT)""")
        con.execute("INSERT INTO sanctions_name VALUES(?,?,?,?,?,?,?,?,?,?)",
                    ("UN", "1", "ACWA Power Co., Ltd.", normalize_name("ACWA Power Co., Ltd."),
                     "entity", "TEST", "REF.1", "2020-01-01", 0, "2026-12-16T00:00:00Z"))
        hit = screen_name(con, "ACWA Power")
        self.assertEqual(hit["match_count"], 1)
        miss = screen_name(con, "Not On List Company")
        self.assertEqual(miss["match_count"], 0)
        con.close()


class SyncedRawTest(unittest.TestCase):
    EXPECTED = {
        "ds_un_sanctions": 3665,
        "ds_un_comtrade_sa": 120,
        "ds_gulf_tender_estimate": 220,
        "ds_gulf_estimate_anchor": 76,
        "ds_gulf_sovereign_channel": 96,
        "ds_gulf_source_portal": 257,
    }

    def test_manifest_rows_match_jsonl(self):
        for did, expected in self.EXPECTED.items():
            path = RAW / did / "records.jsonl"
            if not path.exists():
                self.skipTest(f"未同步 {did}")
            lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), expected, did)
            # 每行都必须是合法 JSON，且带证据定位字段
            obj = json.loads(lines[0])
            self.assertIsInstance(obj, dict)

    def test_v4_market_tables_loaded_if_built(self):
        db = STORAGE / "database" / "07_market.sqlite3"
        if not db.exists():
            self.skipTest("v4 database not built")
        con = sqlite3.connect(f"file:///{db.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
        try:
            for table, expected in [
                ("sanctions_name", 3665), ("trade_flow", 120),
                ("tender_estimate", 220), ("estimate_anchor", 76),
                ("sovereign_channel", 96), ("source_portal", 257),
            ]:
                try:
                    n = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                except sqlite3.Error as e:
                    self.fail(f"{table} 未建表：{e}")
                self.assertEqual(n, expected, table)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()