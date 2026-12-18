# -*- coding: utf-8 -*-
"""公告正文解析单测：金额/国别/对手方/标的，全部离线、fixture 驱动。"""
from __future__ import annotations

import unittest
from pathlib import Path

from 数据获取模块.pipeline import docparse

FIX = Path(__file__).resolve().parent / "fixtures"


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class AmountTest(unittest.TestCase):
    def test_extract_amounts_normalizes_units(self):
        amounts = docparse.extract_amounts("合同金额1.2亿美元，另付3,500万元人民币。")
        values = [a["value_mn_usd"] for a in amounts]
        self.assertIn(120.0, values)          # 1.2 亿美元 = 120 百万美元
        self.assertAlmostEqual(4.928, values[1], places=3)   # 3,500 万元 ≈ 4.93

    def test_award_prefers_bid_price_over_project_total(self):
        """中标公告里「项目估算总投资 79.83 亿」不是公司拿到的钱，中标价 4.59 亿才是。"""
        r = docparse.parse_document(text("announcement_contract.txt"), category="中标合同")
        self.assertEqual("4.59 亿元", r["amount_text"])
        self.assertEqual("高", r["amount_confidence"])
        self.assertIn("中标价", r["amount_kind"])

    def test_investment_prefers_total_investment(self):
        r = docparse.parse_document(text("announcement_odi.txt"), category="境外投资")
        self.assertEqual("3.2 亿美元", r["amount_text"])
        self.assertEqual(320.0 * 0.85, round(r["amount_usd_low"], 3))
        self.assertIn(r["amount_kind"], ("投资总额", "项目总投资", "总投资额", "总投资", "投资额"))

    def test_no_amount_returns_none(self):
        r = docparse.parse_document("本次变更不涉及金额。", category="境外投资")
        self.assertIsNone(r["amount_text"])
        self.assertEqual("无", r["amount_confidence"])

    def test_generic_keyword_gives_medium_confidence(self):
        r = docparse.parse_document("本次交易金额约为5,000 万元。", category="其他")
        self.assertEqual("5,000 万元", r["amount_text"])
        self.assertEqual("中", r["amount_confidence"])


class CountryTest(unittest.TestCase):
    def test_destination_sentence(self):
        self.assertEqual(["泰国"], docparse.extract_countries("公司拟在泰国设立全资子公司。"))

    def test_parenthesized_entity_name(self):
        self.assertEqual(["墨西哥"], docparse.extract_countries(
            "全资子公司万朗磁塑集团（墨西哥）有限公司近日收到决定。"))

    def test_registered_address_and_west_africa(self):
        self.assertEqual(["英国"], docparse.extract_countries("KMUK 注册地为英国伦敦。"))
        self.assertEqual(["马里"], docparse.extract_countries("公司位于西非马里布谷尼锂矿项目。"))

    def test_china_is_not_overseas(self):
        self.assertEqual([], docparse.extract_countries("本公司在中国境内设立子公司。"))

    def test_odi_fixture_country(self):
        r = docparse.parse_document(text("announcement_odi.txt"), category="境外投资")
        self.assertEqual("赞比亚", r["country"])
        self.assertIn("赞比亚", r["country_all"])


class CounterpartyAndSubjectTest(unittest.TestCase):
    def test_counterparty_from_signature_sentence(self):
        r = docparse.parse_document(text("announcement_odi.txt"), category="境外投资")
        self.assertIsNotNone(r["counterparty"])
        self.assertIn("赞比亚发展署", r["counterparty"])

    def test_counterparty_label(self):
        self.assertEqual("国家电网有限公司",
                         docparse.extract_counterparty("交易对方：国家电网有限公司，合同金额1亿元。"))

    def test_subject_from_title_or_body(self):
        r = docparse.parse_document(text("announcement_contract.txt"), category="中标合同")
        self.assertIsNotNone(r["subject"])
        self.assertLessEqual(len(r["subject"]), 50)


class FlattenTest(unittest.TestCase):
    def test_line_breaks_are_joined(self):
        self.assertEqual("在赞比亚设立子公司", docparse.flatten("在赞比\n亚设立子\n公司"))

    def test_fullwidth_space_removed(self):
        self.assertEqual("中标价：4.59亿元", docparse.flatten("中标价：\u30004.59亿元"))


if __name__ == "__main__":
    unittest.main()