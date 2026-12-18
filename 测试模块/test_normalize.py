# -*- coding: utf-8 -*-
import unittest

from 数据分析模块.core.normalize import extract_amount_text, parse_amount_usd, parse_date, stable_id


class NormalizeTest(unittest.TestCase):
    def test_parse_date_variants(self):
        self.assertEqual(parse_date("2026-12-07"), "2026-12-07")
        self.assertEqual(parse_date("约2026-12-09(+14天)"), "2026-12-09")
        self.assertEqual(parse_date("2026/1/5"), "2026-01-05")
        self.assertIsNone(parse_date("未注明"))
        self.assertIsNone(parse_date("2026-13-40"))

    def test_parse_money_does_not_infer_from_physical_units(self):
        low, high, cur = parse_amount_usd("签署10GWh储能系统供货协议")
        self.assertIsNone(low)
        self.assertIsNone(high)

    def test_parse_cny_usd_and_ranges(self):
        low, high, cur = parse_amount_usd("合同金额约12.44亿元（含税）")
        self.assertEqual(cur, "CNY")
        self.assertAlmostEqual(high, 12.44e8 / 7.10 / 1e6, places=2)
        low, high, cur = parse_amount_usd("单艘约1亿至1.2亿美元")
        self.assertEqual(cur, "USD")
        self.assertEqual(low, 100.0)
        self.assertEqual(high, 120.0)
        self.assertEqual(extract_amount_text("项目总投资6亿元、公司持股"), "6亿元")

    def test_stable_id(self):
        self.assertEqual(stable_id("x", "a", "b"), stable_id("x", "a", "b"))
        self.assertNotEqual(stable_id("x", "a", "b"), stable_id("x", "a", "c"))


if __name__ == "__main__":
    unittest.main()
