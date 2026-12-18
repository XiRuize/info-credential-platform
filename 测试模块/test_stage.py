# -*- coding: utf-8 -*-
import unittest

from 数据分析模块.core.stage import infer_stage, stage_from_project_status


class StageTest(unittest.TestCase):
    def test_early_intent(self):
        self.assertEqual(infer_stage("公司计划未来五年海外投资超500亿元")[0], "S0")
        self.assertEqual(infer_stage("拟在新加坡设立子公司")[0], "S1")
        self.assertEqual(infer_stage("收购项目获发改委批准，并购推进")[0], "S1")

    def test_order_and_operation(self):
        self.assertEqual(infer_stage("全资子公司签署海外机电工程订单")[0], "S2")
        self.assertEqual(infer_stage("中标印尼地理空间数据项目")[0], "S2")
        self.assertEqual(infer_stage("印尼控股子公司承接铜矿项目合同")[0], "S2")
        self.assertEqual(infer_stage("罗马尼亚工厂开始生产，产能落地")[0], "S4")
        self.assertEqual(infer_stage("首台机组并网发电")[0], "S4")

    def test_planned_operation_is_not_operation(self):
        self.assertEqual(infer_stage("厂房租赁模式计划2027年初投产")[0], "S1")
        self.assertEqual(infer_stage("北美厂房计划2030年交付")[0], "S0")

    def test_project_status_mapping(self):
        self.assertEqual(stage_from_project_status("已签约")[0], "S2")
        self.assertEqual(stage_from_project_status("执行中")[0], "S3")
        self.assertEqual(stage_from_project_status("已移交")[0], "S4")


if __name__ == "__main__":
    unittest.main()
