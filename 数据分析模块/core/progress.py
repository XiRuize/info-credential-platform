# -*- coding: utf-8 -*-
"""Multi-signal progress inference (看得懂).

A single announcement tells you an action happened. Progress needs the *sequence*:
意向 → 准入 → 订单 → 建设 → 运营 → 扩张. So this module works on the entity's
whole signal history, not on one row:

* stage = the highest stage that still has fresh evidence (``FRESH_DAYS``);
  stale evidence is kept but cannot push a company forward;
* momentum = stage of the newer half minus stage of the older half;
* next_step = the stage after the current one, plus what to watch for;
* transitions are written to ``stage_events`` with ``is_transition=1``.

Every output keeps the supporting signal id and matched phrase, so the page can
answer "why is this company at S3?" with a click.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from .config import AS_OF
from .db import insert
from .normalize import clean_text, stable_id
from .stage import STAGE_LABEL, STAGE_ORDER, STAGE_SCORE

FRESH_DAYS = 540

GRADE_BONUS = {"L1": 6, "L2": 3, "L3": 1, "L4": 0}

NEXT_STEP = {
    "S0": ("S1", "看是否出现境外主体设立/备案/资质准入；对应账户开立与资本金汇出"),
    "S1": ("S2", "看是否中标或签约；对应投标保函 → 履约保函 → 信用证"),
    "S2": ("S3", "看是否开工/发货；对应贸易融资、进度款、设备预付款"),
    "S3": ("S4", "看是否投产/并网/验收；对应运营期结算、现金归集"),
    "S4": ("S5", "看是否扩产或并购；对应项目贷、再融资、跨境并购"),
    "S5": ("S5", "扩张期；关注再融资、集团资金池与汇率对冲加码"),
}

WATCH = {
    "S0": ["设立境外子公司", "境外投资备案", "海外办事处/代表处"],
    "S1": ["资格预审通过", "投标/中标公告", "框架协议"],
    "S2": ["开工/首批发货", "履约保函", "信用证开立"],
    "S3": ["投产/并网/验收", "运营维护合同", "当地招聘"],
    "S4": ["二期扩产", "运维续约", "本地采购"],
    "S5": ["并购交割", "新设工厂", "银团贷款"],
}


def _rank(stage: str) -> int:
    return STAGE_ORDER.get(stage, 0)


def infer(conn: sqlite3.Connection) -> dict[str, Any]:
    today = date.fromisoformat(AS_OF)
    fresh_from = (today - timedelta(days=FRESH_DAYS)).isoformat()
    entities = [r["entity_id"] for r in conn.execute(
        "SELECT DISTINCT entity_id FROM signals WHERE entity_id IS NOT NULL AND entity_id<>''")]
    funnel = {code: 0 for code in STAGE_LABEL}
    transitions = 0
    moved = []
    for eid in entities:
        sigs = [dict(r) for r in conn.execute(
            "SELECT signal_id,stage,stage_label,event_date,source_grade,action,title,country,evidence_id "
            "FROM signals WHERE entity_id=? ORDER BY COALESCE(event_date,'') ASC, signal_id", (eid,))]
        if not sigs:
            continue
        prev_stage = ""
        for s in sigs:
            if s["stage"] and s["stage"] != prev_stage:
                insert(conn, "stage_events", {
                    "se_id": stable_id("se", s["signal_id"], s["stage"], length=14),
                    "entity_id": eid, "stage": s["stage"],
                    "stage_label": STAGE_LABEL.get(s["stage"], ""),
                    "observed_at": s["event_date"] or AS_OF,
                    "basis_signal": clean_text(s["title"])[:140],
                    "matched": clean_text(s["action"])[:40],
                    "country": s["country"] or "", "evidence_id": s["evidence_id"] or "",
                    "is_transition": 1 if prev_stage and _rank(s["stage"]) > _rank(prev_stage) else 0,
                    "prev_stage": prev_stage,
                })
                if prev_stage and _rank(s["stage"]) > _rank(prev_stage):
                    transitions += 1
                prev_stage = s["stage"]

        fresh = [s for s in sigs if (s["event_date"] or "") >= fresh_from]
        pool = fresh or sigs
        best = max(pool, key=lambda s: (_rank(s["stage"]), s["event_date"] or "", GRADE_BONUS.get(s["source_grade"], 0)))
        stage = best["stage"] or "S0"
        funnel[stage] = funnel.get(stage, 0) + 1

        # momentum：前后两半的阶段差
        half = max(1, len(sigs) // 2)
        early = max(_rank(s["stage"]) for s in sigs[:half])
        late = max(_rank(s["stage"]) for s in sigs[half:]) if len(sigs) > half else early
        momentum = "上升" if late > early else ("持平" if late == early else "回落")

        nxt, hint = NEXT_STEP.get(stage, ("S5", ""))
        conn.execute(
            "UPDATE entities SET stage=?, stage_label=? WHERE entity_id=?",
            (stage, STAGE_LABEL.get(stage, ""), eid))
        moved.append({
            "entity_id": eid, "stage": stage, "fresh": len(fresh), "signals": len(sigs),
            "momentum": momentum, "next": nxt, "next_hint": hint,
            "watch": WATCH.get(stage, []), "basis": clean_text(best["title"])[:120],
        })

    # 漏斗转化（相邻阶段）
    order = ["S0", "S1", "S2", "S3", "S4", "S5"]
    conv = []
    for a, b in zip(order, order[1:]):
        na, nb = funnel.get(a, 0), funnel.get(b, 0)
        conv.append({"from": a, "to": b, "from_n": na, "to_n": nb,
                     "rate": round(100.0 * nb / na, 1) if na else None})
    return {"entities": len(entities), "funnel": funnel, "transitions": transitions,
            "conversion": conv, "moved_sample": moved[:5]}


def progress_index(signals: list[dict[str, Any]], stage: str, amount_high: float | None,
                   confidence_grade: str) -> int:
    """0-100 score that combines stage depth, evidence freshness and money size."""
    import math

    base = STAGE_SCORE.get(stage, 0)
    fresh = sum(1 for s in signals if (s.get("event_date") or "") >= (date.fromisoformat(AS_OF) - timedelta(days=180)).isoformat())
    fresh_score = min(100.0, 20.0 + fresh * 12.0) if fresh else 15.0
    money = 0.0
    if amount_high and amount_high > 0:
        money = min(100.0, math.log10(amount_high + 1) / math.log10(5000.0) * 100.0)
    return int(round(0.45 * base + 0.30 * fresh_score + 0.15 * money + 0.10 * GRADE_BONUS.get(confidence_grade, 2) * 5))