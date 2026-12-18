# -*- coding: utf-8 -*-
"""Deterministic progress inference.

The text-only inference is deliberately rule-based: every stage carries the
matched phrase so the UI can show why it was assigned. LLM extraction can be
added as a *candidate generator* later, but it must not silently replace this
reproducible layer.
"""
from __future__ import annotations

import re
from typing import Any

from .normalize import clean_text

STAGES = [
    ("S0", "规划/意向"),
    ("S1", "准入/筹备"),
    ("S2", "订单/签约"),
    ("S3", "建设/交付"),
    ("S4", "运营/投产"),
    ("S5", "扩张/并购"),
]
STAGE_LABEL = dict(STAGES)
STAGE_SCORE = {"S0": 15, "S1": 35, "S2": 55, "S3": 70, "S4": 85, "S5": 92}
STAGE_ORDER = {code: i for i, (code, _) in enumerate(STAGES)}

_ORDER = re.compile(r"中标|签约|签署|合同生效|签订合同|框架协议|订单|供货|承接|提供.{0,20}(?:设备|系统|服务|产品)")
_PLAN = re.compile(r"拟|计划|规划|考虑|意向|考察|筹备|研究|评估")
_APPROVAL = re.compile(r"获批|批准|核准|备案|注册|设立|新设|拿地|购置土地|租赁|选址|增资|投资协议|开工|启动|参股|追加投资|新增.{0,10}厂|扩产")
_BUILD = re.compile(r"在建|建设|施工|开工|执行中|全面施工|工程实施")
_OPERATE = re.compile(r"投产|开始生产|正式生产|并网|并网发电|下线|竣工|投入运营|开业|已运营")
_EXPAND = re.compile(r"完成收购|完成交割|完成并购|完成.{0,10}收购|收购.{0,20}完成|完成控股|增资|新建工厂|新工厂|合资建设|再投资|新增.{0,10}厂")
_INTENT = re.compile(r"计划|考虑|意向|考察|战略合作|合作意向|出海|全球化|海外布局")


def stage_label(code: str) -> str:
    return STAGE_LABEL.get(code, "未知")


def stage_score(code: str) -> int:
    return STAGE_SCORE.get(code, 0)


def _has(pattern: re.Pattern[str], text: str) -> str:
    m = pattern.search(text)
    return m.group(0) if m else ""


def infer_stage(text: Any) -> tuple[str, str, str]:
    """Infer a progression stage and return (code, label, matched_phrase)."""
    s = clean_text(text)
    if not s:
        return "S0", STAGE_LABEL["S0"], ""

    planned = bool(_PLAN.search(s))
    order = _has(_ORDER, s)
    operate = _has(_OPERATE, s)
    expand = _has(_EXPAND, s)
    build = _has(_BUILD, s)
    approval = _has(_APPROVAL, s)
    intent = _has(_INTENT, s)

    # A plan that includes a future operation/expansion is still preparation,
    # not evidence that the operation has already started.
    if expand and not (planned and not re.search(r"完成收购|完成交割|完成并购|已|完成", s)):
        return "S5", STAGE_LABEL["S5"], expand
    if operate and not (planned and not re.search(r"已|正式|开始|并网|下线|竣工", s)):
        return "S4", STAGE_LABEL["S4"], operate
    if order:
        return "S2", STAGE_LABEL["S2"], order
    if build:
        return "S3", STAGE_LABEL["S3"], build
    if approval:
        return "S1", STAGE_LABEL["S1"], approval
    if planned or intent:
        matched = intent or _has(_PLAN, s) or ("计划" if planned else "")
        return "S0", STAGE_LABEL["S0"], matched
    return "S0", STAGE_LABEL["S0"], ""


def stage_from_project_status(status: Any) -> tuple[str, str, str]:
    s = clean_text(status)
    if any(k in s for k in ("已移交", "已完工", "已竣工", "已投产", "运营")):
        return "S4", STAGE_LABEL["S4"], s
    if any(k in s for k in ("执行中", "施工", "在建")):
        return "S3", STAGE_LABEL["S3"], s
    if any(k in s for k in ("已签约", "已中标", "已授标", "已获授标", "框架协议", "签约", "中标")):
        return "S2", STAGE_LABEL["S2"], s
    return "S2", STAGE_LABEL["S2"], s
