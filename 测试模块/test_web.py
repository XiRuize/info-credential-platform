# -*- coding: utf-8 -*-
import json
import unittest
from pathlib import Path

from 数据分析模块.core.config import SNAPSHOT_PATH, WEB_OUT


@unittest.skipUnless(Path(WEB_OUT).exists(), "web has not been exported yet")
class WebTest(unittest.TestCase):
    def test_single_file_has_no_placeholders(self):
        html = Path(WEB_OUT).read_text(encoding="utf-8")
        self.assertNotIn("__COMPASS_SNAPSHOT__", html)
        self.assertNotIn("__COMPASS_JS__", html)
        self.assertNotIn("__COMPASS_CSS__", html)
        self.assertIn("Global Reach Intelligence", html)
        self.assertIn('id="globalSearch"', html)

    def test_snapshot_contract(self):
        snap = json.loads(Path(SNAPSHOT_PATH).read_text(encoding="utf-8"))
        for key in ("meta", "overview", "entities", "signals", "tenders", "wealth", "contacts",
                    "ecosystem", "research", "tools", "evidence"):
            self.assertIn(key, snap)
        self.assertTrue(snap["meta"]["chain"]["ok"])
        self.assertLessEqual(snap["tenders"]["shown"], snap["tenders"]["total"])
        self.assertGreater(snap["overview"]["kpis"]["signals"], 0)
        t = snap["tenders"]["rows"][0]
        for f in ("tender_id", "country", "title", "evidence_id"):
            self.assertIn(f, t)

    def test_v3_blocks_present(self):
        """新视图依赖的块必须在快照里，且结构可渲染（不是 None / 字符串）。"""
        snap = json.loads(Path(SNAPSHOT_PATH).read_text(encoding="utf-8"))
        blocks = {
            "announcements": dict, "registry": dict, "crawls": dict, "progress": dict,
            "demand": dict, "risk": dict, "overseas": dict, "patents": dict,
            "jobs": dict, "mdb": dict, "opportunities": dict, "lineage": dict,
        }
        for key, kind in blocks.items():
            self.assertIn(key, snap)
            self.assertIsInstance(snap[key], kind, key)
        self.assertIsInstance(snap["announcements"]["items"], list)
        self.assertIsInstance(snap["announcements"]["facets"]["action"], list)
        self.assertGreater(len(snap["progress"]["funnel"]), 5)
        self.assertGreater(len(snap["lineage"]["datasets"]), 10)
        # 信源健康页要能显示真实探针/入库信息
        reg = snap["registry"]["items"]
        self.assertTrue(all("status" in r and "grade" in r for r in reg))
        self.assertGreater(len(reg), 15)


if __name__ == "__main__":
    unittest.main()
