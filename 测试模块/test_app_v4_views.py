# -*- coding: utf-8 -*-
"""v4 多模态视图契约测试：出海意愿（OEI/ODR/OCC）、三流（物流/资金流/信息流）、
供应链链条、企业关联图谱 —— 快照 / API 与 数据库 / 分析产物 CSV 的实时对账。

所有期望值在测试运行时从 数据存储模块/database 与 数据分析模块/分析产物/企业出海识别/out 现查，
不写死任何业务数字；数据缺失时整组跳过。
"""
import csv
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from 数据分析模块.app import queries as Q
from 数据分析模块.app.db import db_exists, open_v4
from 数据分析模块.app.export import build_snapshot
from 数据分析模块.app.serve import make_server

ROOT = Path(__file__).resolve().parents[1]
WEB_V4 = ROOT / "前端模块" / "v4"
OUT_DIR = ROOT / "数据分析模块" / "分析产物" / "企业出海识别" / "out"
SCORES_CSV = OUT_DIR / "企业出海评分_全量.csv"
VALIDATION_JSON = OUT_DIR / "校验结果.json"


def _get_json(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=120) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


@unittest.skipUnless(db_exists() and SCORES_CSV.exists(), "v4 warehouse / OEI scores not built")
class ViewsV4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = build_snapshot()
        cls.ent = cls.snap["enterprise"]
        cls.flows = cls.snap["flows"]
        cls.chain = cls.snap["supply_chain"]
        cls.httpd = make_server("127.0.0.1", 0)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    # ------------------------------------------------------------ snapshot schemas
    def test_snapshot_has_new_payloads(self):
        for key, schema in (("enterprise", "compass.v4.enterprise/1"),
                            ("flows", "compass.v4.flows/1"),
                            ("supply_chain", "compass.v4.chain/1")):
            self.assertIn(key, self.snap)
            self.assertEqual(self.snap[key]["schema"], schema)
        with open_v4() as con:
            n_chokepoint = con.execute(
                "SELECT COUNT(DISTINCT chokepoint_id) FROM chain.chokepoint_daily").fetchone()[0]
            n_comm = con.execute(
                "SELECT COUNT(DISTINCT commodity_zh) FROM chain.commodity_trade_flow "
                "WHERE reporter='China' AND period='2025'").fetchone()[0]
        self.assertEqual(len(self.flows["logistics"]["chokepoints"]), n_chokepoint)
        self.assertEqual(len(self.chain["commodities"]), n_comm)
        keys = [c["key"] for c in self.chain["commodities"]]
        self.assertEqual(len(keys), len(set(keys)), "supply_chain commodity keys must be unique")

    # ------------------------------------------------------------ enterprise / OEI
    def test_enterprise_payload_matches_csv_and_db(self):
        rows = self.ent["rows"]
        with open(SCORES_CSV, encoding="utf-8-sig", newline="") as fh:
            csv_rows = list(csv.DictReader(fh))
        self.assertEqual(self.ent["source"]["csv_rows"], len(csv_rows))
        self.assertEqual(len(rows), len(csv_rows))
        self.assertEqual(self.ent["summary"]["n"], len(rows))

        # 战略分类计数与 rows 一致
        strat = Counter(r.get("strategy") for r in rows.values())
        self.assertEqual(sum(s["n"] for s in self.ent["summary"]["strategy"]), len(rows))
        for s in self.ent["summary"]["strategy"]:
            self.assertEqual(s["n"], strat[s["name"]])

        # 收敛效度字段来自 校验结果.json 且非空
        with open(VALIDATION_JSON, encoding="utf-8-sig") as fh:
            vj = json.load(fh)
        v = self.ent["summary"]["validation"]
        for k in ("auc_norev_vs_overseas_ratio10pct", "auc_nobeh_vs_has_overseas_signal",
                  "auc_nodeal_vs_has_inv_doc", "positives_ratio10", "positives_signal",
                  "positives_inv_doc"):
            self.assertIsNotNone(v[k], k)
            self.assertEqual(v[k], vj[k], k)

        # 口径计数现算
        self.assertEqual(self.ent["summary"]["counts"]["with_overseas_revenue"],
                         sum(1 for r in rows.values() if (r.get("overseas_ratio") or 0) > 0))

        # 榜单按 OEI 降序且与 rows 一致
        top = self.ent["top"]["oei"]
        self.assertEqual(len(top), 50)
        vals = [rows[cid]["oei"] for cid in top]
        self.assertEqual(vals, sorted(vals, reverse=True))
        self.assertEqual(top[0], max(rows, key=lambda k: rows[k]["oei"] or -1))

        # CSV 与 payload 同一公司口径一致（数值 + 名称）
        with open_v4() as con:
            by_cid = {r["company_id"]: dict(r) for r in con.execute("SELECT company_id, secucode, name FROM company_360")}
        top_meta = by_cid[top[0]]
        top_csv = next(r for r in csv_rows if r["secucode"] == top_meta["secucode"])
        self.assertAlmostEqual(rows[top[0]]["oei"], float(top_csv["oei"]), places=2)
        self.assertEqual(rows[top[0]]["name"], top_meta["name"])
        self.assertTrue(rows[top[0]]["industry_l1"])

    def test_enterprise_api_and_company_detail(self):
        status, data = _get_json(self.base, "/api/v4/enterprise")
        self.assertEqual(status, 200)
        self.assertEqual(data["schema"], "compass.v4.enterprise/1")
        self.assertEqual(len(data["rows"]), len(self.ent["rows"]))

        cid = self.ent["top"]["oei"][0]
        status, one = _get_json(self.base, "/api/v4/enterprise/" + urllib.parse.quote(cid, safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(one["company_id"], cid)
        self.assertAlmostEqual(one["score"]["oei"], self.ent["rows"][cid]["oei"], places=2)
        self.assertEqual(len(one["oei_parts"]), len(self.ent["method"]["oei_parts"]))
        self.assertTrue(all("value" in p and "max" in p for p in one["oei_parts"]))
        status, _ = _get_json(self.base, "/api/v4/enterprise/" + urllib.parse.quote("CN:NOTEXIST", safe=""))
        self.assertEqual(status, 404)

        with open_v4() as con:
            detail = Q.company_detail(con, cid)
        self.assertIsNotNone(detail.get("enterprise_score"))
        self.assertAlmostEqual(detail["enterprise_score"]["score"]["oei"], self.ent["rows"][cid]["oei"], places=2)

    # ------------------------------------------------------------ flows (三流)
    def test_flows_logistics_matches_db(self):
        log = self.flows["logistics"]
        with open_v4() as con:
            n_ports = con.execute("SELECT COUNT(*) FROM chain.port_master").fetchone()[0]
            n_chk = con.execute("SELECT COUNT(DISTINCT chokepoint_id) FROM chain.chokepoint_daily").fetchone()[0]
        self.assertEqual(log["summary"]["ports_total"], n_ports)
        self.assertEqual(log["summary"]["chokepoints_total"], n_chk)
        self.assertEqual(len(log["chokepoints"]), n_chk)
        for c in log["chokepoints"]:
            for k in ("id", "name", "date", "total", "change_pct"):
                self.assertIn(k, c)
        self.assertTrue(log["freight_routes"])
        self.assertTrue(log["ports_top"])
        self.assertTrue(1 <= len(log["lpi_top"]) <= 10)

    def test_flows_capital_matches_db(self):
        cap = self.flows["capital"]
        cb = cap["crossborder"]
        fxset = cap["fx_settlement"]
        with open_v4() as con:
            period = con.execute(
                "SELECT MAX(period) FROM market.region_flow_month WHERE dataset_id='ds_safe_crossborder_region'"
            ).fetchone()[0]
            n_periods = con.execute(
                "SELECT COUNT(DISTINCT period) FROM market.region_flow_month "
                "WHERE dataset_id='ds_safe_crossborder_region'").fetchone()[0]
            n_regions = con.execute(
                "SELECT COUNT(DISTINCT region) FROM market.region_flow_month "
                "WHERE dataset_id='ds_safe_crossborder_region' AND period=?", (period,)).fetchone()[0]
            n_items = con.execute(
                "SELECT COUNT(DISTINCT item) FROM market.region_flow_month "
                "WHERE dataset_id='ds_safe_crossborder_region' AND period=?", (period,)).fetchone()[0]
            sum_income = con.execute(
                "SELECT SUM(value) FROM market.region_flow_month WHERE dataset_id='ds_safe_crossborder_region' "
                "AND period=? AND section='收入'", (period,)).fetchone()[0]
            n_odi = con.execute("SELECT COUNT(*) FROM odi.odi_event").fetchone()[0]
            n_tender = con.execute("SELECT COUNT(*) FROM signal.tender").fetchone()[0]
            n_timeline = con.execute("SELECT COUNT(*) FROM outbound_timeline").fetchone()[0]
            n_policy = con.execute("SELECT COUNT(*) FROM chain.policy_state").fetchone()[0]
        self.assertEqual(cb["period"], period)
        self.assertEqual(len(cb["regions"]), n_regions)
        self.assertEqual(len(cb["items"]), n_items)
        self.assertEqual(len(cb["series"]), n_periods)
        self.assertEqual(cb["series"][-1]["ym"], period)
        # 分地区合计 ≈ 项目结构合计（同一口径的两种切分，四舍五入容差 1 亿美元）
        self.assertAlmostEqual(sum(r["income"] for r in cb["regions"]),
                               sum(i["income"] for i in cb["items"]), delta=1.0)
        self.assertAlmostEqual(sum(r["income"] for r in cb["regions"]), sum_income, delta=1.0)
        self.assertEqual(len(cap["fx"]["majors"]), 11)
        self.assertEqual(fxset["period"], "2026-CUM")
        self.assertTrue(cap["rates"]["shibor"])
        self.assertTrue(cap["rates"]["lpr"])
        self.assertEqual(cap["odi"]["total_events"], n_odi)

        info = self.flows["info"]
        self.assertEqual(sum(x["n"] for x in info["timeline_monthly"]), n_timeline)
        self.assertEqual(info["tenders"]["total"], n_tender)
        self.assertEqual(len(info["policy"]["states"]), n_policy)
        self.assertTrue(info["country_pivot"])
        self.assertTrue(info["policy"]["recent"])

    # ------------------------------------------------------------ supply chain
    def test_supply_chain_matches_db(self):
        comms = self.chain["commodities"]
        self.assertEqual(len(comms), 12)
        with open_v4() as con:
            for c in comms:
                self.assertTrue(c["hs6"], c["name"])
                self.assertTrue(c["industries"], c["name"])
                self.assertTrue(c["import_partners"], c["name"])
                world = con.execute(
                    "SELECT SUM(value_usd) FROM chain.commodity_trade_flow "
                    "WHERE reporter='China' AND period='2025' AND commodity_zh=? AND flow_desc='进口' "
                    "AND partner='World'", (c["name"],)).fetchone()[0]
                self.assertIsNotNone(world, c["name"])
                self.assertAlmostEqual(c["import_usd"], world, delta=1.0, msg=c["name"])
                shares = [p["share"] for p in c["import_partners"]]
                self.assertTrue(all(s is not None and 0 <= s <= 1.0 for s in shares), c["name"])
                self.assertLessEqual(sum(shares), 1.02, c["name"])
                self.assertEqual(shares, sorted(shares, reverse=True), c["name"])
                if c.get("policy"):
                    row = con.execute(
                        "SELECT current_code FROM chain.policy_state WHERE policy_key=?",
                        (c["policy"]["policy_key"],)).fetchone()
                    self.assertIsNotNone(row, c["name"])
                    self.assertEqual(c["policy"]["state_code"], row[0])
                if c["industries"]:
                    q = "SELECT COUNT(*) FROM company_360 WHERE industry_l1 IN (%s)" % ",".join("?" * len(c["industries"]))
                    n = con.execute(q, c["industries"]).fetchone()[0]
                    self.assertEqual(c["companies"]["count"], n, c["name"])
                for p in c["logistics"]["partner_ports"]:
                    self.assertTrue(p.get("country") and p.get("port"))

    # ------------------------------------------------------------ graph
    def test_company_graph_api_integrity(self):
        cid = self.ent["top"]["oei"][0]
        status, g = _get_json(self.base, "/api/v4/graph/company/" + urllib.parse.quote(cid, safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(g["schema"], "compass.v4.graph/1")
        self.assertEqual(g["center"]["id"], "co:" + cid)
        ids = [n["id"] for n in g["nodes"]]
        self.assertEqual(len(ids), len(set(ids)), "node ids must be unique")
        self.assertIn("co:" + cid, ids)
        kinds = {"company", "shareholder", "country", "industry", "executive"}
        for n in g["nodes"]:
            self.assertIn(n["kind"], kinds)
            self.assertTrue(n["label"])
            self.assertTrue(n["detail"]["rows"], n["id"])
            self.assertNotIn("香港中央结算", n["label"])
            self.assertNotIn("HKSCC", n["label"].upper())
            self.assertNotIn("NOMINEES", n["label"].upper())
        for e in g["edges"]:
            self.assertIn(e["source"], ids)
            self.assertIn(e["target"], ids)
            self.assertTrue(e["kind"])
        self.assertLessEqual(len(g["nodes"]), 24)

        # 候选前 5 里至少有一家能画出关联（节点 > 1）
        found = False
        for cand in self.ent["top"]["oei"][:5]:
            st, gg = _get_json(self.base, "/api/v4/graph/company/" + urllib.parse.quote(cand, safe="") + "?limit=6")
            if st == 200 and len(gg["nodes"]) > 1:
                found = True
                break
        self.assertTrue(found, "at least one top company should have a non-trivial ego graph")

        status, _ = _get_json(self.base, "/api/v4/graph/company/" + urllib.parse.quote("CN:NOTEXIST", safe=""))
        self.assertEqual(status, 404)

    # ------------------------------------------------------------ frontend contract
    def test_frontend_new_views_present(self):
        app_js = (WEB_V4 / "app.js").read_text(encoding="utf-8")
        css = (WEB_V4 / "style.css").read_text(encoding="utf-8")
        html = (WEB_V4 / "index.html").read_text(encoding="utf-8")
        for route in ("enterprise", "flows", "chain", "graph"):
            self.assertIn("['%s'" % route, app_js, route)
        for fn in ("renderEnterprise", "renderFlows", "renderChain", "renderGraph"):
            self.assertIn("function " + fn, app_js, fn)
        self.assertIn("/api/v4/graph/company/", app_js)
        self.assertIn("enterpriseCardHtml", app_js)
        for cls in ("x-chain", "x-svg", "x-node", "x-graph-layout"):
            self.assertIn(cls, app_js.replace("x-node-", ""))
        for cls in (".x-chain", ".x-svg", ".x-node", ".x-graph-layout"):
            self.assertIn(cls, css)
        low = (app_js + html).lower()
        self.assertNotIn("cdn.", low)
        self.assertNotIn("unpkg.com", low)
        self.assertNotIn("jsdelivr", low)
        self.assertIn("app.js", html)


if __name__ == "__main__":
    unittest.main()