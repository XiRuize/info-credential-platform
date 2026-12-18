# -*- coding: utf-8 -*-
"""采集管道离线端到端：假 HTTP 客户端 + 临时落盘目录，验证幂等与断点。"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from 数据获取模块.pipeline import adapters, state
from 数据获取模块.pipeline.httpc import Response, sha256_bytes
from 数据获取模块.pipeline.spec import get

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "测试模块" / "fixtures"
TEST_TMP = ROOT / "临时工作目录" / "_test_tmp"
CAPTURED = "2026-12-16T19:00:00+08:00"


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakeClient:
    """只实现 get()：按 URL 返回预置页面，记录调用次数与 URL。"""

    def __init__(self, payload):
        self.payload = payload
        self.calls: list[str] = []
        self.failures: list[dict] = []

    def get(self, url: str, *, data=None, headers=None, timeout=None) -> Response:
        self.calls.append(url)
        body = json.dumps(self.payload(url), ensure_ascii=False).encode("utf-8")
        return Response(url, 200, body, CAPTURED, sha256_bytes(body))


class PipelineTestBase(unittest.TestCase):
    def setUp(self):
        TEST_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="pipe_", dir=str(TEST_TMP)))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class CninfoPipelineTest(PipelineTestBase):
    def ctx(self, client):
        return adapters.Ctx(client, since="2026-12-10", until="2026-12-16", raw_root=self.tmp)

    def test_fetch_parses_and_is_idempotent(self):
        spec = get("cninfo_ann")
        client = FakeClient(lambda url: fixture("cninfo_page.json"))
        first = adapters.fetch(spec, self.ctx(client))
        self.assertEqual("ok", first["status"])
        self.assertEqual(2, first["rows_new"])

        store = adapters.DatasetStore(spec.dataset_id, root=self.tmp)
        before = store.records.read_bytes()
        second = adapters.fetch(spec, self.ctx(FakeClient(lambda url: fixture("cninfo_page.json"))))
        self.assertEqual(0, second["rows_new"])
        self.assertEqual(2, second["dup"])
        self.assertEqual(before, store.records.read_bytes())

    def test_originals_and_manifest_written(self):
        spec = get("cninfo_ann")
        adapters.fetch(spec, self.ctx(FakeClient(lambda url: fixture("cninfo_page.json"))))
        store = adapters.DatasetStore(spec.dataset_id, root=self.tmp)
        files = list((store.dir / "originals").rglob("*.json"))
        self.assertEqual(len(spec.params["keywords"]), len(files))
        manifest = json.loads(store.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(2, manifest["rows"])
        self.assertEqual(len(spec.params["keywords"]), manifest["originals"]["count"])
        self.assertTrue((store.dir / "_source.md").exists())

    def test_limit_stops_after_first_keyword(self):
        spec = get("cninfo_ann")
        client = FakeClient(lambda url: fixture("cninfo_page.json"))
        ctx = adapters.Ctx(client, since="2026-12-10", until="2026-12-16", limit=1,
                           raw_root=self.tmp)
        res = adapters.fetch(spec, ctx)
        self.assertEqual(2, res["rows_new"])
        self.assertEqual(1, len(client.calls))

    def test_dry_run_writes_nothing(self):
        spec = get("cninfo_ann")
        client = FakeClient(lambda url: fixture("cninfo_page.json"))
        ctx = adapters.Ctx(client, dry_run=True, raw_root=self.tmp)
        res = adapters.fetch(spec, ctx)
        self.assertEqual("dry-run", res["status"])
        store = adapters.DatasetStore(spec.dataset_id, root=self.tmp)
        self.assertFalse(store.records.exists())
        self.assertEqual([], client.calls)


class F10PipelineTest(PipelineTestBase):
    def test_fetch_then_refresh_is_idempotent(self):
        spec = get("f10_org")
        pages = {"RPT_F10_BASIC_ORGINFO": fixture("f10_org_page.json")}

        def payload(url: str) -> dict:
            for report, page in pages.items():
                if report in url:
                    return page
            return {"result": {"data": []}}

        with mock.patch.object(adapters, "_master_codes", return_value=["000001.SZ"]):
            first = adapters.fetch(spec, adapters.Ctx(FakeClient(payload), raw_root=self.tmp))
            self.assertEqual(1, first["rows_new"])
            store = adapters.DatasetStore(spec.dataset_id, root=self.tmp)
            before = store.records.read_bytes()
            ctx = adapters.Ctx(FakeClient(payload), refresh=True, raw_root=self.tmp)
            second = adapters.fetch(spec, ctx)
        self.assertEqual(0, second["rows_new"])
        self.assertEqual(1, second["dup"])
        self.assertEqual(before, store.records.read_bytes())

    def test_empty_result_is_not_failure_and_is_skipped_next_run(self):
        """源头无数据 ≠ 采集失败：首次记 empty，30 天内不再重复请求。"""
        spec = get("f10_org")
        payload = lambda url: {"result": {"data": []}}  # noqa: E731
        with mock.patch.object(adapters, "_master_codes", return_value=["430047.BJ"]):
            ctx = adapters.Ctx(FakeClient(payload), raw_root=self.tmp)
            first = adapters.fetch(spec, ctx)
            self.assertEqual("ok", first["status"])
            self.assertEqual(0, first["failed"])
            self.assertEqual(1, first["empty"])
            self.assertIn("430047.BJ", ctx.state["empty_ids"])

            client = FakeClient(payload)
            second = adapters.fetch(spec, adapters.Ctx(client, raw_root=self.tmp,
                                                       state=ctx.state))
        self.assertEqual(1, second["skipped"])
        self.assertEqual([], client.calls)

    def test_region_fetch_uses_parsed_periods(self):
        spec = get("f10_region")
        payload = lambda url: fixture("f10_region_page.json")  # noqa: E731
        with mock.patch.object(adapters, "_master_codes", return_value=["000001.SZ"]):
            res = adapters.fetch(spec, adapters.Ctx(FakeClient(payload), raw_root=self.tmp))
        self.assertEqual(1, res["rows_new"])
        store = adapters.DatasetStore(spec.dataset_id, root=self.tmp)
        rec = json.loads(store.records.read_text(encoding="utf-8").strip())
        self.assertEqual(["2025-09-30", "2025-06-30", "2024-12-31"], rec["periods"])


class LockTest(PipelineTestBase):
    def test_second_writer_is_rejected(self):
        lock_dir = self.tmp / ".locks"
        with mock.patch.object(state, "LOCK_DIR", lock_dir), \
                mock.patch.object(state, "lock_path", lambda sid: lock_dir / f"{sid}.lock"):
            with state.FileLock("f10_org"):
                self.assertTrue((lock_dir / "f10_org.lock").exists())
                with self.assertRaises(state.LockBusy):
                    state.FileLock("f10_org").__enter__()
            self.assertFalse((lock_dir / "f10_org.lock").exists())

    def test_state_roundtrip_and_seen_cap(self):
        with mock.patch.object(state, "STATE_DIR", self.tmp), \
                mock.patch.object(state, "state_path", lambda sid: self.tmp / f"{sid}.json"):
            st = state.load_state("demo")
            self.assertEqual("never", st["last_status"])
            state.remember(st, [str(i) for i in range(10)], cap=5)
            self.assertEqual([str(i) for i in range(5, 10)], st["seen_ids"])
            state.remember(st, ["9"], cap=5)          # 重复 ID 不重复追加
            self.assertEqual([str(i) for i in range(5, 10)], st["seen_ids"])
            st["last_status"] = "ok"
            state.save_state(st)
            self.assertEqual("ok", state.load_state("demo")["last_status"])


if __name__ == "__main__":
    unittest.main()