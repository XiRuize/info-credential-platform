# -*- coding: utf-8 -*-
"""公告正文（PDF 文本）→ 可入库的条款级字段。

解决的问题
----------
标题只能告诉「发生了什么事」，说不清「多少钱、去哪个国家、对手是谁」。
标题口径下 ODI 国别识别率约 32.8%、中标 2.4%（见 v4 缺口登记），因为大量标题写的是
「关于对外投资的公告」，国别只在正文里。本模块把正文抽成四类字段：

- 金额：按「合同金额/交易金额/投资总额/中标金额」等关键词就近取值，转百万美元区间；
- 国别：按「在<国>设立/建设/收购」「<国>子公司/项目」等句式定位目的地，避免把
  「本公司在中国」误当境外；
- 对手方：交易对方/中标人/业主/买方 等句式；
- 标的：合同/协议的标的物（用于人工复核时一眼看懂）。

设计约束：纯函数、不联网、不写库；对同一段文本必须可重复得到同一结果（可单测）。
抽不到就返回空值并降置信度，**不猜**。
"""
from __future__ import annotations

import re
from typing import Any

from .parsers import COUNTRY_CANON, COUNTRIES, strip_em

# 单位 → 百万美元（与 warehouse/build.py 的 USD 口径一致：1 亿美元 = 100 百万美元，
# 人民币按 7.1、港元按 7.8 折算；汇率是口径参数，改这里等于改全站金额刻度）
USD_MN = {
    "亿美元": 100.0, "万美元": 0.01, "亿美元整": 100.0,
    "亿元": 14.08, "万元": 0.001408, "元": 1.408e-7,
    "亿港元": 12.82, "万港元": 0.001282, "港元": 1.282e-5,
    "亿": 14.08, "万": 0.001408,
    "百万美元": 1.0, "千美元": 0.001,
    "欧元": 1.08e-6, "万欧元": 0.0108, "亿欧元": 108.0,
}

NUM = r"([0-9][0-9,，]*(?:\.[0-9]+)?)"
UNIT = r"(亿美元|万美元|亿元|万元|亿港元|万港元|百万美元|千美元|亿欧元|万欧元|港元|美元|欧元|元|亿|万)"
AMOUNT_RE = re.compile(r"(?:人民币|RMB|￥|USD|美元)?\s*" + NUM + r"\s*" + UNIT)

# 金额关键词：按公告类目给不同权重——中标的「合同金额」是中标价，不是「项目总投资」；
# 对外投资的「投资总额」才是这笔钱。权重按距离衰减：越近越可信。
AMOUNT_KEYS_BY_CATEGORY = {
    "中标合同": ["中标价", "中标总价", "中标价格", "中标金额", "合同金额", "合同总价",
                 "合同价", "签约金额", "成交金额", "框架协议金额", "合同价款"],
    "境外投资": ["投资总额", "项目总投资", "总投资额", "总投资", "投资额", "增资金额",
                 "出资额", "交易金额", "交易对价", "收购价款", "投资规模"],
    "境外融资": ["发行规模", "募集资金", "发行金额", "融资规模", "债券规模", "交易金额"],
    "增资扩产": ["投资总额", "项目总投资", "总投资", "增资金额", "投资额", "建设投资"],
}
AMOUNT_KEYS_GENERIC = ["金额", "价款", "对价", "预算", "概算", "合计", "总计", "总金额", "费用"]

CATEGORY_GROUP_WEIGHT = 4
GENERIC_WEIGHT = 2
MAX_KEYWORD_DISTANCE = 180

COUNTRY_ALT = "|".join(sorted((re.escape(c) for c in COUNTRIES), key=len, reverse=True))
_RES = r"[A-Za-z\u4e00-\u9fa5]{0,15}"
DEST_PATTERNS = [
    re.compile(r"在\s*(" + COUNTRY_ALT + r")\s*(?:境内|地区)?\s*(?:设立|新设|投资|建设|收购|参股|注册|成立|实施|运营|开展)"),
    re.compile(r"(" + COUNTRY_ALT + r")\s*(?:全资子公司|控股子公司|子公司|分公司|代表处|办事处|生产基地|工厂|项目部|公司)"),
    re.compile(r"(?:向|对)\s*(" + COUNTRY_ALT + r")\s*(?:出口|销售|供货|提供|投资)"),
    re.compile(r"(" + COUNTRY_ALT + r")\s*(?:市场|地区|区域)\s*(?:收入|业务|销售)"),
    re.compile(r"(?:位于|地处|坐落于)\s*(" + COUNTRY_ALT + r")"),
    re.compile(r"(" + COUNTRY_ALT + r")\s*" + _RES + r"(?:铜矿|金矿|锂矿|铁矿|煤矿|矿山|矿场|油田|气田|"
               r"电站|光伏|风电|港口|码头|铁路|公路|大桥|工业园区|产业园|工厂|生产基地|基地|项目)"),
    re.compile(r"(?:设立|新设|成立|注册|投资|并购|收购)(?:在|于)?\s*(" + COUNTRY_ALT + r")"),
    re.compile(r"(?:境外|海外)(?:子公司|项目|业务)(?:位于|在|分布(?:于)?)\s*(" + COUNTRY_ALT + r")"),
    # 「（墨西哥）有限公司」「注册地为英国伦敦」「位于西非马里锂矿」——正文最常见的三种写法
    re.compile(r"[（(]\s*(" + COUNTRY_ALT + r")\s*[)）]"),
    re.compile(r"注册地(?:址)?(?:为|在|位于)\s*(" + COUNTRY_ALT + r")"),
    re.compile(r"位于[^。；，]{0,10}?(" + COUNTRY_ALT + r")"),
    re.compile(r"(" + COUNTRY_ALT + r")\s*(?:交易所|证券交易所|监管局|税务局|海关|政府|央行|中央银行|法院)"),
]
COUNTRY_BLACKLIST = {"中国"}   # 「在中国设立」不是出海

COUNTERPARTY_PATTERNS = [
    re.compile(r"(?:交易对方|交易对手方|对手方|中标人|中标单位|中标供应商|客户|买方|业主|发包人)"
               r"\s*(?:为|是|系|：|:)\s*([^\s，。；、：:（(]{2,40})"),
    re.compile(r"(?:与|向)\s*([^\s，。；、：:（(]{2,40}?)\s*(?:签署|签订|达成|订立)"),
]
SUBJECT_PATTERNS = [
    re.compile(r"(?:签署|签订|订立|中标)\s*(?:《)?([^，。；、]{4,50}?)(?:》)?\s*(?:的)?(?:合同|协议|订单)"),
    re.compile(r"关于\s*([^，。；]{4,50}?)\s*(?:的)?(?:公告|合同|协议)"),
]
OVERSEAS_ENTITY_PATTERNS = [
    re.compile(r"在\s*(" + COUNTRY_ALT + r")\s*(?:设立|新设|投资设立)\s*(?:全资|控股|参股)?\s*子公司"
               r"[^。；]{0,40}?(?:名称|名为|，|,)\s*(?:为|：|:)?\s*([^\s，。；、]{2,40}?(?:公司|有限会社|株式会社))"),
]


def flatten(text: str) -> str:
    """PDF 换行会把一句话拆断，这里只合并换行、清掉全角空格，保留半角空格的语义。"""
    t = (text or "").replace("\u3000", "").replace("\xa0", " ")
    t = re.sub(r"[ \t]*\n[ \t]*", "", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t


def _to_float(num: str) -> float | None:
    try:
        return float(num.replace(",", "").replace("，", ""))
    except ValueError:
        return None


def extract_amounts(text: str) -> list[dict[str, Any]]:
    """列出正文里所有「数字+单位」金额（百万美元），带位置与上下文。"""
    out: list[dict[str, Any]] = []
    for m in AMOUNT_RE.finditer(text):
        num = _to_float(m.group(1))
        unit = m.group(2)
        factor = USD_MN.get(unit)
        if not num or factor is None:
            continue
        usd = num * factor
        if usd <= 0:
            continue
        out.append({"text": m.group(0).strip(), "value_mn_usd": round(usd, 4),
                    "unit": unit, "start": m.start(), "end": m.end()})
    return out


def _key_positions(text: str, category: str | None) -> list[tuple[int, int, str]]:
    keys = AMOUNT_KEYS_BY_CATEGORY.get(category or "", [])
    pos: list[tuple[int, int, str]] = []
    for k in keys:
        for m in re.finditer(re.escape(k), text):
            pos.append((m.start(), CATEGORY_GROUP_WEIGHT, k))
    for k in AMOUNT_KEYS_GENERIC:
        for m in re.finditer(re.escape(k), text):
            pos.append((m.start(), GENERIC_WEIGHT, k))
    return pos


def pick_amount(text: str, amounts: list[dict[str, Any]] | None = None, *,
                category: str | None = None) -> dict[str, Any]:
    """按「类目关键词 + 距离」挑这笔交易的规模；没有关键词就取最大金额并降置信度。"""
    amounts = amounts if amounts is not None else extract_amounts(text)
    if not amounts:
        return {"amount_text": None, "amount_usd_low": None, "amount_usd_high": None,
                "amount_kind": None, "amount_confidence": "无"}
    positions = _key_positions(text, category)
    best: tuple[tuple[int, float], dict, str | None, int] | None = None
    for a in amounts:
        score, kind, dist = 0, None, 10 ** 9
        for p, weight, key in positions:
            d = 0 if a["start"] <= p <= a["end"] else min(abs(p - a["start"]), abs(p - a["end"]))
            if d > MAX_KEYWORD_DISTANCE:
                continue
            s = weight if d <= 60 else max(1, weight - 2)
            if s > score or (s == score and d < dist):
                score, kind, dist = s, key, d
        rank = (score, a["value_mn_usd"])
        if best is None or rank > best[0]:
            best = (rank, a, kind, dist)
    assert best is not None
    score, a, kind, dist = best[0][0], best[1], best[2], best[3]
    conf = "高" if score >= CATEGORY_GROUP_WEIGHT else ("中" if score >= GENERIC_WEIGHT else "低")
    return {"amount_text": a["text"], "amount_usd_low": round(a["value_mn_usd"] * 0.85, 4),
            "amount_usd_high": round(a["value_mn_usd"] * 1.15, 4), "amount_kind": kind,
            "amount_confidence": conf}


def extract_countries(text: str) -> list[str]:
    """按「目的地句式」抽国别；只认句式，不认「本公司注册在中国」这类表述。"""
    hits: list[tuple[int, str]] = []
    for pat in DEST_PATTERNS:
        for m in pat.finditer(text):
            name = m.group(1)
            if name in COUNTRY_BLACKLIST:
                continue
            hits.append((m.start(), COUNTRY_CANON.get(name, name)))
    seen: list[str] = []
    for _, name in sorted(hits):
        if name not in seen:
            seen.append(name)
    return seen


def extract_counterparty(text: str) -> str | None:
    for pat in COUNTERPARTY_PATTERNS:
        for m in pat.finditer(text):
            cand = m.group(1).strip(" 　，。；、：:")
            if 2 <= len(cand) <= 40 and not re.fullmatch(r"[0-9.%]+", cand):
                return cand
    return None


def extract_subject(text: str, title: str | None = None) -> str | None:
    for pat in SUBJECT_PATTERNS:
        for m in pat.finditer(text):
            cand = m.group(1).strip(" 　，。；、：:《》")
            if 4 <= len(cand) <= 50:
                return cand
    t = strip_em(title or "")
    return t.replace("的公告", "").strip() or None


def extract_overseas_entity(text: str) -> tuple[str | None, str | None]:
    for pat in OVERSEAS_ENTITY_PATTERNS:
        m = pat.search(text)
        if m:
            return COUNTRY_CANON.get(m.group(1), m.group(1)), m.group(2)
    return None, None


def parse_document(text: str, *, title: str | None = None,
                   category: str | None = None) -> dict[str, Any]:
    """正文 → 条款级字段。所有字段都可能为 None；不猜、不补。"""
    flat = flatten(text)
    amounts = extract_amounts(flat)
    amt = pick_amount(flat, amounts, category=category)
    countries = extract_countries(flat)
    ent_country, ent_name = extract_overseas_entity(flat)
    if ent_country and ent_country not in countries:
        countries.insert(0, ent_country)
    subject = extract_subject(flat, title)
    return {
        "amount_text": amt["amount_text"],
        "amount_usd_low": amt["amount_usd_low"],
        "amount_usd_high": amt["amount_usd_high"],
        "amount_kind": amt["amount_kind"],
        "amount_confidence": amt["amount_confidence"],
        "amounts_found": len(amounts),
        "country": countries[0] if countries else None,
        "country_all": countries,
        "counterparty": extract_counterparty(flat),
        "subject": subject,
        "overseas_entity": ent_name,
        "overseas_entity_country": ent_country,
        "text_chars": len(flat),
    }