"""B1 三档接入 DoD 测试。

本地起 ThreadingHTTPServer 模拟门户（/api 200、/broken 500、/mirror 反代路径），
三档适配器对真实 HTTP 栈跑通；DoD 用 FakeClock 驱动。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.store import Store
from face_b.ingest import (
    ApiDirectAdapter, BrowserFallbackAdapter, IngestScheduler,
    ProxyBatchAdapter, SourceSpec,
)

TENDER_BODY = json.dumps(
    {"tenders": [{"id": "ADGPG-2026-0417", "title": "阿曼道路", "amount": 12500000}]},
    ensure_ascii=False,
).encode("utf-8")
MIRROR_BODY = b"<html><body>mirror page batch export</body></html>"
SCREENSHOT = b"\x89PNG-fake-screenshot-bytes"


class _Portal(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静音
        pass

    def do_GET(self):
        if self.path.startswith("/api"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(TENDER_BODY)
        elif self.path.startswith("/mirror"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(MIRROR_BODY)
        elif self.path.startswith("/broken"):
            self.send_response(500)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture(scope="module")
def portal():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Portal)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


@pytest.fixture()
def sched(portal):
    store = Store()
    clock = FakeClock()
    s = IngestScheduler(sink=store.put_blob, clock=clock)
    s.register(SourceSpec("ADGPG-tender-portal", f"{portal}/api/tender.json"), "api")
    s.register(SourceSpec("WB-procnotices", f"{portal}/broken/api", mirror_url=f"{portal}/mirror/batch"), "proxy")
    s.register(
        SourceSpec("LoginWall-portal", f"{portal}/shell",
                   capture=lambda: (SCREENSHOT, {"operator_present": True, "notes": "人工过验证后截图"})),
        "browser",
    )
    yield s, store, clock, portal
    store.close()


def _now_iso():
    return "2026-12-04T06:37:40Z"


# ---------- 三档各产出合法 RawEnvelope ----------

def test_api_tier_produces_valid_envelope(sched):
    s, store, _, _ = sched
    r = s.run_source("ADGPG-tender-portal", now=_now_iso())
    assert r["status"] == "ok"
    env = r["raw_envelope"]
    assert env["channel_tier"] == "api"
    assert env["content_hash"].startswith("sha256:")
    blob_ref = env["blob_ref"]
    # blob 真进了 Blob 区且可按引用读回原文
    assert store.get_blob(blob_ref) == TENDER_BODY
    assert env["capture_context"]["egress"] == "direct"


def test_proxy_tier_degradation_recorded(sched):
    s, _, _, _ = sched
    r = s.run_source("WB-procnotices", now=_now_iso())
    assert r["status"] == "ok"
    env = r["raw_envelope"]
    assert env["channel_tier"] == "proxy"
    assert env["degradation"]["level"] == "mirror"
    assert env["content_hash"] == r["raw_envelope"]["content_hash"]


def test_browser_tier_operator_present(sched):
    s, _, _, _ = sched
    r = s.run_source("LoginWall-portal", now=_now_iso())
    assert r["status"] == "ok"
    env = r["raw_envelope"]
    assert env["channel_tier"] == "browser"
    assert env["capture_context"]["operator_present"] is True
    assert env["degradation"]["level"] == "manual"


def test_browser_tier_fail_closed_without_operator(portal):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, clock=FakeClock)
    s.register(
        SourceSpec("NoOperator", f"{portal}/shell",
                   capture=lambda: (SCREENSHOT, {"operator_present": False})),
        "browser",
    )
    r = s.run_source("NoOperator", now=_now_iso())
    assert r["status"] == "failed" and "operator_present" in r["detail"]
    store.close()


# ---------- DoD：幂等 / 故障隔离 / 重试 / 控频 ----------

def test_idempotent_same_window_no_duplicate(sched):
    s, _, _, _ = sched
    first = s.run_source("ADGPG-tender-portal", now=_now_iso())
    second = s.run_source("ADGPG-tender-portal", now=_now_iso())
    assert first["status"] == "ok" and second["status"] == "dedup"
    assert first["raw_envelope"]["raw_id"] != second.get("raw_envelope", {}).get("raw_id", "N/A")
    # 内容哈希相同 → 判定为重复
    assert second["detail"].startswith("content_hash")


def test_failure_isolation_and_retry(sched):
    """api 源挂掉不阻塞 proxy 源；下一次 run 自然重试成功。"""
    s, _, _, _ = sched
    # 把 api 源指向 broken 端点模拟挂掉
    s.sources["ADGPG-tender-portal"].url = s.sources["ADGPG-tender-portal"].url.replace("/api", "/broken")
    report = s.run_all(now=_now_iso())
    assert report["failed"] == ["ADGPG-tender-portal"]
    assert "WB-procnotices" in report["ok"]  # 故障隔离
    assert "LoginWall-portal" in report["ok"]
    # 失败进了日志（含每次尝试）
    fails = [e for e in s.ingest_log if e["status"] == "attempt_failed"]
    assert len(fails) == s.max_attempts  # 每次尝试都有日志
    # 下一次 run 重试成功
    s.sources["ADGPG-tender-portal"].url = s.sources["ADGPG-tender-portal"].url.replace("/broken", "/api")
    report2 = s.run_all(now=_now_iso())
    assert "ADGPG-tender-portal" in report2["ok"]
    assert "WB-procnotices" in report2["dedup"]  # proxy 源内容没变 → 幂等跳过


def test_rate_limit_deferred_not_failed(sched):
    s, _, clock, _ = sched
    s.sources["ADGPG-tender-portal"].min_interval_s = 3600
    assert s.run_source("ADGPG-tender-portal", now=_now_iso())["status"] == "ok"
    clock.advance(60)  # 只过了 1 分钟
    r = s.run_source("ADGPG-tender-portal", now=_now_iso())
    assert r["status"] == "rate_limited"
    clock.advance(3600)  # 间隔到了 → 可以再跑（内容相同则 dedup）
    r2 = s.run_source("ADGPG-tender-portal", now=_now_iso())
    assert r2["status"] == "dedup"


def test_proxy_without_mirror_fails_clean(portal):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, clock=FakeClock)
    s.register(SourceSpec("NoMirror", f"{portal}/api"), "proxy")
    r = s.run_source("NoMirror", now=_now_iso())
    assert r["status"] == "failed" and "mirror_url" in r["detail"]
    store.close()


def test_unknown_tier_rejected():
    s = IngestScheduler(clock=FakeClock)
    with pytest.raises(ValueError):
        s.register(SourceSpec("X", "http://x"), "carrier-pigeon")
