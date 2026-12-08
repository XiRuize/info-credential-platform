"""信源真实性治理 DoD 测试（借鉴 dataroom 央企海外中标尽调脚本包）。

覆盖四件套：
- 注册表：未注册 fail-closed、官方域名/镜像白名单校验（注册时 fail-fast）；
- 抓取证据：http_status / final_url / 重定向链 / 耗时 / TLS 位随 capture_context 入信封；
- 内容探针：拦截页标记、锚点缺失、编号格式不符 → quarantined（原文保留可回查）；
- 健康表：逐源状态计数 + 失败分类（403/406=WAF，超时=出口阻断，均不等于站点失效）。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.store import Store
from face_b.ingest import (
    DomainMismatch, IngestScheduler, PortalProbe, SourceEntry, SourceRegistry,
    SourceSpec, UnregisteredSource, build_health_report, classify_failure,
    write_health_report,
)

TENDER_BODY = json.dumps(
    {"tenders": [{"id": "ADGPG-2026-0417", "title": "阿曼道路", "amount": 12500000}]},
    ensure_ascii=False,
).encode("utf-8")
BLOCK_BODY = b"<html><body>Security Page - blocked by WAF</body></html>"
NO_ANCHOR_BODY = b"<html><body>some other page without tender ids</body></html>"


class _GatePortal(BaseHTTPRequestHandler):
    hits: dict[str, int] = {}

    def log_message(self, *a):  # 静音
        pass

    def do_GET(self):
        _GatePortal.hits[self.path] = _GatePortal.hits.get(self.path, 0) + 1
        if self.path.startswith("/api"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(TENDER_BODY)
        elif self.path.startswith("/security"):
            self.send_response(200)  # 拦截页往往也是 200——探针的价值所在
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(BLOCK_BODY)
        elif self.path.startswith("/noanchor"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(NO_ANCHOR_BODY)
        elif self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/api")
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture(scope="module")
def gate():
    _GatePortal.hits = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _GatePortal)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture()
def registry():
    reg = SourceRegistry()
    reg.register(SourceEntry("ADGPG-tender-portal", "127.0.0.1",
                             probe=PortalProbe(
                                 must_contain=("tenders",),
                                 must_not_contain=("Security Page",),
                                 id_pattern=r"ADGPG-\d{4}-\d{4}",
                                 name="adgpg-content-probe",
                             )))
    reg.register(SourceEntry("WB-procnotices", "127.0.0.1",
                             handling="verify_individually",
                             mirror_domains=("127.0.0.1",)))
    reg.register(SourceEntry("Etimad-portal", "etimad.gov.sa",
                             handling="external_blocked",
                             notes="OIDC 登录墙，只登记不补数据"))
    return reg


def _now():
    return "2026-12-08T12:00:00Z"


# ---------- 1. 注册表 fail-closed ----------

def test_unregistered_source_rejected(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    # 不注册任何 spec，直接点名未注册信源
    r = s.run_source("Ghost-portal", now=_now())
    assert r["status"] == "unregistered"
    assert "fail-closed" in r["detail"]
    assert "raw_envelope" not in r
    store.close()


def test_registration_without_registry_entry_raises(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    with pytest.raises(UnregisteredSource):
        s.register(SourceSpec("Not-in-registry", f"{gate}/api"), "api")
    store.close()


def test_domain_mismatch_rejected_at_registration(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    with pytest.raises(DomainMismatch):
        s.register(SourceSpec("ADGPG-tender-portal", "http://evil.example/api"), "api")
    store.close()


def test_mirror_domain_not_in_whitelist_rejected(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    with pytest.raises(DomainMismatch):
        s.register(SourceSpec("WB-procnotices", f"{gate}/api",
                              mirror_url="http://stranger.example/batch"), "proxy")
    store.close()


def test_registered_and_matching_source_passes_gate(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/api"), "api")
    r = s.run_source("ADGPG-tender-portal", now=_now())
    assert r["status"] == "ok"
    store.close()


# ---------- 2. 内容探针 ----------

def test_block_page_quarantined_and_bytes_preserved(gate, registry):
    """拦截页常是 HTTP 200——探针判定内容而非状态码；原文保留可回查。"""
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/security"), "api")
    r = s.run_source("ADGPG-tender-portal", now=_now())
    assert r["status"] == "quarantined"
    assert "Security Page" in r["detail"]
    # 原文先进 Blob 区，隔离区可回查（借鉴 dataroom 隔离不丢原文）
    blob_ref = r["detail"].split()[-1]
    assert store.get_blob(blob_ref) == BLOCK_BODY
    assert "raw_envelope" not in r
    store.close()


def test_anchor_missing_quarantined(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/noanchor"), "api")
    r = s.run_source("ADGPG-tender-portal", now=_now())
    assert r["status"] == "quarantined"
    assert "锚点" in r["detail"] or "编号" in r["detail"]
    store.close()


# ---------- 3. 抓取证据固化 ----------

def test_capture_evidence_persisted_in_envelope(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/api"), "api")
    r = s.run_source("ADGPG-tender-portal", now=_now())
    ctx = r["raw_envelope"]["capture_context"]
    assert ctx["http_status"] == 200
    assert ctx["final_url"].endswith("/api")
    assert ctx["redirects"] == []
    assert isinstance(ctx["duration_sec"], float) and ctx["duration_sec"] >= 0
    assert ctx["tls"] is None  # http 明文连接：明示缺失，不假装有 TLS 证据
    assert ctx["egress"] == "direct"
    store.close()


def test_redirect_chain_recorded(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/redirect"), "api")
    r = s.run_source("ADGPG-tender-portal", now=_now())
    assert r["status"] == "ok"
    ctx = r["raw_envelope"]["capture_context"]
    assert len(ctx["redirects"]) == 1
    assert ctx["redirects"][0]["code"] == 302
    assert ctx["redirects"][0]["url"].endswith("/api")
    assert ctx["final_url"].endswith("/api")
    store.close()


# ---------- 4. 外部阻塞：只登记不补数据 ----------

def test_external_blocked_source_refuses_to_fetch(gate, registry):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    # 治理语义：登记的 URL 必须是官方域名；blocked 源即使指向可达端点也不会被跑
    s.register(SourceSpec("Etimad-portal", "https://etimad.gov.sa/tenders"), "api")
    r = s.run_source("Etimad-portal", now=_now())
    assert r["status"] == "blocked"
    # hits 跨用例累计（模块级门户），断言增量：blocked 源根本没发请求
    before = _GatePortal.hits.get("/api", 0)
    s.run_source("Etimad-portal", now=_now())
    assert _GatePortal.hits.get("/api", 0) == before
    store.close()


# ---------- 5. 健康表 ----------

def test_health_report_counts_and_failure_classification(gate, registry, tmp_path):
    store = Store()
    s = IngestScheduler(sink=store.put_blob, registry=registry)
    s.register(SourceSpec("ADGPG-tender-portal", f"{gate}/api"), "api")       # 会 ok
    s.register(SourceSpec("WB-procnotices", f"{gate}/api",
                          mirror_url=f"{gate}/api"), "proxy")                  # 会 ok→dedup
    r1 = s.run_source("ADGPG-tender-portal", now=_now())
    assert r1["status"] == "ok"
    s.run_source("WB-procnotices", now=_now())
    s.run_source("WB-procnotices", now=_now())                                 # dedup
    # 造一个失败源（连接不存在端口 → 出口侧阻断）
    s2 = IngestScheduler(sink=store.put_blob, registry=registry)
    dead = SourceSpec("Ghost-portal", "http://127.0.0.1:1/api")
    # 先在注册表补登记才能挂上调度器
    registry.register(SourceEntry("Ghost-portal", "127.0.0.1"))
    s2.register(dead, "api")
    s2.run_source("Ghost-portal", now=_now())

    rep = build_health_report(s)
    assert rep["sources"]["ADGPG-tender-portal"]["counts"]["ok"] == 1
    assert rep["sources"]["ADGPG-tender-portal"]["disposition"] == "正常接入"
    assert rep["sources"]["WB-procnotices"]["counts"]["dedup"] == 1
    assert rep["sources"]["WB-procnotices"]["handling"] == "verify_individually"

    rep2 = build_health_report(s2)
    row = rep2["sources"]["Ghost-portal"]
    assert row["last_status"] == "failed"
    assert row["last_failure_class"] == "egress_blocked"
    assert "不等于站点失效" in row["disposition"]

    # 产物落盘
    md_path, json_path = write_health_report(s, str(tmp_path / "out"))
    md = open(md_path, encoding="utf-8").read()
    assert "ADGPG-tender-portal" in md and "信源健康表" in md
    parsed = json.load(open(json_path, encoding="utf-8"))
    assert "ADGPG-tender-portal" in parsed["sources"]
    store.close()


# ---------- 6. 失败分类口径（dataroom） ----------

def test_failure_classification_dataroom_convention():
    assert classify_failure("HTTP 403 from https://x") == "waf_blocked"
    assert classify_failure("HTTP 406 from https://x") == "waf_blocked"
    assert classify_failure("HTTP 500 from https://x") == "server_error"
    assert classify_failure("网络失败 https://x: timed out") == "egress_blocked"
    assert classify_failure("网络失败 https://x: [Errno 111] Connection reset") == "egress_blocked"
    assert classify_failure("HTTP 404 from https://x") == "client_error"
    assert classify_failure("attempt 3: unknown") == "other"


def test_probe_unit():
    p = PortalProbe(must_contain=("ok",), must_not_contain=("denied",), id_pattern=r"T-\d+")
    ok, _ = p.run(b"fine ok T-123")
    assert ok
    ok2, fails = p.run(b"ok denied but no tender id")
    assert not ok2 and len(fails) == 2  # 拦截标记 + 编号格式不符
