# -*- coding: utf-8 -*-
"""采集层解析器单测：纯函数、离线、fixture 驱动。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from 数据获取模块.pipeline.parsers import (canon_region, cninfo_records, f10_holders_record,
                                      f10_org_record, f10_region_record, merge_cninfo,
                                      strip_em)

FIX = Path(__file__).resolve().parent / "fixtures"
META = {"url": "http://example.invalid/x", "status": 200,
        "captured_at": "2026-12-16T10:00:00+08:00", "sha256": "a" * 64, "bytes": 1}


def page(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class CninfoParserTest(unittest.TestCase):
    def test_each_announcement_becomes_one_record_with_meta(self):
        recs = cninfo_records(page("cninfo_page.json"), keyword="境外投资", meta=META)
        self.assertEqual(2, len(recs))
        self.assertEqual({"announcement", "meta", "keywords"}, set(recs[0]))
        self.assertEqual(["境外投资"], recs[0]["keywords"])
        self.assertEqual(META["sha256"], recs[0]["meta"]["sha256"])

    def test_missing_announcement_id_is_skipped(self):
        data = {"announcements": [{"secName": "无 ID"}, {"announcementId": "1"}]}
        recs = cninfo_records(data, keyword="出海", meta=META)
        self.assertEqual(1, len(recs))

    def test_merge_by_announcement_unions_keywords(self):
        a = {"announcement": {"announcementId": "1", "secName": "A"}, "meta": META,
             "keywords": ["境外投资"]}
        b = {"announcement": {"announcementId": "1", "secName": "A"}, "meta": META,
             "keywords": ["对外投资"]}
        merged = merge_cninfo([a, b])
        self.assertEqual(1, len(merged))
        self.assertEqual(["境外投资", "对外投资"], merged[0]["keywords"])

    def test_merge_accepts_legacy_singular_keyword(self):
        """历史落盘用 ``keyword``（单数）：接管时必须也能合并，否则会丢关键词、改证据哈希。"""
        legacy = {"announcement": {"announcementId": "1"}, "meta": META, "keyword": "对外投资"}
        merged = merge_cninfo([legacy])
        self.assertEqual(["对外投资"], merged[0]["keywords"])

    def test_strip_em_removes_highlight_tags(self):
        self.assertEqual("关于境外投资的公告", strip_em("关于<em>境外投资</em>的公告"))


class F10ParserTest(unittest.TestCase):
    def test_org_record_keeps_secucode_and_meta(self):
        rec = f10_org_record("000001.SZ", page("f10_org_page.json"), META)
        self.assertEqual("000001.SZ", rec["secucode"])
        self.assertEqual("平安银行股份有限公司", rec["record"]["ORG_NAME"])
        self.assertEqual(META, rec["meta"])

    def test_org_record_returns_none_on_empty(self):
        self.assertIsNone(f10_org_record("000001.SZ", {"result": {"data": []}}, META))

    def test_holders_keep_only_latest_period(self):
        rec = f10_holders_record("000001.SZ", page("f10_holders_page.json"), META)
        self.assertEqual("2025-09-30", rec["end_date"])
        self.assertEqual(2, len(rec["holders"]))
        self.assertTrue(all(h["END_DATE"].startswith("2025-09-30") for h in rec["holders"]))

    def test_region_keeps_requested_periods_and_skips_other_sections(self):
        rec = f10_region_record("000001.SZ", page("f10_region_page.json"), META, periods=2)
        self.assertEqual(["2025-09-30", "2025-06-30"], rec["periods"])
        names = {i["item_name"] for i in rec["items"]}
        self.assertNotIn("零售金融业务", names)      # MAINOP_TYPE=1 不是分地区
        self.assertEqual(3, len(rec["items"]))       # 2025-09-30 只有 1 行、2025-06-30 两行
        overseas = [i for i in rec["items"] if i["is_foreign"] == 1]
        self.assertEqual({"境外", "中国香港"}, {i["item_name"] for i in overseas})

    def test_region_one_period_only(self):
        rec = f10_region_record("000001.SZ", page("f10_region_page.json"), META, periods=1)
        self.assertEqual(["2025-09-30"], rec["periods"])
        self.assertEqual(1, len(rec["items"]))


class RegionCanonTest(unittest.TestCase):
    def test_overseas_keywords(self):
        for name, code in [("境外", "OVERSEAS"), ("中国香港", "HK"), ("美国", "US"),
                           ("东南亚", "SEA"), ("非洲", "AF")]:
            self.assertEqual((code, 1), canon_region(name))

    def test_domestic_city_is_not_overseas(self):
        """历史 bug：西安/上海/南区被误判为境外，导致假境外收入。"""
        for name in ("西安", "上海", "南区", "华东地区", "本省"):
            code, foreign = canon_region(name)
            self.assertNotEqual(1, foreign, f"{name} 不应被判为境外（code={code}）")

    def test_unknown_keeps_original_text(self):
        code, foreign = canon_region("火星基地")
        self.assertEqual("火星基地", code)
        self.assertIsNone(foreign)


if __name__ == "__main__":
    unittest.main()