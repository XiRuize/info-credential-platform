# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date
from typing import Any

from .config import FX_TO_USD


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    s = str(value).replace("\ufeff", "")
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def norm_name(value: Any) -> str:
    s = clean_text(value).lower()
    s = re.sub(r"[\s\u3000·•.,，。()（）\[\]【】/\\\-—_]+", "", s)
    return s


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def stable_id(prefix: str, *parts: Any, length: int = 12) -> str:
    raw = "|".join(clean_text(p) for p in parts)
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:length]}"


def parse_date(value: Any) -> str | None:
    s = clean_text(value)
    if not s:
        return None
    m = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", s)
    if not m:
        return None
    try:
        y, mo, d = (int(x) for x in m.groups())
        if y < 1900 or y > 2100:
            return None
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if not math.isnan(float(value)) else None
    s = clean_text(value).replace(",", "")
    if not s or s in {"—", "-", "N/A", "n/a", "未披露", "未上榜", "待补充"}:
        return None
    m = re.match(r"^-?\d+(\.\d+)?$", s)
    return float(s) if m else None


CURRENCY_CODE = {
    "美元": "USD",
    "元": "CNY",
    "人民币": "CNY",
    "新元": "SGD",
    "港元": "HKD",
    "港币": "HKD",
    "欧元": "EUR",
    "英镑": "GBP",
    "泰铢": "THB",
    "雷亚尔": "BRL",
    "日元": "JPY",
}


def parse_amount_usd(text: str) -> tuple[float | None, float | None, str | None]:
    """Parse the first CNY/foreign-currency amount in a sentence.

    Returns (low_usd_million, high_usd_million, currency). The conversion is
    an estimate and is always labelled as such by the caller. The function
    deliberately only reads explicit money amounts; it never infers value
    from MW/GWh/tonnage.
    """
    s = clean_text(text)
    if not s:
        return None, None, None
    # e.g. 12.44亿元 / 1亿至1.2亿美元 / 90.337亿巴西雷亚尔（约16.42亿美元）
    pattern = re.compile(
        r"(?P<a>\d[\d,]*(?:\.\d+)?)\s*(?P<u1>亿|万)?\s*"
        r"(?:(?:至|到|-|–|—|~)\s*(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?P<u2>亿|万)?)?\s*"
        r"(?:巴西)?(?P<cur>美元|人民币|港元|港币|新元|欧元|英镑|泰铢|雷亚尔|日元|元)"
    )
    m = pattern.search(s)
    if not m:
        return None, None, None
    cur = CURRENCY_CODE.get(m.group("cur"), "CNY")
    mult = {"亿": 1e8, "万": 1e4, None: 1.0}
    a = float(m.group("a").replace(",", "")) * mult.get(m.group("u1"), 1.0)
    if m.group("b"):
        b = float(m.group("b").replace(",", "")) * mult.get(m.group("u2") or m.group("u1"), 1.0)
    else:
        b = a
    low, high = sorted([a, b])
    rate = FX_TO_USD.get(cur, 1.0)
    return round(low / rate / 1e6, 3), round(high / rate / 1e6, 3), cur


def extract_amount_text(text: str) -> str:
    s = clean_text(text)
    pattern = re.compile(
        r"\d[\d,]*(?:\.\d+)?\s*(?:亿|万)?\s*"
        r"(?:(?:至|到|-|–|—|~)\s*\d[\d,]*(?:\.\d+)?\s*(?:亿|万)?)?\s*"
        r"(?:巴西)?(?:美元|人民币|港元|港币|新元|欧元|英镑|泰铢|雷亚尔|日元|元)"
    )
    m = pattern.search(s)
    return m.group(0) if m else ""


def confidence_high(confidence: str) -> bool:
    return clean_text(confidence).startswith("高") or clean_text(confidence).startswith("已核验")


def confidence_score(confidence: str) -> int:
    c = clean_text(confidence)
    if c.startswith("高") or c.startswith("已核验"):
        return 100
    if c.startswith("中") or c.startswith("部分核验"):
        return 65
    if c.startswith("低") or c.startswith("未核验"):
        return 30
    return 50


def strip_point_suffix(code: str) -> str:
    s = clean_text(code).upper()
    s = re.sub(r"\.(SH|SZ|BJ|HK|SS)$", "", s)
    return s


def money_m(value: Any) -> float | None:
    """Existing product data is in 亿美元; convert to 百万美元."""
    n = parse_number(value)
    return None if n is None else round(n * 100.0, 3)
