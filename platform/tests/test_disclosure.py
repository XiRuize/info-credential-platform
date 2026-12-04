"""C5 披露层 DoD 测试 —— 同一交易 4 角色版本，交叉泄漏为 0。

泄漏判定（比字段比对更严）：
  对每对角色 (A, B)，A 可见而 B 不可见的字段，其 *值* 不得以任何形式
  出现在 B 的整包 JSON 文本中（含嵌套、链条目、证明等所有位置），
  其 *字段名* 也不得作为键出现。
"""

from __future__ import annotations

import json

import pytest

from core.store import Store
from core.chain import LocalHmacAnchor
from core.disclosure import (
    ROLES, export_role_package, verify_role_package, visible_paths,
)

ANCHOR_KEY = bytes.fromhex("c0ffee" + "00" * 29)
DISCLOSURE_KEY = bytes.fromhex("deadbeef" + "11" * 28)

# 示例交易 payload：每个字段值都用独特串，便于泄漏扫描
PAYLOAD = {
    "title": "阿曼道路招标-T-2026-0417",
    "country": "OM",
    "amount_minor": 12_500_000,
    "currency": "OMR",
    "bidder_share": 0.35,
    "internal_note": "机密-竞争对手报价评估记录X7Q",
}


@pytest.fixture()
def seeded_store():
    s = Store()
    obj = s.put_object(
        obj_id="OBJ-DISC-1", obj_type="tender", payload=dict(PAYLOAD),
        confidence="high", koujing={"kind": "active"},
    )
    s.append_chain(obj["obj_hash"])
    s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    yield s, obj
    s.close()


def _export_all(seeded_store):
    s, _ = seeded_store
    return {role: export_role_package(s, "OBJ-DISC-1", role, DISCLOSURE_KEY) for role in ROLES}


# ---------- 基础：四角色可见性阶梯 ----------

def test_role_visibility_ladder(seeded_store):
    s, _ = seeded_store
    got = {
        role: set(visible_paths(role, {"payload": dict(PAYLOAD)}))
        for role in ROLES
    }
    assert got["regulator"] == {f"payload.{k}" for k in PAYLOAD}
    assert "payload.bidder_share" in got["buyer"]
    assert "payload.amount_minor" in got["buyer"]
    assert got["competitor"] == {
        "payload.title", "payload.country", "payload.currency",
        "payload.amount_minor",  # 1250万 >= 100万阈值 → 释放
    }
    assert got["public"] == {"payload.country"}
    # 严格递减
    assert got["regulator"] >= got["buyer"] > got["competitor"] > got["public"]


def test_threshold_below_hides_amount(seeded_store):
    s, _ = seeded_store
    small = {"payload": {**PAYLOAD, "amount_minor": 999_999}}
    assert "payload.amount_minor" not in visible_paths("competitor", small)


# ---------- DoD 核心：四角色版本 + 交叉泄漏为 0 ----------

def test_four_versions_cross_leak_zero(seeded_store):
    pkgs = _export_all(seeded_store)
    full_paths = {f"payload.{k}" for k in PAYLOAD}

    def deep_strings(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from deep_strings(v)
        elif isinstance(x, list):
            for v in x:
                yield from deep_strings(v)
        elif isinstance(x, str):
            yield x

    for role, pkg in pkgs.items():
        visible = set(pkg["disclosure"]["revealed_commitments"])
        hidden = full_paths - visible
        pkg_text = json.dumps(pkg, ensure_ascii=False)
        for path in hidden:
            field = path.removeprefix("payload.")
            value = PAYLOAD[field]
            # 键不得出现
            assert f'"{field}"' not in pkg_text, f"{role} 泄漏字段名 {field}"
            # 值不得出现（标量 → 字符串化后扫描；排除承诺/哈希等派生串）
            if isinstance(value, str):
                assert value not in pkg_text, f"{role} 泄漏 {field} 的值"
            else:
                vtxt = json.dumps(value, ensure_ascii=False)
                assert vtxt not in pkg_text, f"{role} 泄漏 {field} 的值 {vtxt}"
        # 隐藏字段不得有承诺（承诺本身也是信息）
        for path in hidden:
            assert path not in pkg["disclosure"]["revealed_commitments"]


def test_public_version_has_only_country(seeded_store):
    pkgs = _export_all(seeded_store)
    assert set(pkgs["public"]["subject"]["payload"]) == {"country"}
    # 链侧证据仍在：断网也能证"该对象上过链且被锚定"
    r = verify_role_package(pkgs["public"], ANCHOR_KEY, DISCLOSURE_KEY)
    assert r["status"] == "pass"


# ---------- 裁剪后版本仍过 C6 同款验证器 ----------

def test_all_role_versions_verify_pass(seeded_store):
    pkgs = _export_all(seeded_store)
    for role, pkg in pkgs.items():
        r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
        assert r["status"] == "pass", f"{role}: " + "; ".join(
            c["check"] for c in r["checks"] if not c["ok"]
        )
        names = [c["check"] for c in r["checks"]]
        for must in ("chain_segment", "subject_on_chain", "inclusion_proof",
                     "anchor_commitment", "disclosure_manifest",
                     "field_commitments", "no_uncommitted_field"):
            assert must in names


# ---------- 攻击面 ----------

def test_tampered_revealed_value_rejected(seeded_store):
    pkg = _export_all(seeded_store)["buyer"]
    pkg["subject"]["payload"]["amount_minor"] += 1  # 改一个披露字段
    r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
    assert r["status"] == "fail"
    assert "field_commitments" in _failed(r)


def test_role_swap_rejected(seeded_store):
    """拿 competitor 包冒充 regulator（改 role 字段）→ manifest 复算失败。"""
    pkg = _export_all(seeded_store)["competitor"]
    pkg["disclosure"]["role"] = "regulator"
    r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
    assert r["status"] == "fail"
    assert "disclosure_manifest" in _failed(r)


def test_hidden_field_injected_rejected(seeded_store):
    """攻击者把别的角色包里抄来的字段塞进 payload（未承诺）→ 结构性拒绝。"""
    pkg = _export_all(seeded_store)["public"]
    pkg["subject"]["payload"]["bidder_share"] = 0.99
    r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
    assert r["status"] == "fail"
    assert "no_uncommitted_field" in _failed(r)


def test_wrong_disclosure_key_rejected(seeded_store):
    pkg = _export_all(seeded_store)["competitor"]
    r = verify_role_package(pkg, ANCHOR_KEY, bytes.fromhex("aa" * 32))
    assert r["status"] == "fail"


def _failed(r):
    return {c["check"] for c in r["checks"] if not c["ok"]}
