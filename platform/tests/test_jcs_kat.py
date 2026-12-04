"""C1 KAT —— RFC 8785 官方测试向量。

来源：RFC 8785 正文 3.2.2 / 3.2.3 与 Appendix B Table 1（rfc-editor.org 原文）。
DoD（README 第四节 C1）：有 KAT；同内容不同字段顺序 → 同哈希。
"""

import json
import struct

import pytest

from core.normalize.jcs import (
    CanonicalizationError,
    canonicalize,
    canonicalize_bytes,
    sha256_of_canonical,
)

# ---------------------------------------------------------------------------
# RFC 8785 §3.2.2/§3.2.3 组合向量：数字序列化 + 字符串转义 + 属性排序
# ---------------------------------------------------------------------------

COMBINED_INPUT_RAW = (
    '{"numbers":[333333333.33333329, 1E30, 4.50, 2e-3, '
    '0.000000000000000000000000001],'
    '"string":"\\u20ac$\\u000F\\u000aA\'\\u0042\\u0022\\u005c\\\\\\"\\/",'
    '"literals":[null, true, false]}'
)


def test_rfc8785_combined_vector():
    obj = json.loads(COMBINED_INPUT_RAW)
    # RFC §3.2.2 期望输出的 string 字段值，逐字符构造，避免手写转义出错：
    # 输入 "\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\/" 共 13 个字符，
    # 序列化为 €$\u000f\nA'B\"\\\\\"/（值本身含 quote、两个反斜杠、quote、slash）。
    expected_string_value = "".join(
        ["€", "$", "\x0f", "\n", "A", "'", "B", '"', "\\", "\\", '"', "/"]
    )
    expected = json.dumps(
        {
            "literals": [None, True, False],
            "numbers": [333333333.3333333, 1e30, 4.5, 0.002, 1e-27],
            "string": expected_string_value,
        },
        separators=(",", ":"),  # JCS 紧凑分隔符
        ensure_ascii=False,     # JCS 不转义非控制字符（€ 直接输出）
    )
    # json.dumps 的数字输出与 JCS/ECMAScript 口径一致性由 NUMBER_VECTORS 用例覆盖；
    # 此处对 string 字段做字符级断言，确保转义口径正确。
    canon = canonicalize(obj)
    assert json.loads(canon) == json.loads(expected)
    assert '"string":"€$\\u000f\\nA\'B\\"\\\\\\\\\\"/"' in canon


# ---------------------------------------------------------------------------
# RFC 8785 §3.2.3 字符串排序向量（UTF-16 排序语义）
# ---------------------------------------------------------------------------

STRING_SORT_INPUT_RAW = (
    '{"\\u20ac":"Euro Sign",'
    '"\\r":"Carriage Return",'
    '"\\ufb33":"Hebrew Letter Dalet With Dagesh",'
    '"1":"One",'
    '"\\ud83d\\ude00":"Emoji: Grinning Face",'
    '"\\u0080":"Control",'
    '"\\u00f6":"Latin Small Letter O With Diaeresis"}'
)

# RFC 原文给出的排序顺序（按值列出）：
STRING_SORT_EXPECTED_KEY_ORDER = ["\r", "1", "\x80", "ö", "€", "😀", "דּ"]


def test_rfc8785_string_subsorting():
    obj = json.loads(STRING_SORT_INPUT_RAW)
    canon = canonicalize(obj)
    got_order = list(json.loads(canon).keys())
    assert got_order == STRING_SORT_EXPECTED_KEY_ORDER


# ---------------------------------------------------------------------------
# RFC 8785 Appendix B Table 1 数字向量（IEEE 754 hex → 期望 JSON 表示）
# ---------------------------------------------------------------------------

NUMBER_VECTORS = [
    ("0000000000000000", "0"),
    ("8000000000000000", "0"),  # minus zero
    ("0000000000000001", "5e-324"),
    ("8000000000000001", "-5e-324"),
    ("7fefffffffffffff", "1.7976931348623157e+308"),
    ("ffefffffffffffff", "-1.7976931348623157e+308"),
    ("4340000000000000", "9007199254740992"),
    ("c340000000000000", "-9007199254740992"),
    ("44b52d02c7e14af5", "9.999999999999997e+22"),
    ("44b52d02c7e14af6", "1e+23"),
    ("44b52d02c7e14af7", "1.0000000000000001e+23"),
    ("444b1ae4d6e2ef4e", "999999999999999700000"),
    ("444b1ae4d6e2ef4f", "999999999999999900000"),
    ("444b1ae4d6e2ef50", "1e+21"),
    ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
    ("3eb0c6f7a0b5ed8d", "0.000001"),
    ("41b3de4355555553", "333333333.3333332"),
    ("41b3de4355555554", "333333333.33333325"),
    ("41b3de4355555555", "333333333.3333333"),
    ("41b3de4355555556", "333333333.3333334"),
    ("41b3de4355555557", "333333333.33333343"),
    ("becbf647612f3696", "-0.0000033333333333333333"),
    ("43143ff3c1cb0959", "1424953923781206.2"),  # round to even
]


@pytest.mark.parametrize("ieee754_hex,expected_json", NUMBER_VECTORS)
def test_rfc8785_number_table(ieee754_hex, expected_json):
    value = struct.unpack(">d", bytes.fromhex(ieee754_hex))[0]
    assert canonicalize(value) == expected_json


# ---------------------------------------------------------------------------
# 非法值必须报错（RFC：NaN/Infinity 不允许出现在 JSON 中，实现 MUST 报错终止）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected(bad):
    with pytest.raises(CanonicalizationError):
        canonicalize({"x": bad})


# ---------------------------------------------------------------------------
# DoD：同内容不同字段顺序 → 同哈希（C1 验收标准第二条）
# ---------------------------------------------------------------------------

def _payload_variant_a():
    return {
        "amount_minor": 38525000000,
        "koujing": {"kind": "active", "detail": "在招"},
        "name": "Oman road tender",
        "is_estimate": False,
    }


def _payload_variant_b():
    # 同内容，字段插入顺序不同 + 嵌套字典顺序不同
    return {
        "name": "Oman road tender",
        "is_estimate": False,
        "koujing": {"detail": "在招", "kind": "active"},
        "amount_minor": 38525000000,
    }


def test_field_order_invariance_same_hash():
    a = sha256_of_canonical(_payload_variant_a())
    b = sha256_of_canonical(_payload_variant_b())
    assert a == b
    assert a.startswith("sha256:")


def test_hash_changes_when_content_changes():
    a = _payload_variant_a()
    h1 = sha256_of_canonical(a)
    a["amount_minor"] += 1
    assert sha256_of_canonical(a) != h1


def test_canonicalize_bytes_returns_utf8():
    blob = canonicalize_bytes({"k": "€"})
    assert isinstance(blob, bytes)
    assert "€".encode("utf-8") in blob
