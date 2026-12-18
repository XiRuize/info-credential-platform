# -*- coding: utf-8 -*-
"""聚合序列折叠单测：分组、排序、年度累计、证据载荷。"""
from __future__ import annotations

import unittest

from 数据获取模块.pipeline.series import build_series, evidence_payload, period_sort_key


def rec(region: str, section: str, item: str, period: str, value: float, ref: str = "2026.xlsx#1月!A6"):
    return {"dataset_id": "ds_x", "source_url": "https://example.invalid/a.xlsx",
            "captured_at": "2026-12-16T17:23:50+08:00", "raw_sha256": "a" * 64,
            "raw_ref": ref, "title": "t",
            "fields": {"region": region, "region_raw": region + "市", "section": section,
                       "item": item, "period": period, "value": value, "unit": "亿美元"}}


class BuildSeriesTest(unittest.TestCase):
    def test_groups_by_region_section_item(self):
        series = build_series([rec("北京", "收入", "经常账户", "2026-01", 1.0),
                               rec("北京", "收入", "经常账户", "2026-02", 2.0),
                               rec("天津", "收入", "经常账户", "2026-01", 3.0)], dataset_id="ds_x")
        self.assertEqual(2, len(series))
        bj = [s for s in series if s["keys"]["region"] == "北京"][0]
        self.assertEqual(2, bj["count"])
        self.assertEqual(["2026-01", "2026-02"], [p["period"] for p in bj["points"]])
        self.assertEqual("2026-01", bj["start"])
        self.assertEqual("2026-02", bj["end"])

    def test_period_order_puts_cum_after_months(self):
        self.assertGreater(period_sort_key("2026-CUM"), period_sort_key("2026-12"))
        self.assertLess(period_sort_key("2025-CUM"), period_sort_key("2026-01"))

    def test_duplicate_period_keeps_last(self):
        series = build_series([rec("北京", "收入", "经常账户", "2026-01", 1.0),
                               rec("北京", "收入", "经常账户", "2026-01", 9.9)], dataset_id="ds_x")
        self.assertEqual(1, series[0]["count"])
        self.assertEqual(9.9, series[0]["points"][0]["value"])

    def test_rows_without_key_or_period_are_dropped(self):
        bad = {"fields": {"region": "", "section": "收入", "item": "经常账户", "period": "2026-01"}}
        no_period = {"fields": {"region": "北京", "section": "收入", "item": "经常账户", "period": ""}}
        self.assertEqual([], build_series([bad, no_period], dataset_id="ds_x"))

    def test_evidence_payload_is_compact_and_traceable(self):
        series = build_series([rec("北京", "收入", "经常账户", "2026-01", 1.0, "2026.xlsx#1月!A6"),
                               rec("北京", "收入", "经常账户", "2026-02", 2.0, "2026.xlsx#2月!A6")],
                              dataset_id="ds_x")
        payload = evidence_payload(series[0])
        self.assertEqual(["2026-01", 1.0, "1月!A6"], payload["points"][0])
        self.assertEqual({"2026.xlsx": "a" * 64}, payload["files"])
        self.assertEqual({"start": "2026-01", "end": "2026-02", "n": 2}, payload["period"])


class DigestSeriesTest(unittest.TestCase):
    """大体量时间序列的「摘要证据」：折叠、排序、首尾样本、摘要可复算。"""

    @staticmethod
    def _rec(currency: str, date: str, value: float) -> dict:
        return {"dataset_id": "ds_x", "source_url": "https://example.invalid/a.html",
                "captured_at": "2026-12-17T17:30:44+08:00", "raw_sha256": "b" * 64,
                "raw_ref": f"originals/p.html#table[date={date},currency={currency}]",
                "fields": {"date": date, "currency": currency, "cny_per_unit": value}}

    def test_groups_sorts_and_digests(self):
        from 数据获取模块.pipeline.series import build_digest_series, digest_payload
        recs = [self._rec("美元", "2020-01-02", 6.9), self._rec("美元", "2020-01-01", 6.8),
                self._rec("欧元", "2020-01-01", 7.6)]
        series = build_digest_series(recs, dataset_id="ds_x", key_fields=("currency",),
                                     period_field="date", value_fields=("cny_per_unit",))
        self.assertEqual(2, len(series))
        usd = [s for s in series if s["keys"]["currency"] == "美元"][0]
        self.assertEqual(["2020-01-01", "2020-01-02"], [p[0] for p in usd["head"]])
        self.assertEqual(2, usd["n"])
        payload = digest_payload(usd)
        self.assertNotIn("points", payload)
        self.assertEqual(64, len(payload["digest"]))

    def test_digest_changes_when_value_changes(self):
        from 数据获取模块.pipeline.series import build_digest_series
        a = build_digest_series([self._rec("美元", "2020-01-01", 6.8)], dataset_id="ds_x",
                                key_fields=("currency",), period_field="date",
                                value_fields=("cny_per_unit",))[0]["digest"]
        b = build_digest_series([self._rec("美元", "2020-01-01", 6.9)], dataset_id="ds_x",
                                key_fields=("currency",), period_field="date",
                                value_fields=("cny_per_unit",))[0]["digest"]
        self.assertNotEqual(a, b)

    def test_daily_and_month_and_cum_ordering(self):
        from 数据获取模块.pipeline.series import period_sort_key
        self.assertLess(period_sort_key("2026-01-31"), period_sort_key("2026-02-01"))
        self.assertLess(period_sort_key("2026M09"), period_sort_key("2026M11"))
        self.assertGreater(period_sort_key("2026-CUM"), period_sort_key("2026-12"))


if __name__ == "__main__":
    unittest.main()