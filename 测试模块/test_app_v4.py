# -*- coding: utf-8 -*-
"""v4 产品与分析层测试：快照 / API 的 KPI 与数据库实时 COUNT(*) 对齐（不写死魔数）。

所有期望值都在测试运行时从 数据存储模块/database 的 v4 库现查得到；
v4 数据库缺失时整组跳过（旧 63 个 v3 契约测试不受影响）。
"""
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from 数据分析模块.app import queries as Q
from 数据分析模块.app.db import DB_FILES, db_exists, open_v4, resolve_db_dir, ro_uri
from 数据分析模块.app.export import build_snapshot, export
from 数据分析模块.app.serve import make_server

ROOT = Path(__file__).resolve().parents[1]
WEB_V4 = ROOT / "前端模块" / "v4"


def _get_json(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


@unittest.skipUnless(db_exists(), "v4 warehouse (数据存储模块/database) not built")
class AppV4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="compass_v4_test_"))
        cls.summary = export(out_dir=cls.tmp, quiet=True)
        cls.snap = build_snapshot()
        cls.httpd = make_server("127.0.0.1", 0, data_dir=cls.tmp)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------ snapshot
    def test_export_files_and_meta(self):
        for name in ("snapshot.json", "snapshot.js", "meta.json"):
            p = self.tmp / name
            self.assertTrue(p.exists(), name)
            self.assertGreater(p.stat().st_size, 0, name)
        meta = json.loads((self.tmp / "meta.json").read_text(encoding="utf-8"))
        manifest = json.loads((resolve_db_dir() / "build_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["source_run_id"], manifest["run_id"])
        self.assertTrue(meta["generated_at"])
        self.assertIn("table_counts", meta)
        self.assertTrue(meta["verify_summary"]["ok"])
        with open_v4() as con:
            live = Q.live_counts(con)
        self.assertEqual(meta["table_counts"]["evidence"], live["evidence"])
        self.assertEqual(meta["table_counts"]["company_stage"], live["company_stage"])
        snap_js = (self.tmp / "snapshot.js").read_text(encoding="utf-8")
        self.assertIn("window.__COMPASS_V4_SNAPSHOT__=", snap_js)
        payload = snap_js.split("window.__COMPASS_V4_SNAPSHOT__=", 1)[1].rstrip().rstrip(";")
        self.assertEqual(json.loads(payload)["overview"]["kpis"], self.snap["overview"]["kpis"])

    def test_snapshot_kpis_equal_db_counts(self):
        kpis = {k["key"]: k["value"] for k in self.snap["overview"]["kpis"]}
        with open_v4() as con:
            expected = {
                "companies": con.execute("SELECT COUNT(*) FROM company_360").fetchone()[0],
                "stage_rows": con.execute("SELECT COUNT(*) FROM intel.company_stage").fetchone()[0],
                "need_scores": con.execute("SELECT COUNT(*) FROM need_matrix").fetchone()[0],
                "signal_events": con.execute("SELECT COUNT(*) FROM outbound_timeline").fetchone()[0],
                "evidence_rows": con.execute("SELECT COUNT(*) FROM evidence.evidence").fetchone()[0],
                "datasets": con.execute("SELECT COUNT(*) FROM evidence.dataset").fetchone()[0],
                "audit_events": con.execute("SELECT COUNT(*) FROM evidence.audit_events").fetchone()[0],
                "shadow_entities": con.execute(
                    "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'"
                ).fetchone()[0],
                "overseas_scale": con.execute(
                    "SELECT COUNT(*) FROM company_360 WHERE overseas_band IS NOT NULL AND overseas_band <> '无'"
                ).fetchone()[0],
            }
        for key, value in expected.items():
            self.assertEqual(kpis[key], value, key)
        # 快照内实体行数与库一致
        with open_v4() as con:
            n_comp = con.execute("SELECT COUNT(*) FROM company_360").fetchone()[0]
            n_need = con.execute("SELECT COUNT(*) FROM need_matrix").fetchone()[0]
            n_time = con.execute("SELECT COUNT(*) FROM outbound_timeline").fetchone()[0]
            n_shadow = con.execute(
                "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'"
            ).fetchone()[0]
        self.assertEqual(len(self.snap["companies"]), n_comp)
        self.assertEqual(len(self.snap["shadows"]), n_shadow)
        self.assertEqual(len(self.snap["needs"]), n_need)
        self.assertEqual(len(self.snap["timeline"]), n_time)
        # 所有需求行标注估算
        self.assertTrue(all(int(n.get("is_estimate", 0)) == 1 for n in self.snap["needs"]))

    def test_snapshot_distributions_equal_db(self):
        with open_v4() as con:
            stage = dict(con.execute(
                "SELECT stage, COUNT(*) FROM company_360 GROUP BY stage"
            ).fetchall())
            band = dict(con.execute(
                "SELECT COALESCE(overseas_band,'__MISSING__'), COUNT(*) FROM company_360 GROUP BY 1"
            ).fetchall())
        ov = self.snap["overview"]
        self.assertEqual({x["stage"]: x["n"] for x in ov["stage_funnel"]["items"]}, stage)
        self.assertEqual(ov["stage_funnel"]["total"], sum(stage.values()))
        self.assertEqual({x["band"]: x["n"] for x in ov["band_distribution"]["items"]}, band)
        # 证据切片覆盖 Top 需求引用的证据，且字段齐全
        with open_v4() as con:
            top = con.execute(
                "SELECT evidence_id FROM intel.need_score ORDER BY strength DESC, est_high_usd DESC LIMIT 30"
            ).fetchall()
        for (eid,) in top:
            self.assertIn(eid, self.snap["evidence"])
            ev = self.snap["evidence"][eid]
            for field in ("dataset_id", "url", "excerpt", "content_sha256"):
                self.assertIn(field, ev)
                self.assertTrue(ev[field], field)

    # ------------------------------------------------------------ HTTP API
    def test_overview_api_matches_db(self):
        status, data = _get_json(self.base, "/api/v4/overview")
        self.assertEqual(status, 200)
        kpis = {k["key"]: k["value"] for k in data["kpis"]}
        with open_v4() as con:
            live = Q.live_counts(con)
        self.assertEqual(kpis["companies"], live["company_360"])
        self.assertEqual(kpis["stage_rows"], live["company_stage"])
        self.assertEqual(kpis["need_scores"], live["need_matrix"])
        self.assertEqual(kpis["signal_events"], live["outbound_timeline"])
        self.assertEqual(kpis["evidence_rows"], live["evidence"])
        self.assertEqual(kpis["datasets"], live["dataset"])
        self.assertEqual(kpis["audit_events"], live["audit_events"])

    def test_companies_api_filters_match_db(self):
        status, data = _get_json(self.base, "/api/v4/companies?limit=5")
        self.assertEqual(status, 200)
        with open_v4() as con:
            n = con.execute("SELECT COUNT(*) FROM company_360").fetchone()[0]
            n_s4 = con.execute("SELECT COUNT(*) FROM company_360 WHERE stage='S4'").fetchone()[0]
        self.assertEqual(data["total"], n)
        self.assertEqual(len(data["items"]), 5)
        self.assertTrue(all(it.get("is_shadow") in (0, False) for it in data["items"]))
        status, d2 = _get_json(self.base, "/api/v4/companies?stage=S4&limit=3")
        self.assertEqual(d2["total"], n_s4)
        self.assertTrue(all(it["stage"] == "S4" for it in d2["items"]))
        # include_shadow 会计入影子主体
        status, d3 = _get_json(self.base, "/api/v4/companies?include_shadow=1&limit=1")
        self.assertEqual(d3["total"], n + live_shadow_count())

    def test_company_detail_and_evidence_drilldown(self):
        with open_v4() as con:
            row = con.execute(
                "SELECT company_id FROM intel.need_score WHERE evidence_id IS NOT NULL "
                "GROUP BY company_id ORDER BY MAX(strength) DESC LIMIT 1"
            ).fetchone()
            cid = row[0]
            n_need = con.execute(
                "SELECT COUNT(*) FROM intel.need_score WHERE company_id=?", (cid,)
            ).fetchone()[0]
            eid = con.execute(
                "SELECT s.evidence_id FROM intel.need_score s "
                "JOIN evidence.evidence e ON e.evidence_id = s.evidence_id "
                "JOIN evidence.dataset d ON d.dataset_id = e.dataset_id "
                "WHERE s.company_id = ? AND d.audit_event_id IS NOT NULL "
                "ORDER BY s.strength DESC LIMIT 1",
                (cid,),
            ).fetchone()[0]
            ev_row = con.execute(
                "SELECT dataset_id, url, excerpt FROM evidence.evidence WHERE evidence_id=?", (eid,)
            ).fetchone()
        status, detail = _get_json(self.base, "/api/v4/company/" + urllib.parse.quote(cid, safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(len(detail["needs"]), n_need)
        self.assertTrue(detail["needs"][0]["evidence_id"])
        self.assertIn("evidence_refs", detail)

        status, ev = _get_json(self.base, "/api/v4/evidence/" + urllib.parse.quote(eid, safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(ev["evidence"]["dataset_id"], ev_row[0])
        self.assertEqual(ev["evidence"]["url"], ev_row[1])
        self.assertEqual(ev["evidence"]["excerpt"], ev_row[2])
        self.assertIsNotNone(ev["dataset"])
        self.assertIsNotNone(ev["audit_event"])
        self.assertTrue(ev["references"]["needs"])

        status, missing = _get_json(self.base, "/api/v4/company/CN:NOT-A-REAL-ID")
        self.assertEqual(status, 404)
        status, missing = _get_json(self.base, "/api/v4/evidence/EV_not_a_real_id")
        self.assertEqual(status, 404)

    def test_needs_and_opportunities_api(self):
        status, data = _get_json(self.base, "/api/v4/needs?limit=10&min_strength=60")
        self.assertEqual(status, 200)
        with open_v4() as con:
            expected = con.execute(
                "SELECT COUNT(*) FROM need_matrix WHERE strength >= 60 AND company_id NOT LIKE 'CN:NAME:%'"
            ).fetchone()[0]
        self.assertEqual(data["total"], expected)
        self.assertTrue(all(it["strength"] >= 60 for it in data["items"]))
        self.assertTrue(all(int(it["is_estimate"]) == 1 for it in data["items"]))
        self.assertTrue(all(it["evidence_id"] for it in data["items"]))

        status, opp = _get_json(self.base, "/api/v4/opportunities?per_line=4")
        self.assertEqual(status, 200)
        with open_v4() as con:
            n_lines = con.execute("SELECT COUNT(*) FROM intel.product_line").fetchone()[0]
        self.assertEqual(len(opp["lines"]), n_lines)
        for line in opp["lines"]:
            self.assertLessEqual(len(line["items"]), 4)
            self.assertGreater(len(line["items"]), 0)
            strengths = [x["strength"] for x in line["items"]]
            self.assertEqual(strengths, sorted(strengths, reverse=True))
            for it in line["items"]:
                self.assertEqual(int(it["is_estimate"]), 1)
                self.assertFalse(it["is_shadow"])
                self.assertTrue(it["evidence_id"])

    def test_datasets_audit_boundary_api(self):
        status, ds = _get_json(self.base, "/api/v4/datasets")
        self.assertEqual(status, 200)
        with open_v4() as con:
            n_ds = con.execute("SELECT COUNT(*) FROM evidence.dataset").fetchone()[0]
            ev_total = con.execute("SELECT COUNT(*) FROM evidence.evidence").fetchone()[0]
            n_events = con.execute("SELECT COUNT(*) FROM evidence.audit_events").fetchone()[0]
            n_shadow = con.execute(
                "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'"
            ).fetchone()[0]
            n_no_region = con.execute(
                "SELECT COUNT(*) FROM company_360 c WHERE NOT EXISTS "
                "(SELECT 1 FROM intel.overseas_revenue o WHERE o.company_id = c.company_id)"
            ).fetchone()[0]
        self.assertEqual(ds["total"], n_ds)
        self.assertEqual(ds["total_evidence_rows"], ev_total)
        self.assertGreater(sum(1 for d in ds["items"] if d["rows_match"]), 0)
        self.assertTrue(all(isinstance(d["rows_match"], bool) for d in ds["items"]))

        status, au = _get_json(self.base, "/api/v4/audit")
        self.assertEqual(status, 200)
        self.assertEqual(au["events_total"], n_events)
        self.assertTrue(au["chain"]["ok"])
        self.assertTrue(all(r["match"] for r in au["reconciliation"]))
        verify = json.loads((resolve_db_dir() / "verify.json").read_text(encoding="utf-8"))
        self.assertEqual(au["checks_total"], len(verify["checks"]))

        status, bd = _get_json(self.base, "/api/v4/boundary")
        self.assertEqual(status, 200)
        scope = {x["key"]: x["value"] for x in bd["scope"]}
        self.assertEqual(scope["shadow"], n_shadow)
        self.assertEqual(scope["no_region"], n_no_region)

    def test_shipping_map_snapshot_and_api(self):
        sh = self.snap["shipping"]
        self.assertEqual(sh["schema"], "compass.v4.shipping/1")
        with open_v4() as con:
            n_ports = con.execute("SELECT COUNT(*) FROM chain.port_master WHERE lat IS NOT NULL AND lon IS NOT NULL").fetchone()[0]
            n_chk = con.execute("SELECT COUNT(DISTINCT chokepoint_id) FROM chain.chokepoint_daily").fetchone()[0]
            n_flows = con.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM chain.commodity_trade_flow WHERE freq='A' "
                "AND partner != 'World' AND period IN ('2024','2025') "
                "GROUP BY period, reporter, partner, flow_desc, commodity_zh)"
            ).fetchone()[0]
        self.assertEqual(len(sh["ports"]), n_ports)
        self.assertEqual(len(sh["chokepoints"]), n_chk)
        self.assertEqual(len(sh["flows"]), n_flows)
        keys = {t["key"] for t in sh["type_meta"]}
        self.assertEqual(keys, {"total", "container", "dry_bulk", "general_cargo", "roro", "tanker"})
        self.assertTrue(all(p["lat"] is not None and p["lon"] is not None for p in sh["ports"]))
        self.assertEqual(sh["meta"]["type_meta"], sh["type_meta"])

        status, api = _get_json(self.base, "/api/v4/ports")
        self.assertEqual(status, 200)
        self.assertEqual(api["schema"], "compass.v4.shipping/1")
        self.assertEqual(len(api["ports"]), n_ports)
        status, sh2 = _get_json(self.base, "/api/v4/shipping")
        self.assertEqual(status, 200)
        self.assertEqual(sh2["summary"]["ports_total"], n_ports)

        sample = sh["ports"][0]
        status, detail = _get_json(self.base, "/api/v4/ports/" + urllib.parse.quote(sample["id"]))
        self.assertEqual(status, 200)
        self.assertEqual(detail["id"], sample["id"])
        self.assertIn("raw", detail)
        status, _ = _get_json(self.base, "/api/v4/ports/__no_such_port__")
        self.assertEqual(status, 404)

    def test_static_page_and_snapshot_data(self):
        r = urllib.request.urlopen(self.base + "/", timeout=30)
        html = r.read().decode("utf-8")
        self.assertEqual(r.status, 200)
        for route in ("overview", "companies", "needs", "distribution", "ports", "audit", "boundary"):
            self.assertIn(route, html + (WEB_V4 / "app.js").read_text(encoding="utf-8"))
        for asset in ("vendor/leaflet/leaflet.js", "vendor/topojson-client.min.js", "vendor/countries-110m.js"):
            self.assertTrue((WEB_V4 / asset).exists(), asset)
        r = urllib.request.urlopen(self.base + "/data/v4/snapshot.json", timeout=60)
        self.assertEqual(r.status, 200)
        data = json.loads(r.read().decode("utf-8"))
        self.assertEqual(data["schema"], "compass.v4.snapshot/1")

    # ------------------------------------------------------------ read-only
    def test_read_only_connection_blocks_writes(self):
        self.assertIn("mode=ro", ro_uri(resolve_db_dir() / DB_FILES["warehouse"]))
        with open_v4() as con:
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("UPDATE intel.need_score SET strength = 0 WHERE rowid = 1")
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("UPDATE company_360 SET stage = 'S0' WHERE rowid = 1")
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM evidence.dataset WHERE rowid = 1")

    def test_frontend_files_have_no_hardcoded_kpis(self):
        files = {p.name: p.read_text(encoding="utf-8") for p in WEB_V4.glob("*") if p.suffix in (".html", ".js", ".css")}
        self.assertIn("app.js", files)
        js_html = files.get("index.html", "") + files.get("app.js", "")
        forbidden = ["38,231", "38231", "6,193", "6193", "33,972", "33972", "60,741", "60741",
                     "6,338", "6338", "3,738", "3738", "6,282", "6282"]
        for token in forbidden:
            self.assertNotIn(token, js_html, "页面源码不应写死 KPI 数字: " + token)
        self.assertIn("snapshot.json", files["app.js"])
        self.assertIn("/api/v4/", files["app.js"])
        # 无外网 CDN 依赖
        for name, text in files.items():
            self.assertNotIn("https://cdn", text, name)
            self.assertNotIn("http://cdn", text, name)


def live_shadow_count():
    with open_v4() as con:
        return con.execute(
            "SELECT COUNT(*) FROM intel.company_stage WHERE company_id LIKE 'CN:NAME:%'"
        ).fetchone()[0]


if __name__ == "__main__":
    unittest.main()