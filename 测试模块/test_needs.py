# -*- coding: utf-8 -*-
import unittest

from 数据分析模块.core.needs import build_needs, entity_heat, normalize_existing_needs, need_index


class NeedsTest(unittest.TestCase):
    def test_direction_and_estimated_exposure(self):
        rows = build_needs("电力工程/水利建设", "S2", 2160.0, 2160.0)
        by = {r["product_line"]: r for r in rows}
        self.assertEqual(len(rows), 6)
        self.assertIn("guarantee", by)
        self.assertEqual(by["ma_project"]["est_low_usd"], round(2160 * .30, 3))
        self.assertLessEqual(by["ma_project"]["strength"], 100)
        self.assertGreaterEqual(by["ma_project"]["strength"], 10)
        self.assertTrue(all(r["is_estimate"] == 1 for r in rows))

    def test_missing_amount_stays_missing(self):
        rows = build_needs("创新药", "S2", None, None)
        by = {r["product_line"]: r for r in rows}
        self.assertIsNone(by["ma_project"]["est_low_usd"])
        self.assertEqual(by["settlement"]["strength"] > 0, True)

    def test_legacy_unit_conversion(self):
        rows = normalize_existing_needs([
            {"line": "guarantee", "strength": 18, "est_low_usd": 5.44, "est_high_usd": 10.19, "basis": "x"},
            {"line": "settlement", "strength": 18, "est_low_usd": 67.94, "est_high_usd": 67.94, "basis": "y"},
        ])
        by = {r["product_line"]: r for r in rows}
        self.assertEqual(by["guarantee"]["est_low_usd"], 544.0)
        self.assertEqual(by["settlement"]["est_high_usd"], 6794.0)
        self.assertEqual(len(rows), 6)

    def test_heat_is_bounded(self):
        rows = build_needs("工程", "S2", 1000, 1000)
        self.assertGreater(need_index(rows), 0)
        self.assertTrue(0 <= entity_heat(rows, "S2", 1000, "高") <= 100)


if __name__ == "__main__":
    unittest.main()
