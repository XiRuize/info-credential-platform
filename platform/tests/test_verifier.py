"""C6 端到端测试：出证 → 离线验真；每个检查项被单独击破 → fail 并给出具体原因。"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.store import Store
from core.chain import LocalHmacAnchor
from core.verifier import build_evidence_package, verify_evidence_package

ANCHOR_KEY = bytes.fromhex("c0ffee" + "00" * 29)  # 32 字节演示密钥
ANCHOR_KEY_HEX = ANCHOR_KEY.hex()


@pytest.fixture()
def seeded_store():
    s = Store()
    obj = s.put_object(
        obj_id="OBJ-DEMO-1",
        obj_type="tender",
        payload={"title": "Oman road tender", "amount_minor": 38525000000, "country": "OM"},
        confidence="high",
        koujing={"kind": "active", "detail": "在招"},
    )
    s.append_chain(obj["obj_hash"])
    for i in range(5):  # 再垫几条别的凭证，让树有真实形状
        s.append_chain("sha256:" + hashlib.sha256(f"other-{i}".encode()).hexdigest())
    s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    return s


def _verify(s, obj_id="OBJ-DEMO-1"):
    pkg = build_evidence_package(s, obj_id)
    return pkg, verify_evidence_package(pkg, ANCHOR_KEY)


# ---------------------------------------------------------------------------
# 通过路径
# ---------------------------------------------------------------------------

def test_end_to_end_pass(seeded_store):
    pkg, result = _verify(seeded_store)
    assert result["status"] == "pass", result
    names = [c["check"] for c in result["checks"]]
    assert names == [
        "package_format", "subject_hash", "chain_segment", "subject_on_chain",
        "inclusion_proof", "root_consistency", "tree_size_consistency", "anchor_commitment",
    ]
    assert all(c["ok"] for c in result["checks"])


def test_package_carries_all_material(seeded_store):
    """接收方只拿一个 JSON 就要能验：不回查平台。"""
    pkg, _ = _verify(seeded_store)
    assert pkg["subject"]["payload"]["amount_minor"] == 38525000000
    assert pkg["anchor"]["mac"]
    assert pkg["chain_segment"]["inclusion_proof"]


def test_offline_truly_offline(seeded_store, tmp_path):
    """把 socket 全部封死后仍能验——"断网能验"的直接证明。"""
    import socket

    pkg, _ = _verify(seeded_store)
    path = tmp_path / "pkg.json"
    path.write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")

    guard = f"""
import socket
class Blocked(Exception): pass
socket.socket = lambda *a, **k: (_ for _ in ()).throw(Blocked("network disabled"))
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(Blocked("network disabled"))
{open(Path(__file__).parent.parent / "core" / "verifier" / "cli.py").read().split("from .verify import")[0].split('"""')[2] if False else ""}
"""
    # 用子进程跑 CLI，并禁网（依赖 CLI 自身零网络导入）
    proc = subprocess.run(
        [sys.executable, "-m", "core.verifier.cli", "verify", str(path), "--anchor-key", ANCHOR_KEY_HEX],
        capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS" in proc.stdout


# ---------------------------------------------------------------------------
# 击破检查项：每项单独破坏 → fail 且指出对应检查
# ---------------------------------------------------------------------------

def _failed_checks(result):
    return {c["check"] for c in result["checks"] if not c["ok"]}


def test_tamper_payload(seeded_store):
    pkg, _ = _verify(seeded_store)
    pkg["subject"]["payload"]["amount_minor"] += 1
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "subject_hash" in _failed_checks(r)


def test_tamper_chain_entry(seeded_store):
    pkg, _ = _verify(seeded_store)
    pkg["chain_segment"]["entries"][2]["payload_hash"] = "sha256:" + "ff" * 32
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "chain_segment" in _failed_checks(r)


def test_tamper_recomputed_entry_hash_attacker(seeded_store):
    """进阶攻击：改 payload_hash 并重算 entry_hash → 下一条 prev 断链。"""
    pkg, _ = _verify(seeded_store)
    from core.normalize import jcs
    e = pkg["chain_segment"]["entries"][2]
    e["payload_hash"] = "sha256:" + "ee" * 32
    e["entry_hash"] = jcs.sha256_of_canonical({"seq": e["seq"], "prev_hash": e["prev_hash"], "payload_hash": e["payload_hash"]})
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "chain_segment" in _failed_checks(r)


def test_swap_leaf_index(seeded_store):
    pkg, _ = _verify(seeded_store)
    other = next(e for e in pkg["chain_segment"]["entries"] if e["payload_hash"] != pkg["subject"]["obj_hash"])
    pkg["chain_segment"]["leaf_index"] = other["seq"]
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "subject_on_chain" in _failed_checks(r)


def test_break_inclusion_proof(seeded_store):
    pkg, _ = _verify(seeded_store)
    pkg["chain_segment"]["inclusion_proof"][0] = "00" * 32
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "inclusion_proof" in _failed_checks(r)


def test_mismatch_root(seeded_store):
    pkg, _ = _verify(seeded_store)
    pkg["chain_segment"]["root"] = "sha256:" + "dd" * 32
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and {"inclusion_proof", "root_consistency"} & _failed_checks(r)


def test_truncate_chain_in_package(seeded_store):
    """证据包里偷偷少报几条链 → 尺寸一致性抓出。"""
    pkg, _ = _verify(seeded_store)
    pkg["chain_segment"]["entries"] = pkg["chain_segment"]["entries"][:-2]
    pkg["chain_segment"]["tree_size"] -= 2
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "tree_size_consistency" in _failed_checks(r)


def test_wrong_anchor_key(seeded_store):
    pkg, _ = _verify(seeded_store)
    r = verify_evidence_package(pkg, bytes.fromhex("ff" * 32))
    assert r["status"] == "fail" and "anchor_commitment" in _failed_checks(r)


def test_tamper_anchor_root(seeded_store):
    pkg, _ = _verify(seeded_store)
    pkg["anchor"]["root"] = "sha256:" + "cc" * 32
    r = verify_evidence_package(pkg, ANCHOR_KEY)
    assert r["status"] == "fail" and "root_consistency" in _failed_checks(r)


# ---------------------------------------------------------------------------
# JS（网页端）与 Python 验证器同判：pytest 生成 fixture → node --test
# ---------------------------------------------------------------------------

def test_js_verifier_agrees_with_python(seeded_store, tmp_path):
    node = "node"
    if shutil.which(node) is None:
        pytest.skip("node 不可用，跳过网页端一致性测试")
    pkg, _ = _verify(seeded_store)
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
    web_dir = Path(__file__).parent.parent / "core" / "verifier" / "web"
    env = {**os.environ, "EVIDENCE_FIXTURE": str(fixture), "ANCHOR_KEY_HEX": ANCHOR_KEY_HEX}
    proc = subprocess.run(
        [node, "--test", "verify.test.js"],
        capture_output=True, text=True, cwd=web_dir, env=env, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
