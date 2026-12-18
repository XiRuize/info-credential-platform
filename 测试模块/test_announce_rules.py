# -*- coding: utf-8 -*-
"""公告规则的回归测试：这些是"曾经错判过"的具体案例，防止改规则时复发。"""
import unittest

from 数据获取模块.ingest.announce import PRIORITY, probe_title
from 数据分析模块.core.demand import COUNTRY_PROFILE, DEFAULT_PROFILE
from 数据分析模块.core.progress import NEXT_STEP, WATCH


class ProbeTitleTest(unittest.TestCase):
    def test_strip_regulatory_prefix(self):
        self.assertEqual(probe_title("海外监管公告 - 关于对外投资设立香港子公司的公告"),
                         "关于对外投资设立香港子公司的公告")
        self.assertEqual(probe_title("境外监管公告：关于签署沙特项目合同的公告"),
                         "关于签署沙特项目合同的公告")

    def test_strip_listing_venue(self):
        got = probe_title("截至2026年6月30日止六个月之中期业绩（香港联合交易所有限公司上市规则）")
        self.assertNotIn("香港", got)

    def test_keep_business_hongkong(self):
        got = probe_title("关于在香港设立全资子公司的公告")
        self.assertIn("香港", got)

    def test_idempotent(self):
        t = "海外监管公告 - 海外监管公告 - 关于在越南设立子公司的公告"
        self.assertEqual(probe_title(probe_title(t)), probe_title(t))


class PriorityTest(unittest.TestCase):
    def test_priority_covers_all_actions(self):
        self.assertEqual(PRIORITY[0], "award")
        self.assertEqual(PRIORITY[-1], "risk")
        for a in ("award", "ma", "invest", "contract", "build", "operate", "finance", "patent", "risk"):
            self.assertIn(a, PRIORITY)

    def test_award_before_contract(self):
        self.assertLess(PRIORITY.index("award"), PRIORITY.index("contract"))

    def test_risk_last(self):
        # 一条同时含"中标"与"诉讼"的标题应判为中标，不是风险
        for a in PRIORITY[:-1]:
            self.assertLess(PRIORITY.index(a), PRIORITY.index("risk"))


class ProfileTest(unittest.TestCase):
    def test_country_profiles_have_all_lines(self):
        lines = {"settlement", "fx", "trade_finance", "cash_mgmt", "ma_project", "guarantee"}
        for country, prof in COUNTRY_PROFILE.items():
            self.assertTrue(lines.issubset(set(prof["mult"])), country)
            self.assertTrue(prof["why"], country)

    def test_default_profile_is_neutral(self):
        for v in DEFAULT_PROFILE["mult"].values():
            self.assertEqual(v, 1.0)


class StageCopyTest(unittest.TestCase):
    def test_every_stage_has_next_step_and_watch(self):
        for s in ("S0", "S1", "S2", "S3", "S4", "S5"):
            self.assertIn(s, NEXT_STEP)
            self.assertTrue(NEXT_STEP[s][1])
            self.assertTrue(WATCH[s])


if __name__ == "__main__":
    unittest.main()