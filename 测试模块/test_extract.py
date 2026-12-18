# -*- coding: utf-8 -*-
"""抽取层的口径测试：这些用例就是"为什么这条公告被收/被丢"的书面定义。"""
import unittest

from 数据分析模块.core.extract import (
    WEAK_ONLY, amount_of, classify, find_countries, find_region, is_noise, is_overseas,
    sector_of, title_signature,
)


class CountryTest(unittest.TestCase):
    def test_indonesia_not_split_into_india(self):
        self.assertEqual(find_countries("印尼雅加达生产基地投产"), ["印度尼西亚"])
        self.assertEqual(find_countries("印度尼西亚镍矿项目"), ["印度尼西亚"])
        # 只有"印度"时才命中印度
        self.assertEqual(find_countries("印度古吉拉特邦工厂"), ["印度"])

    def test_inner_mongolia_is_not_mongolia(self):
        self.assertEqual(find_countries("内蒙古伊利乳业扩产"), [])
        self.assertEqual(find_countries("蒙古国乌兰巴托代表处"), ["蒙古"])

    def test_multi_country_and_dedupe(self):
        got = find_countries("沙特与阿联酋联合项目")
        self.assertEqual(sorted(got), sorted(["沙特阿拉伯", "阿联酋"]))

    def test_region(self):
        self.assertEqual(find_region("中东区域总部设立"), "中东")
        self.assertEqual(find_region("东南亚生产基地"), "东南亚")

    def test_listing_venue_is_not_a_market(self):
        # 联交所是上市地，由 ingest.announce.probe_title 剥离；此处验证源头确实会命中
        self.assertIn("中国香港", find_countries("香港联合交易所有限公司上市规则"))


class NoiseGateTest(unittest.TestCase):
    def test_ir_and_rating_docs_are_noise(self):
        for title in ("投资者关系活动记录表", "2026年跟踪评级报告", "权益分派实施公告",
                      "关于回购股份的进展公告", "重组核查意见", "评估报告摘要"):
            self.assertTrue(is_noise(title), title)

    def test_real_action_is_not_noise(self):
        for title in ("关于在泰国投资建设生产基地的公告", "关于中标沙特NEOM项目的公告"):
            self.assertFalse(is_noise(title), title)


class ActionTest(unittest.TestCase):
    def _actions(self, title):
        return [a["action"] for a in classify(title)]

    def test_award_beats_contract(self):
        acts = self._actions("关于签署沙特项目中标合同的公告")
        self.assertIn("award", acts)
        self.assertIn("contract", acts)

    def test_option_grant_is_not_award(self):
        # 「授予」曾把股权激励误判成中标
        self.assertNotIn("award", self._actions("关于2026年股票期权授予完成的公告"))

    def test_holding_change_is_not_ma(self):
        self.assertNotIn("ma", self._actions("关于控股股东股权结构变更的公告"))
        self.assertNotIn("ma", self._actions("关于为控股子公司提供担保的进展公告"))

    def test_bond_servicing_is_noise(self):
        self.assertTrue(is_noise("2025年公司债券2026年付息公告"))

    def test_invest_and_build(self):
        self.assertIn("invest", self._actions("关于对外投资设立香港子公司的公告"))
        self.assertIn("build", self._actions("泰国工厂项目开工"))
        self.assertIn("operate", self._actions("越南基地一期投产"))

    def test_weak_actions_flagged(self):
        self.assertEqual(WEAK_ONLY, {"contract", "invest", "build", "operate"})

    def test_regulator_approval_is_not_risk(self):
        """获得境外监管机构授权/牌照是利好准入，不是司法风险。"""
        self.assertNotIn("risk", self._actions("关于境外子公司获得英国金融行为监管局授权的公告"))

    def test_real_risk_words_still_hit(self):
        for t in ("关于公司涉及重大诉讼的公告", "关于收到监管问询函的公告",
                  "关于公司被立案调查的公告", "关于部分资产被查封的公告"):
            self.assertIn("risk", self._actions(t), t)

    def test_company_name_does_not_create_actions(self):
        """「建设银行」「中国建筑」名字里的建设/建筑不该把证券事务读成开工。"""
        self.assertNotIn("build", self._actions("关于赎回境外二级资本债券的公告"))


class OverseasGateTest(unittest.TestCase):
    def test_overseas_by_words(self):
        self.assertTrue(is_overseas("关于海外子公司获得订单的公告"))
        self.assertTrue(is_overseas("境外投资备案完成"))

    def test_overseas_by_country_only(self):
        self.assertTrue(is_overseas("关于在泰国设立子公司的公告"))

    def test_domestic_is_not_overseas(self):
        self.assertFalse(is_overseas("关于与苏州市吴中区人民政府签订合作框架协议的公告"))
        self.assertFalse(is_overseas("关于公司债券付息的公告"))

    def test_global_is_not_overseas(self):
        # 「全球」太泛，已从强出海词中移除，避免"全球领先"这类表述误判
        self.assertFalse(is_overseas("公司荣获全球领先供应商称号"))


class AmountAndSectorTest(unittest.TestCase):
    def test_programme_ceiling_is_not_deal_value(self):
        """「400 亿美元中期票据计划」是额度不是成交额，不能进敞口。"""
        from 数据获取模块.ingest.announce import _parse

        class FakeConn:
            def execute(self, *a, **k):
                class R:
                    def fetchone(self_inner):
                        return None
                return R()

            def commit(self):
                pass

        rec = {"ann_id": "x", "sec_code": "601988", "sec_name": "中国银行",
               "title": "关于通过迪拜分行发行400亿美元中期票据计划下票据的公告",
               "published_at": "2026-12-04 00:00:00", "column": "hke", "via": "test"}
        p = _parse(FakeConn(), rec)
        self.assertIsNotNone(p)
        self.assertEqual(p["amount_scope"], "programme")
        self.assertIsNone(p["amount_high"])
        self.assertEqual(p["amount_text"], "400亿美元")
    def test_amount_parsing(self):
        low, high, cur = amount_of("签署沙特项目合同，金额约12.5亿美元")
        self.assertIsNotNone(low)
        self.assertGreaterEqual(high, low)
        self.assertTrue(cur)

    def test_no_amount_returns_none(self):
        low, high, cur = amount_of("关于签署战略合作框架协议的公告")
        self.assertIsNone(low)

    def test_sector(self):
        self.assertEqual(sector_of("海水淡化厂EPC项目"), "水务环保")
        self.assertEqual(sector_of("光伏电站并网"), "电力能源")
        self.assertEqual(sector_of("铜矿选矿厂"), "矿业资源")

    def test_title_signature_collapses_boilerplate(self):
        a = title_signature("关于对外投资设立香港子公司的公告")
        b = title_signature("关于对外投资设立香港子公司的公告（修订版）")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()