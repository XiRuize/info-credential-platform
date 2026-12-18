# -*- coding: utf-8 -*-
"""出海意愿 / 战略 / 风险 / 信用分析层（契约 compass.v4.enterprise/1）。

输入（只读）：
  - 数据分析模块/分析产物/企业出海识别/out/企业出海评分_全量.csv（UTF-8-BOM，57 列）
  - 同目录 校验结果.json（收敛效度 AUC / 阳性样本 / 口径计数）
  - v4 只读物化库 company_360（公司元数据补齐：行业 / 省份 / 阶段）

所有业务数字在调用时从 CSV / DB 实时计算；缺失值返回 None（JSON 序列化为 null），
不臆造、不写死业务数值。方法学权重与分级标签属于方法说明常量，不是业务 KPI。
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

CST = timezone(timedelta(hours=8))

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "数据分析模块" / "分析产物" / "企业出海识别" / "out"
CSV_PATH = OUT_DIR / "企业出海评分_全量.csv"
VALIDATION_PATH = OUT_DIR / "校验结果.json"
METHOD_DOC = ROOT / "数据分析模块" / "分析产物" / "企业出海识别" / "企业出海识别-方法与结果.md"

# rows 中输出的字段（按契约 1.1 顺序）
NUMERIC_FIELDS = [
    "oei", "oei_behavior", "oei_revenue", "oei_deal", "oei_lei", "oei_ip", "oei_scale",
    "odr", "occ", "overseas_ratio", "overseas_income_yuan",
    "overseas_signal_events", "capacity_events", "market_events", "ip_events", "intl_ip_events",
    "inv_docs", "inv_amount_musd", "fin_docs", "fin_amount_musd", "contract_docs",
    "contract_amount_musd", "deal_countries", "sanctions_hit", "legal_events", "severe_events",
    "overseas_linked_legal_events", "pccz_direct_events", "pccz_related_events", "auction_events",
]
TEXT_FIELDS = [
    "strategy", "strategy_flags", "odr_level", "occ_tier", "confidence",
    "deal_country_list", "lei_status", "missing",
]
ROW_FIELDS = NUMERIC_FIELDS + TEXT_FIELDS

STRATEGY_ORDER = ["资本出海型", "产能出海型", "市场开拓型", "贸易/渠道型", "弱信号/待验证", "未出海/无证据"]
ODR_LEVEL_ORDER = ["低", "关注", "中", "高"]
OCC_TIER_ORDER = ["A", "B", "C", "D"]
CONFIDENCE_ORDER = ["高", "中", "低"]

OEIParts = [
    {"key": "oei_behavior", "label": "行为信号", "max": 30, "desc": "境外投资 / 融资 / 中标合同 / 出海公告等行为信号强度"},
    {"key": "oei_revenue", "label": "收入暴露", "max": 25, "desc": "主营构成中境外收入占比与境外收入规模"},
    {"key": "oei_deal", "label": "落地金额与国别", "max": 20, "desc": "已披露境外投资 / 融资 / 合同金额与落地国别数量"},
    {"key": "oei_lei", "label": "境外主体识别", "max": 10, "desc": "GLEIF LEI 等境外法律主体识别结果"},
    {"key": "oei_ip", "label": "知识产权国际化", "max": 10, "desc": "国际专利 / 涉外知识产权信号"},
    {"key": "oei_scale", "label": "规模与能力", "max": 5, "desc": "公司规模与经营能力对出海承载度的调节项"},
]


def _now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _num(v: Any) -> float | int | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return int(f) if f.is_integer() else f


def _text(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _quantile(sorted_vals: list[float], q: float) -> float | None:
    """线性插值分位数；q 取 0.1/0.25/0.5/0.75/0.9。"""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    frac = pos - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


def _load_csv_rows() -> tuple[list[dict[str, Any]], int]:
    """读取评分 CSV；返回 (标准化行列表, 表头列数)。"""
    rows: list[dict[str, Any]] = []
    n_cols = 0
    with open(CSV_PATH, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        n_cols = len(reader.fieldnames or [])
        for raw in reader:
            secucode = _text(raw.get("secucode"))
            if not secucode:
                continue
            rec: dict[str, Any] = {"secucode": secucode, "sec_code": _text(raw.get("sec_code")),
                                   "company_id": "CN:" + secucode}
            for f in NUMERIC_FIELDS:
                rec[f] = _num(raw.get(f))
            for f in TEXT_FIELDS:
                rec[f] = _text(raw.get(f))
            rec["csv_name"] = _text(raw.get("name"))
            rec["csv_industry"] = _text(raw.get("industry"))
            rec["csv_province"] = _text(raw.get("province"))
            rows.append(rec)
    return rows, n_cols


def _load_validation() -> dict[str, Any]:
    if VALIDATION_PATH.exists():
        try:
            with open(VALIDATION_PATH, encoding="utf-8-sig") as fh:
                return json.load(fh)
        except Exception:
            return {}
    return {}


def _company_meta(con) -> dict[str, dict[str, Any]]:
    """company_360 元数据，按 company_id / secucode / 证券代码（数值前缀）三索引。

    CSV 中北交所挂牌代码后缀为 .NQ，company_360 中为 .BJ，按数值代码对齐。
    """
    out: dict[str, dict[str, Any]] = {}
    if con is None:
        return out
    try:
        rows = con.execute(
            "SELECT company_id, secucode, name, industry_l1, industry_l2, province, stage, stage_label "
            "FROM company_360"
        ).fetchall()
    except Exception:
        return out
    for r in rows:
        d = dict(r)
        out[d["secucode"]] = d
        out[d["company_id"]] = d
        code = d["secucode"].split(".")[0] if d["secucode"] else None
        if code:
            out[code] = d
    return out


def _group_summary(rows: list[dict[str, Any]], key: str, order: list[str]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r.get(key) or "未标注"].append(r)
    total = len(rows) or 1
    out: list[dict[str, Any]] = []
    for name in order:
        grp = groups.get(name)
        if grp is None:
            continue
        out.append({
            "name": name,
            "n": len(grp),
            "share": round(len(grp) / total, 4),
            "oei_mean": round(sum(x["oei"] or 0 for x in grp) / len(grp), 2),
            "odr_mean": round(sum(x["odr"] or 0 for x in grp) / len(grp), 2),
            "occ_mean": round(sum(x["occ"] or 0 for x in grp) / len(grp), 2),
            "overseas_ratio_mean": round(sum(x["overseas_ratio"] or 0 for x in grp) / len(grp), 4),
        })
    # 顺序表之外的类别补在末尾
    extra = [g for g in groups if g not in order]
    for name in extra:
        grp = groups[name]
        out.append({
            "name": name,
            "n": len(grp),
            "share": round(len(grp) / total, 4),
            "oei_mean": round(sum(x["oei"] or 0 for x in grp) / len(grp), 2),
            "odr_mean": round(sum(x["odr"] or 0 for x in grp) / len(grp), 2),
            "occ_mean": round(sum(x["occ"] or 0 for x in grp) / len(grp), 2),
            "overseas_ratio_mean": round(sum(x["overseas_ratio"] or 0 for x in grp) / len(grp), 4),
        })
    return out


def _mean(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 2) if vals else None


def build_enterprise_payload(con) -> dict[str, Any]:
    """组装企业出海意愿 / 战略 / 风险 / 信用 payload。"""
    rows_raw, n_cols = _load_csv_rows()
    validation = _load_validation()
    meta = _company_meta(con)

    rows: dict[str, dict[str, Any]] = {}
    joined: list[dict[str, Any]] = []
    for rec in rows_raw:
        m = (meta.get(rec["secucode"]) or meta.get(rec["company_id"])
             or meta.get(rec.get("sec_code")))
        if m is None:
            # 契约要求只输出能 join 到 company_360 的行；无元数据则丢弃
            continue
        rec["company_id"] = m.get("company_id") or rec["company_id"]
        rec["name"] = m.get("name") or rec["csv_name"]
        rec["industry_l1"] = m.get("industry_l1") or rec["csv_industry"]
        rec["industry_l2"] = m.get("industry_l2")
        rec["province"] = m.get("province") or rec["csv_province"]
        rec["stage"] = m.get("stage")
        rec["stage_label"] = m.get("stage_label")
        rows[rec["company_id"]] = {f: rec.get(f) for f in ROW_FIELDS}
        rows[rec["company_id"]].update({
            "name": rec["name"],
            "industry_l1": rec["industry_l1"],
            "industry_l2": rec["industry_l2"],
            "province": rec["province"],
            "stage": rec["stage"],
            "stage_label": rec["stage_label"],
        })
        joined.append(rec)

    n = len(joined)

    # ---- 分战略 / 风险档 / 信用档 / 置信度 ----
    strategy = _group_summary(joined, "strategy", STRATEGY_ORDER)

    def simple_groups(key: str, order: list[str]) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in joined:
            groups[r.get(key) or "未标注"].append(r)
        total = len(joined) or 1
        out = []
        for name in order:
            grp = groups.get(name)
            if grp is None:
                continue
            out.append({"level" if key == "odr_level" else ("tier" if key == "occ_tier" else "level"): name,
                        "n": len(grp), "share": round(len(grp) / total, 4)})
        return out

    odr_levels = simple_groups("odr_level", ODR_LEVEL_ORDER)
    occ_tiers = simple_groups("occ_tier", OCC_TIER_ORDER)
    confidence = simple_groups("confidence", CONFIDENCE_ORDER)

    # ---- 分位数（从 rows 现算） ----
    def quant_block(field: str) -> dict[str, float | None]:
        vals = sorted(r[field] for r in joined if r.get(field) is not None)
        return {
            "p10": _quantile(vals, 0.10), "p25": _quantile(vals, 0.25),
            "p50": _quantile(vals, 0.50), "p75": _quantile(vals, 0.75),
            "p90": _quantile(vals, 0.90), "max": round(vals[-1], 2) if vals else None,
        }

    quantiles = {"oei": quant_block("oei"), "odr": quant_block("odr"), "occ": quant_block("occ")}

    # ---- 行业 / 省份均值（n>=10） ----
    def group_by(field: str, label: str, top: int) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in joined:
            groups[r.get(field) or "未标注"].append(r)
        out = []
        for name, grp in groups.items():
            if len(grp) < 10:
                continue
            oeis = sorted(x["oei"] for x in grp if x.get("oei") is not None)
            high = sum(1 for x in grp if x.get("odr_level") == "高")
            item = {
                label: name, "n": len(grp),
                "oei_mean": _mean([x["oei"] for x in grp if x.get("oei") is not None]),
            }
            if label == "industry":
                item["oei_p90"] = _quantile(oeis, 0.90)
                item["high_share"] = round(high / len(grp), 4)
            out.append(item)
        out.sort(key=lambda x: -(x["oei_mean"] or 0))
        return out[:top]

    industry = group_by("industry_l1", "industry", 15)
    province = group_by("province", "province", 12)

    # ---- 口径计数（从 CSV 现算；JSON 校验结果作为旁证） ----
    counts = {
        "with_overseas_revenue": sum(1 for r in joined if (r.get("overseas_ratio") or 0) > 0),
        "with_inv_docs": sum(1 for r in joined if (r.get("inv_docs") or 0) > 0),
        "companies_with_legal": sum(1 for r in joined if (r.get("legal_events") or 0) > 0),
        "companies_with_severe": sum(1 for r in joined if (r.get("severe_events") or 0) > 0),
    }

    validation_src = validation.get("validation") or validation
    validation_block = {
        "auc_norev_vs_overseas_ratio10pct": validation_src.get("auc_norev_vs_overseas_ratio10pct"),
        "auc_nobeh_vs_has_overseas_signal": validation_src.get("auc_nobeh_vs_has_overseas_signal"),
        "auc_nodeal_vs_has_inv_doc": validation_src.get("auc_nodeal_vs_has_inv_doc"),
        "positives_ratio10": validation_src.get("positives_ratio10"),
        "positives_signal": validation_src.get("positives_signal"),
        "positives_inv_doc": validation_src.get("positives_inv_doc"),
    }

    # ---- Top 50 三榜 ----
    def top_list(field: str) -> list[str]:
        ordered = sorted(joined, key=lambda r: -(r.get(field) or -1))
        return [r["company_id"] for r in ordered[:50]]

    payload = {
        "schema": "compass.v4.enterprise/1",
        "generated_at": _now_iso(),
        "source": {
            "csv": str(CSV_PATH.relative_to(ROOT)),
            "csv_rows": len(rows_raw),
            "csv_columns": n_cols,
            "csv_mtime": datetime.fromtimestamp(CSV_PATH.stat().st_mtime, CST).isoformat(timespec="seconds")
            if CSV_PATH.exists() else None,
            "method_doc": str(METHOD_DOC.relative_to(ROOT)) if METHOD_DOC.exists() else None,
        },
        "method": {
            "name": "OEI / ODR / OCC",
            "oei_parts": OEIParts,
            "strategy_rule": "资本出海型 > 产能出海型 > 市场开拓型 > 贸易/渠道型 > 弱信号/待验证 > 未出海/无证据（规则可解释）",
            "odr_levels": {"低": "<10", "关注": "10–25", "中": "25–45", "高": "≥45"},
            "occ_tiers": {"A": "≥70", "B": "55–70", "C": "40–55", "D": "<40"},
        },
        "summary": {
            "n": n,
            "strategy": strategy,
            "odr_levels": odr_levels,
            "occ_tiers": occ_tiers,
            "confidence": confidence,
            "quantiles": quantiles,
            "validation": validation_block,
            "industry": industry,
            "province": province,
            "counts": counts,
        },
        "rows": rows,
        "top": {"oei": top_list("oei"), "odr": top_list("odr"), "occ": top_list("occ")},
    }
    return payload


def _percentile_rank(values: list[float], target: float) -> float | None:
    if not values or target is None:
        return None
    below = sum(1 for v in values if v <= target)
    return round(below / len(values) * 100, 1)


def company_score(con, company_id: str) -> dict[str, Any] | None:
    """单公司出海意愿评分；找不到返回 None。"""
    payload = build_enterprise_payload(con)
    rows = payload["rows"]
    if company_id not in rows:
        return None
    score = rows[company_id]

    oei_vals = [r["oei"] for r in rows.values() if r.get("oei") is not None]
    odr_vals = [r["odr"] for r in rows.values() if r.get("odr") is not None]
    occ_vals = [r["occ"] for r in rows.values() if r.get("occ") is not None]

    oei_parts = [
        {"key": p["key"], "label": p["label"], "value": score.get(p["key"]), "max": p["max"]}
        for p in OEIParts
    ]

    return {
        "company_id": company_id,
        "name": score.get("name"),
        "score": score,
        "percentile": {
            "oei": _percentile_rank(oei_vals, score.get("oei")),
            "odr": _percentile_rank(odr_vals, score.get("odr")),
            "occ": _percentile_rank(occ_vals, score.get("occ")),
        },
        "oei_parts": oei_parts,
    }


if __name__ == "__main__":
    import json
    import sys

    sys.path.insert(0, str(ROOT))
    from 数据分析模块.app.db import open_v4

    with open_v4() as con:
        p = build_enterprise_payload(con)
        print(json.dumps({
            "schema": p["schema"],
            "rows": len(p["rows"]),
            "top_oei": p["top"]["oei"][:5],
            "summary_n": p["summary"]["n"],
            "strategy": p["summary"]["strategy"],
        }, ensure_ascii=False, indent=2))
        sample = company_score(con, "CN:300308.SZ")
        print(json.dumps(sample, ensure_ascii=False, indent=2))
