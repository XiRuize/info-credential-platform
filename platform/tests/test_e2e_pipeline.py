"""E2E：一条事件从 L1 走到 L3 签出凭证（S1 里程碑验收）。

全链路：
  门户 HTTP ──B1 调度抓取──▶ RawEnvelope + Blob
           ──B2 归一──▶ CanonicalObject（confidence/koujing）──▶ 哈希上链
           ──C3/C4 seal_day──▶ 当日 Merkle 根锚定
           ──C6──▶ 全量证据包，断网验真
           ──C5──▶ 四角色裁剪包，交叉泄漏为 0
           ──C2──▶ SD-JWT 凭证（绑定 obj_hash），验签 + 篡改拒绝

验收口径：每个环节的产物都能被下一环节原样消费，最终接收方不回查平台即可验真。
"""

from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from core.chain import LocalHmacAnchor
from core.store import Store
from core.verifier import build_evidence_package, verify_evidence_package
from core.disclosure import ROLES, export_role_package, verify_role_package
from face_b.ingest import IngestScheduler, SourceSpec
from face_b.normalize import NormalizeService

ANCHOR_KEY = bytes.fromhex("e2e000" + "00" * 29)
DISCLOSURE_KEY = bytes.fromhex("e2e111" + "11" * 29)
TODAY = "2026-12-04"

TENDER_BODY = json.dumps({
    "tender_id": "ADGPG-E2E-0001",
    "title": "阿曼塞拉莱港集装箱堆场扩建",
    "country": "OM", "amount": 8500000.0, "currency": "OMR",
    "status": "open",
}, ensure_ascii=False).encode("utf-8")


class _Portal(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(TENDER_BODY)


@pytest.fixture(scope="module")
def pipeline():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Portal)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    store = Store()
    # —— L1 抓取 ——
    sched = IngestScheduler(sink=store.put_blob)
    sched.register(SourceSpec("ADGPG-tender-portal", f"{base}/api/tender.json"), "api")
    report = sched.run_all(now="2026-12-04T07:30:00Z")
    # —— L2 归一 ——
    svc = NormalizeService(store)
    norm_results = []
    for sid in report["ok"]:
        entry = report["results"][sid]["raw_envelope"]
        raw_data = store.get_blob(entry["blob_ref"])
        norm_results.append(svc.ingest_raw(entry, raw_data))
    # —— L3 锚定 ——
    store.seal_day(LocalHmacAnchor(ANCHOR_KEY), date=TODAY)

    yield {
        "store": store, "report": report, "norm_results": norm_results,
        "sched": sched, "svc": svc,
    }
    store.close()
    server.shutdown()


def test_stage1_l1_capture(pipeline):
    """L1：门户响应 → 合法 RawEnvelope + 原始字节进 Blob 区。"""
    assert pipeline["report"]["failed"] == []
    env = pipeline["report"]["results"]["ADGPG-tender-portal"]["raw_envelope"]
    assert env["channel_tier"] == "api"
    assert pipeline["store"].get_blob(env["blob_ref"]) == TENDER_BODY   # 原文可回读


def test_stage2_l2_normalize(pipeline):
    """L2：归一成 CanonicalObject，哈希上链，口径与置信度已标注。"""
    r = pipeline["norm_results"][0]
    assert r["status"] == "ok"
    assert r["confidence"] == "high"
    obj = pipeline["store"].get_object(r["obj_id"])
    assert obj["payload"]["amount_minor"] == 8_500_000_000             # OMR 3 位小数
    assert obj["koujing"] == {"kind": "active", "detail": "在招"}
    assert any(e.payload_hash == obj["obj_hash"] for e in pipeline["store"].chain_entries())


def test_stage3_anchor_sealed(pipeline):
    """L3 前置：当日 Merkle 根已锚定入库。"""
    row = pipeline["store"]._conn.execute(
        "SELECT date, tree_size, root FROM anchors WHERE date = ?", (TODAY,)
    ).fetchone()
    assert row is not None and row[1] >= 1


def test_stage4_evidence_package_offline(pipeline):
    """C6：全量证据包，7 项检查离线全过；篡改即挂。"""
    store = pipeline["store"]
    obj = pipeline["store"].get_object(pipeline["norm_results"][0]["obj_id"])
    pkg = build_evidence_package(store, obj["obj_id"])
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "pass", [c for c in r["checks"] if not c["ok"]]
    # 篡改 payload → 对象哈希复算失败
    pkg["subject"]["payload"]["amount_minor"] += 1
    assert verify_evidence_package(pkg, ANCHOR_KEY)["status"] == "fail"


def test_stage5_role_packages(pipeline):
    """C5：四角色裁剪包全部可验，公众版不带金额字段。"""
    store = pipeline["store"]
    obj_id = pipeline["norm_results"][0]["obj_id"]
    for role in ROLES:
        pkg = export_role_package(store, obj_id, role, DISCLOSURE_KEY)
        r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
        assert r["status"] == "pass", f"{role}: " + str([c for c in r["checks"] if not c["ok"]])
    public = export_role_package(store, obj_id, "public", DISCLOSURE_KEY)
    assert "amount_minor" not in json.dumps(public, ensure_ascii=False)


def test_stage6_credential_l3(pipeline, tmp_path):
    """C2：绑定 obj_hash 签发 SD-JWT 凭证 → 验签过 → 篡改挂。"""
    obj = pipeline["store"].get_object(pipeline["norm_results"][0]["obj_id"])
    claims = {
        "sub": obj["obj_id"],
        "vct": "https://citicup.local/credential/tender/v1",
        "obj_hash": obj["obj_hash"],
        "koujing": obj["koujing"]["kind"],
        "confidence": obj["confidence"],
    }
    cred_dir = Path(__file__).resolve().parents[1] / "core" / "credential"

    def cli(*args):
        return subprocess.run(
            ["node", "src/cli.js", *args], cwd=str(cred_dir),
            capture_output=True, text=True, timeout=60,
        )

    assert cli("genkey").returncode == 0
    issued = cli("issue", json.dumps(claims, ensure_ascii=False))
    assert issued.returncode == 0, issued.stderr
    token = issued.stdout.strip()

    verified = json.loads(cli("verify", token,
                              json.dumps(["obj_hash"])).stdout)
    assert verified["verified"] is True
    assert verified["payload"]["obj_hash"] == obj["obj_hash"]   # 凭证绑定链上对象

    # 篡改 payload（换 obj_hash）→ 验签拒绝
    h, p, s = token.split(".")
    import base64
    payload = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    payload["obj_hash"] = "sha256:" + "ff" * 32
    forged = h + base64.urlsafe_b64encode(
        json.dumps(payload).encode()).decode().rstrip("=") + "." + s
    r2 = json.loads(cli("verify", forged).stdout)
    assert r2["verified"] is False


def test_journey_summary(pipeline):
    """旅程收尾：一个事件，一条链，四角色，一张凭证——全链产物齐备。"""
    store = pipeline["store"]
    assert len(store.chain_entries()) == 1                    # 一个事件一次上链
    assert len(pipeline["svc"]._processed) == 1               # 一条标注记录
    assert len(pipeline["svc"].quarantine) == 0               # 无隔离
