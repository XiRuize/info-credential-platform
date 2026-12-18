# -*- coding: utf-8 -*-
"""
出海罗盘 · 企业实体层 v0 构建器
=================================
输入（只读，不改动原始台账）：
  1. 03_交付物/央企海外中标尽调_台账.xlsx
       - 01_项目明细台账   → 项目真值（44 项）
       - 02_毛利率基准     → 境外毛利率锚点（9 家）
       - 04_风险清单       → 风险标签
       - 07_阿曼中资落点   → 非总包类落点（8 项）
  2. 03_交付物/中东主权国家与主权基金在招标的扫描台账_*.xlsx
       - 各国 sheet        → 市场信号（在招 / 已截标 / 预告）

输出（只写 数据分析模块/data/ 与 前端模块/v0_demo/）：
  数据分析模块/data/entities.json   企业画像 + 需求清单
  数据分析模块/data/market.json     国别/类别信号汇总
  数据分析模块/data/meta.json       口径、置信度、缺口、生成时间
  前端模块/v0_demo/index.html       可离线打开的单文件 demo（数据内联）

设计约束（写进代码，答辩要能讲）：
  - 事实与估算严格分离：project 里只放台账原值；needs 里的敞口是估算，带 range 与依据。
  - 每条项目必须带 信源 + 置信度；缺失不许补零。
  - 金额缺失记为 None，汇总时单列"未披露计数"，不参与求和。
"""
import io, json, re, glob, os, datetime
import openpyxl

BASE = r"C:/Users/生升/Desktop/dataroom/央企海外中标尽调"
OUT = r"C:/Users/生升/Desktop/花旗杯/数据分析模块"
DATA = OUT + "/data"
WEB = r"C:/Users/生升/Desktop/花旗杯/前端模块/v0_demo"

BID_LEDGER = BASE + "/03_交付物/央企海外中标尽调_台账.xlsx"


def latest(pattern):
    cands = sorted(glob.glob(pattern))
    if not cands:
        raise FileNotFoundError(pattern)
    return cands[-1]


def num(v):
    """台账里的金额列可能是 float / '16.87' / '—' / '' """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    m = re.match(r"^-?\d+(\.\d+)?$", s)
    return float(s) if m else None


def txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def rows_of(ws, header_row):
    """返回 list[dict]，按表头名取值；跳过全空行与合计行。"""
    hdr = [txt(c.value) for c in ws[header_row]]
    out = []
    for r in ws.iter_rows(min_row=header_row + 1, values_only=True):
        rec = {}
        empty = True
        for i, h in enumerate(hdr):
            if not h:
                continue
            v = r[i] if i < len(r) else None
            rec[h] = v
            if v not in (None, ""):
                empty = False
        if empty:
            continue
        if txt(rec.get(hdr[0])) == "合计":
            continue
        out.append(rec)
    return out


# ---------------------------------------------------------------- 需求映射规则
# 口径：产品线名沿用花旗挑战题面「银行产品线」原文，一字不改，便于对照评分。
PRODUCT_LINES = {
    "settlement": "跨境结算与账户",
    "fx": "外汇避险",
    "trade_finance": "贸易融资",
    "cash_mgmt": "现金管理",
    "ma_project": "并购和项目融资",
}

# 每个板块 → 需求强度（0-3）。3 = 结构性刚需，1 = 弱相关。
# 依据：EPC 与装备出口的银行产品结构（保函/信用证/项目贷），运维类以结算与现金管理为主。
SECTOR_RULES = {
    "电力EPC":     {"ma_project": 3, "trade_finance": 3, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "新能源EPC":   {"ma_project": 3, "trade_finance": 3, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "水务EPC":     {"ma_project": 3, "trade_finance": 2, "fx": 2, "settlement": 3, "cash_mgmt": 2},
    "房建":        {"ma_project": 2, "trade_finance": 2, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "交通基建":    {"ma_project": 3, "trade_finance": 2, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "油气化工EPC": {"ma_project": 3, "trade_finance": 3, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "海洋油气EPC": {"ma_project": 3, "trade_finance": 3, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "轨交装备":    {"trade_finance": 3, "ma_project": 2, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "油服钻井":    {"ma_project": 2, "trade_finance": 2, "fx": 3, "settlement": 3, "cash_mgmt": 2},
    "安装施工":    {"ma_project": 1, "trade_finance": 1, "fx": 2, "settlement": 3, "cash_mgmt": 2},
    "运维服务":    {"cash_mgmt": 3, "settlement": 3, "fx": 2, "ma_project": 1, "trade_finance": 1},
}

# 敞口估算系数（占归属合同额的区间）。全部标注为「估算」，文档里必须写清是行业经验值。
EXPOSURE = {
    # 保函不属于题面六条，但它是 EPC 的第一道金融需求，单列为「前置需求」
    "guarantee":  (0.08, 0.15, "投标/履约/预付款保函，EPC 前置条件；按合同额 8–15% 估"),
    "ma_project": (0.30, 0.55, "项目贷/银团/出口信贷，长周期 EPC 的主要资金缺口"),
    "trade_finance": (0.15, 0.30, "设备与材料采购的信用证/福费廷/买方信贷"),
    "settlement": (1.00, 1.00, "全周期结算流量，按合同额 100% 计（流量口径，非余额）"),
    "fx":         (0.50, 0.80, "美元计价、人民币/第三国货币成本 → 远期结售汇覆盖比例"),
    "cash_mgmt":  (0.00, 0.00, "多国账户与资金归集，按项目数定性，不折金额"),
}

STATUS_ORDER = ["已签约", "已中标", "已授标", "已获授标", "框架协议", "执行中", "已完工", "已移交"]


def norm_status(s):
    s = txt(s)
    for k in ["已完工", "已移交", "执行中", "已签约", "已中标", "已授标", "已获授标", "框架协议", "全面施工"]:
        if k in s:
            return k
    return s or "未知"


def sector_rule(sector):
    for k, v in SECTOR_RULES.items():
        if k in sector:
            return v
    return {"settlement": 2, "fx": 1, "cash_mgmt": 1}


def main():
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(WEB, exist_ok=True)

    wb = openpyxl.load_workbook(BID_LEDGER, data_only=True)

    # ---------- 1) 项目真值 ----------
    projects = []
    for rec in rows_of(wb["01_项目明细台账"], header_row=4):
        pid = txt(rec.get("项目编号"))
        if not pid:
            continue
        val = num(rec.get("归属金额(亿美元)"))
        projects.append({
            "id": pid,
            "country": txt(rec.get("国别")),
            "owner": txt(rec.get("业主 / 招标方")),
            "name": txt(rec.get("项目名称")),
            "scope": txt(rec.get("标的与工程内容"))[:160],
            "contractor": txt(rec.get("合约方（签约主体）")),
            "executor": txt(rec.get("执行主体")),
            "group": txt(rec.get("集团归属")),
            "ownership": txt(rec.get("央企/国企")),
            "sector": txt(rec.get("业务板块")),
            "amount_usd": num(rec.get("合同额(亿美元)")),
            "share": txt(rec.get("归属份额")),
            "attrib_usd": val,
            "signed": txt(rec.get("签约/中标")),
            "status": norm_status(rec.get("执行状态")),
            "gm": num(rec.get("毛利率(%)")),
            "confidence": txt(rec.get("置信度")),
            "source": txt(rec.get("信息来源")),
            "note": txt(rec.get("备注"))[:120],
            "in_scope": txt(rec.get("主口径")) == "是",
        })

    # ---------- 2) 毛利率锚点 ----------
    gm_bench = {}
    for rec in rows_of(wb["02_毛利率基准"], header_row=4):
        name = txt(rec.get("集团 / 主体"))
        if name:
            gm_bench[name] = {
                "revenue": num(rec.get("2025营收(亿元)")),
                "overseas_gm": num(rec.get("境外毛利率(%)")),
                "domestic_gm": num(rec.get("境内毛利率(%)")),
                "overseas_rev": num(rec.get("境外营收(亿元)")),
                "overseas_share": num(rec.get("境外营收占比(%)")),
            }

    # ---------- 3) 风险标签 ----------
    risks = []
    for rec in rows_of(wb["04_风险清单"], header_row=4):
        rid = txt(rec.get("编号"))
        if not rid:
            continue
        risks.append({
            "id": rid,
            "category": txt(rec.get("风险类别")),
            "fact": txt(rec.get("风险事件 / 事实"))[:180],
            "impact": txt(rec.get("已量化影响"))[:120],
            "parties": txt(rec.get("涉及主体")),
            "level": txt(rec.get("等级")),
            "source": txt(rec.get("来源")),
        })

    # ---------- 4) 阿曼非总包类落点 ----------
    oman = []
    for rec in rows_of(wb["07_阿曼中资落点"], header_row=2):
        oid = txt(rec.get("编号"))
        if not oid:
            continue
        oman.append({
            "id": oid,
            "entity": txt(rec.get("主体")),
            "scope": txt(rec.get("标的")),
            "amount": txt(rec.get("金额")),
            "status": txt(rec.get("状态")),
            "significance": txt(rec.get("意义")),
            "source": txt(rec.get("信源")),
        })
    wb.close()

    # ---------- 5) 聚合到企业 ----------
    groups = {}
    for p in projects:
        g = p["group"] or "未归属"
        e = groups.setdefault(g, {
            "name": g, "ownership": p["ownership"], "projects": [],
            "amounts": [], "countries": {}, "sectors": {}, "status": {},
        })
        e["projects"].append(p)
        if p["attrib_usd"] is not None:
            e["amounts"].append(p["attrib_usd"])
        if p["country"]:
            e["countries"][p["country"]] = e["countries"].get(p["country"], 0) + 1
        if p["sector"]:
            e["sectors"][p["sector"]] = e["sectors"].get(p["sector"], 0) + 1
        e["status"][p["status"]] = e["status"].get(p["status"], 0) + 1

    entities = []
    for g, e in groups.items():
        # 主口径优先：与尽调报告「385.25 亿美元」对得上，避免答辩时两个数打架
        main_amounts = [p["attrib_usd"] for p in e["projects"] if p["in_scope"] and p["attrib_usd"] is not None]
        total = round(sum(main_amounts), 3) if main_amounts else None
        total_all = round(sum(e["amounts"]), 3) if e["amounts"] else None
        undisclosed = sum(1 for p in e["projects"] if p["attrib_usd"] is None)
        # 需求强度：按板块项目数与强度加权
        weight = {}
        for p in e["projects"]:
            for line, lv in sector_rule(p["sector"]).items():
                weight[line] = weight.get(line, 0) + lv
        # 敞口估算：只在有金额的项目上算
        needs = []
        for line, w in sorted(weight.items(), key=lambda kv: -kv[1]):
            lo, hi, basis = EXPOSURE[line]
            est_lo = round(total * lo, 2) if total else None
            est_hi = round(total * hi, 2) if total else None
            needs.append({
                "line": line,
                "label": PRODUCT_LINES.get(line, "保函（前置需求）" if line == "guarantee" else line),
                "strength": w,
                "est_low_usd": est_lo,
                "est_high_usd": est_hi,
                "basis": basis,
                "is_estimate": True,
            })
        # 保函只在存在 EPC/施工/装备类板块时置顶（运维类企业不硬塞）
        epc_like = any(k in p["sector"] for p in e["projects"]
                       for k in ("EPC", "房建", "交通基建", "轨交装备", "油服钻井", "安装施工"))
        if epc_like:
            lo, hi, basis = EXPOSURE["guarantee"]
            needs.insert(0, {
                "line": "guarantee", "label": "保函（投标/履约/预付款）",
                "strength": max(weight.values()) if weight else 1,
                "est_low_usd": round(total * lo, 2) if total else None,
                "est_high_usd": round(total * hi, 2) if total else None,
                "basis": basis, "is_estimate": True,
            })
        bench = gm_bench.get(g, {})
        entities.append({
            "name": g,
            "ownership": e["ownership"],
            "project_count": len(e["projects"]),
            "attrib_total_usd": total,
            "attrib_total_all_usd": total_all,
            "undisclosed_count": undisclosed,
            "countries": e["countries"],
            "sectors": e["sectors"],
            "status": e["status"],
            "benchmark": bench,
            "needs": needs,
            "projects": sorted(e["projects"], key=lambda p: p["signed"], reverse=True),
        })
    entities.sort(key=lambda x: -(x["attrib_total_usd"] or 0))

    # ---------- 6) 市场信号 ----------
    mkt_book = openpyxl.load_workbook(latest(BASE + "/03_交付物/中东主权国家与主权基金在招标的扫描台账_*.xlsx"), data_only=True)
    market = []
    for ws in mkt_book.worksheets:
        hdr = [txt(c.value) for c in ws[1]]
        if "标的编号" not in hdr or "口径" not in hdr:
            continue
        h = {n: i for i, n in enumerate(hdr)}
        active = closed = other = 0
        cats, owners = {}, {}
        soon = []
        today = datetime.date(2026, 11, 29)
        for r in ws.iter_rows(min_row=2, values_only=True):
            kj = txt(r[h["口径"]])
            if not kj:
                continue
            if "在招" in kj:
                active += 1
            elif "已截标" in kj:
                closed += 1
            else:
                other += 1
                continue
            cat = txt(r[h["类别"]]) if "类别" in h else ""
            if cat:
                cats[cat] = cats.get(cat, 0) + 1
            own = txt(r[h["业主"]]) if "业主" in h else ""
            if own:
                owners[own] = owners.get(own, 0) + 1
            if "在招" in kj and "截标日" in h:
                cd = txt(r[h["截标日"]])[:10]
                m = re.match(r"(\d{4})-(\d{2})-(\d{2})", cd)
                if m:
                    try:
                        d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                        if 0 <= (d - today).days <= 45:
                            soon.append({"title": txt(r[h["标题"]])[:70], "due": cd})
                    except ValueError:
                        pass
        market.append({
            "country": ws.title,
            "total": active + closed,
            "active": active,
            "closed": closed,
            "other": other,
            "top_categories": sorted(cats.items(), key=lambda kv: -kv[1])[:6],
            "top_owners": sorted(owners.items(), key=lambda kv: -kv[1])[:5],
            "due_within_45d": sorted(soon, key=lambda x: x["due"])[:8],
        })
    mkt_book.close()
    market = [m for m in market if m["total"] > 0]
    market.sort(key=lambda m: -m["active"])

    # ---------- 7) 在招标的明细（企业层 × 市场层的连接，只保留在招） ----------
    tenders = []
    mkt_book = openpyxl.load_workbook(latest(BASE + "/03_交付物/中东主权国家与主权基金在招标的扫描台账_*.xlsx"), data_only=True)
    for ws in mkt_book.worksheets:
        hdr = [txt(c.value) for c in ws[1]]
        if "标的编号" not in hdr or "口径" not in hdr:
            continue
        h = {n: i for i, n in enumerate(hdr)}
        keep = 0
        for r in ws.iter_rows(min_row=2, values_only=True):
            kj = txt(r[h["口径"]])
            if "在招" not in kj:
                continue
            title = txt(r[h["标题"]])
            if not title:
                continue
            tenders.append({
                "country": ws.title,
                "no": txt(r[h["标的编号"]])[:40],
                "title": title[:120],
                "cat": (txt(r[h["类别"]]) if "类别" in h else "")[:30],
                "due": txt(r[h["截标日"]])[:10] if "截标日" in h else "",
                "owner": (txt(r[h["业主"]]) if "业主" in h else "")[:50],
                "koujing": kj,
            })
            keep += 1
            if keep >= 400:
                break
    mkt_book.close()

    total_rows = sum(m["total"] + m["other"] for m in market)
    n_private = sum(1 for e in entities if "民营" in (e["ownership"] or ""))
    meta = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "entity_count": len(entities),
        "project_count": len(projects),
        "market_country_count": len(market),
        "market_rows": total_rows,
        "market_judged_rows": sum(m["total"] for m in market),
        "market_other_rows": sum(m["other"] for m in market),
        "active_rows": sum(m["active"] for m in market),
        "closed_rows": sum(m["closed"] for m in market),
        "disclosed_amount_usd": round(sum(e["attrib_total_usd"] or 0 for e in entities), 2),
        "disclosed_amount_all_usd": round(sum(e["attrib_total_all_usd"] or 0 for e in entities), 2),
        "undisclosed_projects": sum(e["undisclosed_count"] for e in entities),
        "boundaries": [
            "企业实体层当前覆盖 %d 个集团/主体（其中 %d 家民营作对照），不是全量中资出海企业名录。"
            % (len(entities), n_private),
            "敞口估算为行业经验系数，非银行授信口径；答辩须标注『估算，待与银行校准』。",
            "「在招」是市场侧信号，不等于某企业有出海计划；企业侧早期信号（公告/ODI/招聘/专利）尚未接入。",
            "台账共 %d 行，其中 %d 行已判定在招/已截标，其余 %d 行为阿曼全量历史、通道核验与人工研判，不计入信号统计。"
            % (total_rows, sum(m["total"] for m in market), sum(m["other"] for m in market)),
            "中资落点金额有 %d 项未披露，属结构性缺口，汇总时单列、不计入求和。" % sum(e["undisclosed_count"] for e in entities),
        ],
        "confidence_legend": {
            "高": "官方门户/官方公告直读，原文可复核",
            "中": "官方公告文本经第三方镜像转载，或业主侧单方披露，待核原件",
            "低": "行业自媒体汇编，仅作待核项，不进入主口径",
        },
    }

    payload = {"meta": meta, "entities": entities, "market": market,
               "risks": risks, "oman": oman, "benchmark": gm_bench, "product_lines": PRODUCT_LINES,
               "tenders": tenders}
    with io.open(DATA + "/entities.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    with io.open(DATA + "/market.json", "w", encoding="utf-8") as f:
        json.dump({"market": market, "meta": meta}, f, ensure_ascii=False, indent=1)

    html = render(payload)
    with io.open(WEB + "/index.html", "w", encoding="utf-8") as f:
        f.write(html)

    print(json.dumps({k: v for k, v in meta.items() if k not in ("boundaries",)}, ensure_ascii=False))
    return payload


# ---------------------------------------------------------------- 前端
def render(payload):
    data = json.dumps(payload, ensure_ascii=False)
    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>出海罗盘 · 中资出海信息平台（原型 v0）</title>
<style>
:root{--bg:#0f1319;--panel:#161c24;--line:#243040;--fg:#e6edf6;--mut:#8b9bb0;--acc:#4ea1ff;--warn:#e0a33a;--bad:#e06b5a;--ok:#3fb98a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 "Segoe UI","Microsoft YaHei",system-ui,sans-serif;overflow-x:hidden}
header{padding:14px 20px;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:10px;flex-wrap:wrap;position:sticky;top:0;background:rgba(15,19,25,.94);backdrop-filter:blur(6px);z-index:9}
h1{font-size:16px;margin:0;letter-spacing:.5px;white-space:nowrap}
.tag{font-size:11px;color:var(--mut);border:1px solid var(--line);border-radius:999px;padding:1px 8px;white-space:nowrap}
.tabs{display:flex;gap:4px;margin-left:auto}
.tabs button{background:transparent;border:1px solid transparent;color:var(--mut);padding:5px 12px;border-radius:6px;cursor:pointer;font-size:13px;white-space:nowrap}
.tabs button.on{background:#1d2734;border-color:var(--line);color:var(--fg)}
main{display:grid;grid-template-columns:250px minmax(0,1fr);min-height:calc(100vh - 58px)}
aside{border-right:1px solid var(--line);padding:14px 10px;overflow:auto;max-height:calc(100vh - 58px);min-width:0}
aside input{width:100%;padding:7px 9px;background:#111823;border:1px solid var(--line);color:var(--fg);border-radius:6px;margin-bottom:10px;font-size:13px}
.ent{padding:7px 9px;border-radius:6px;cursor:pointer;display:flex;justify-content:space-between;gap:6px;align-items:baseline}
.ent.on{background:#1d2a3b;outline:1px solid #2c4a6b}
.ent:hover{background:#1a222d}
.ent b{font-weight:500;font-size:13px}.ent span{color:var(--mut);font-size:11px;white-space:nowrap}
section{padding:20px 26px;overflow:auto;max-height:calc(100vh - 58px);min-width:0}
h2{font-size:15px;margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line);font-weight:500}
h2:first-child{margin-top:0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:11px 13px}
.card .k{font-size:11px;color:var(--mut)}.card .v{font-size:19px;font-weight:600;margin-top:2px}
.card .s{font-size:11px;color:var(--mut)}
.verdict{background:linear-gradient(90deg,#16283c,#161c24);border:1px solid #22405f;border-left:3px solid var(--acc);border-radius:8px;padding:12px 16px;margin-bottom:16px;font-size:14px}
table{width:100%;border-collapse:collapse;font-size:12.5px;table-layout:fixed}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
th{color:var(--mut);font-weight:500;font-size:11.5px;background:#141a22}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.badge{font-size:10.5px;padding:1px 6px;border-radius:4px;border:1px solid;white-space:nowrap}
.high{color:var(--ok);border-color:#2c6e56}.mid{color:var(--warn);border-color:#6e5a2c}.low{color:var(--bad);border-color:#6e3a33}
.est{color:var(--warn)}
.bar{height:4px;background:#22303f;border-radius:2px;overflow:hidden;margin-top:4px;width:90px}
.bar i{display:block;height:100%;background:var(--acc)}
.note{color:var(--mut);font-size:12px;margin:6px 0 0}
.hide{display:none}
ul.dense{margin:6px 0;padding-left:18px;font-size:12.5px;color:#c3cfdd}
ul.dense li{margin:3px 0}
.mono{font-family:Consolas,monospace;font-size:11.5px;color:var(--mut)}
.sub{color:var(--mut);font-weight:400}
@media(max-width:1180px){.sub{display:none}}
</style></head>
<body>
<header>
  <h1>出海罗盘 <span class="sub">· 公开信号驱动的中资出海信息平台</span></h1>
  <span class="tag">原型 v0</span><span class="tag" id="gen"></span>
  <span class="tag" style="color:var(--warn);border-color:#6e5a2c">所有敞口为估算，非授信口径</span>
  <div class="tabs">
    <button class="on" data-t="profile">企业画像</button>
    <button data-t="market">市场信号</button>
    <button data-t="method">口径与边界</button>
  </div>
</header>
<main>
  <aside id="side">
    <input id="q" placeholder="搜索企业 / 集团">
    <div id="list"></div>
  </aside>
  <section id="view"></section>
</main>
<script>
const D = __DATA__;
const fmt = n => n==null ? '—' : n.toFixed(2);
const esc = s => (s==null?'':String(s)).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
document.getElementById('gen').textContent = '数据生成 ' + D.meta.generated_at;
let cur = 0, tab = 'profile';

function sideList(){
  const q = document.getElementById('q').value.trim();
  document.getElementById('list').innerHTML = D.entities.map((e,i)=>{
    if(q && !(e.name+JSON.stringify(e.sectors)).includes(q)) return '';
    return `<div class="ent ${i===cur?'on':''}" data-i="${i}">
      <b>${esc(e.name)}</b><span>${e.project_count}项 ${e.attrib_total_usd?fmt(e.attrib_total_usd)+'亿$':''}</span></div>`;
  }).join('');
  document.querySelectorAll('.ent').forEach(el=>el.onclick=()=>{cur=+el.dataset.i;render();});
}
document.getElementById('q').oninput = sideList;

function pct(x){return x==null?'—':x.toFixed(1)+'%'}

// 板块 → 标的标题关键词（中/英），用于把「企业已落点国家」与「在招标的」对齐
const KW = {
 '新能源EPC':['光伏','太阳能','solar','光伏电站','风电','wind','可再生','renewable','储能','storage'],
 '电力EPC':['变电','输电','substation','发电厂','power plant','transmission','电力','electric'],
 '水务EPC':['水务','污水','排水','供水','管网','water','desal','海水淡化','irrigation','灌溉'],
 '房建':['房建','建筑','building','housing','住宅','school','学校','hospital','医院','施工'],
 '交通基建':['道路','road','桥','bridge','公路','highway','港','port','机场','airport','隧道','tunnel','铁路','rail'],
 '油气化工EPC':['油气','石油','oil','gas','管道','pipeline','炼','refin','石化','petro','lng'],
 '海洋油气EPC':['offshore','海洋','subsea','platform','平台','epic'],
 '轨交装备':['轨交','metro','地铁','铁路','rail','车辆','rolling','tram'],
 '油服钻井':['钻井','drill','修井','workover','rig','油服'],
 '运维服务':['运维','维护','maintenance','operation','o&m'],
 '安装施工':['安装','install','吊装','erection'],
};

function matchTenders(e){
  const kws = new Set();
  Object.keys(e.sectors).forEach(s=>{
    Object.keys(KW).forEach(k=>{ if(s.includes(k)) KW[k].forEach(w=>kws.add(w)); });
  });
  if(!kws.size) return [];
  const cs = Object.keys(e.countries);
  return D.tenders.filter(t=>cs.includes(t.country) && (function(){
      const s=(t.title+' '+t.cat).toLowerCase();
      for(const w of kws){ if(s.includes(w.toLowerCase())) return true; }
      return false; })())
    .sort((a,b)=>(a.due||'9999').localeCompare(b.due||'9999'))
    .slice(0,8);
}


function profile(){
  const e = D.entities[cur] || D.entities[0];
  if(!e) return '<p>无数据</p>';
  const cs = Object.entries(e.countries).sort((a,b)=>b[1]-a[1]).map(([k,v])=>k+'×'+v).join(' · ') || '—';
  const sc = Object.entries(e.sectors).sort((a,b)=>b[1]-a[1]).map(([k,v])=>k).join(' / ') || '—';
  const st = Object.entries(e.status).sort((a,b)=>b[1]-a[1]).map(([k,v])=>k+' '+v).join(' · ');
  const top = e.needs.filter(n=>n.line!=='guarantee').slice(0,2).map(n=>n.label).join(' + ');
  const needRows = e.needs.map(n=>`<tr>
      <td>${esc(n.label)}${n.line==='guarantee'?' <span class="badge mid">前置</span>':''}</td>
      <td><div class="bar"><i style="width:${Math.min(100,n.strength*8)}%"></i></div></td>
      <td class="num ${n.est_low_usd?'est':''}">${n.est_low_usd==null?'—':fmt(n.est_low_usd)+'–'+fmt(n.est_high_usd)}</td>
      <td class="note">${esc(n.basis)}</td></tr>`).join('');
  const projRows = e.projects.map(p=>`<tr>
      <td class="mono">${p.id}</td><td>${esc(p.name)}<div class="note">${esc(p.owner)}｜${esc(p.executor||p.contractor)}</div></td>
      <td>${esc(p.country)}</td><td>${esc(p.sector)}</td>
      <td class="num">${p.attrib_usd==null?'<span class="note">未披露</span>':fmt(p.attrib_usd)}</td>
      <td>${esc(p.signed)}<div class="note">${esc(p.status)}</div></td>
      <td><span class="badge ${p.confidence==='高'?'high':p.confidence==='低'?'low':'mid'}">${esc(p.confidence||'—')}</span></td>
      <td class="note">${esc(p.source)}</td></tr>`).join('');
  const b = e.benchmark || {};
  const mt = matchTenders(e);
  return `
  <div class="verdict">${esc(e.name)}（${esc(e.ownership)}）在台账窗口内已落点 <b>${e.project_count}</b> 个项目，
   可核归属合同额 <b>${fmt(e.attrib_total_usd)} 亿美元</b>${e.undisclosed_count?`，另有 <b>${e.undisclosed_count}</b> 项金额未披露`:' '}；
   集中在 <b>${esc(cs)}</b>。按板块结构，最先需要的是 <b>${esc(top)}</b>。</div>

  <div class="cards">
    <div class="card"><div class="k">落点项目</div><div class="v">${e.project_count}</div><div class="s">${esc(st)}</div></div>
    <div class="card"><div class="k">归属合同额（主口径）</div><div class="v">${fmt(e.attrib_total_usd)}<span style="font-size:12px"> 亿$</span></div><div class="s">全部口径 ${fmt(e.attrib_total_all_usd)}｜未披露 ${e.undisclosed_count} 项</div></div>
    <div class="card"><div class="k">覆盖国别</div><div class="v">${Object.keys(e.countries).length}</div><div class="s">${esc(cs)}</div></div>
    <div class="card"><div class="k">境外毛利率</div><div class="v">${pct(b.overseas_gm)}</div><div class="s">境内 ${pct(b.domestic_gm)}｜2025 年报</div></div>
    <div class="card"><div class="k">海外营收占比</div><div class="v">${pct(b.overseas_share)}</div><div class="s">${b.overseas_rev?b.overseas_rev+' 亿元':'—'}</div></div>
  </div>

  <h2>跨境金融需求（按板块结构推导，敞口为估算）</h2>
  <table><tr><th style="width:30%">产品线</th><th style="width:12%">需求强度</th><th class="num" style="width:16%">估算敞口（亿美元）</th><th>估算依据</th></tr>${needRows}</table>
  <p class="note">口径说明：强度＝该企业各板块的项目加权系数；敞口＝可核归属合同额 × 行业系数区间。系数为经验值，须与银行校准后方可用于授信。</p>

  <h2>下一步可投标的（已落点国家 × 板块关键词匹配，自动）</h2>
  ${mt.length? `<table><tr><th style="width:11%">截标日</th><th style="width:9%">国别</th><th>标的</th><th style="width:13%">类别</th><th style="width:12%">业主</th></tr>
    ${mt.map(t=>`<tr><td class="mono">${esc(t.due||'未注明')}</td><td>${esc(t.country)}</td>
      <td>${esc(t.title)}</td><td class="note">${esc(t.cat||'—')}</td><td class="note">${esc(t.owner||'—')}</td></tr>`).join('')}
    </table>` : '<p class="note">该企业所在国暂无与板块匹配的在招标的（或关键词未命中）。</p>'}
  <p class="note">这是「企业层 × 市场层」的连接：不是猜需求，而是先找出<strong>它已经在那里、且正在招标的同类工程</strong>，再据此推金融需求。</p>

  <h2>已落点项目与证据</h2>
  <table><tr><th>编号</th><th>项目</th><th>国别</th><th>板块</th><th class="num">归属额</th><th>签约 / 状态</th><th>置信</th><th>信源</th></tr>${projRows}</table>
  <p class="note">板块：${esc(sc)}</p>`;
}

function market(){
  const rows = D.market.map(m=>`<tr>
    <td><b>${esc(m.country)}</b></td>
    <td class="num">${m.active}</td><td class="num">${m.closed}</td><td class="num">${m.total}</td>
    <td class="note">${m.top_categories.map(([k,v])=>esc(k)+'×'+v).join(' · ')||'—'}</td>
    <td class="note">${m.top_owners.map(([k,v])=>esc(k)).slice(0,3).join(' · ')||'—'}</td></tr>`).join('');
  const active = D.market.filter(m=>m.due_within_45d.length).slice(0,6).map(m=>`
    <div style="margin:10px 0"><b>${esc(m.country)}</b> — 45 天内截标 ${m.due_within_45d.length} 条
      <ul class="dense">${m.due_within_45d.map(x=>`<li><span class="mono">${x.due}</span> ${esc(x.title)}</li>`).join('')}</ul></div>`).join('');
  return `<div class="cards">
      <div class="card"><div class="k">覆盖国家/地区</div><div class="v">${D.meta.market_country_count}</div><div class="s">有在招或已截标记录</div></div>
      <div class="card"><div class="k">台账总行</div><div class="v">${D.meta.market_rows}</div><div class="s">含全量历史与通道核验</div></div>
      <div class="card"><div class="k">已判定在招/已截标</div><div class="v">${D.meta.market_judged_rows}</div><div class="s">其余 ${D.meta.market_other_rows} 行不计入</div></div>
      <div class="card"><div class="k">在招标的</div><div class="v" style="color:var(--ok)">${D.meta.active_rows}</div><div class="s">已截标 ${D.meta.closed_rows}</div></div>
      <div class="card"><div class="k">企业实体</div><div class="v">${D.meta.entity_count}</div><div class="s">主口径 ${D.meta.disclosed_amount_usd} 亿$</div></div>
    </div>
    <h2>国别信号</h2>
    <table><tr><th>国家</th><th class="num">在招</th><th class="num">已截标</th><th class="num">合计</th><th>主要类别</th><th>主要业主</th></tr>${rows}</table>
    <h2>近 45 天截标（部分）</h2>${active||'<p class="note">无</p>'}`;
}

function method(){
  const b = D.meta.boundaries.map(x=>`<li>${esc(x)}</li>`).join('');
  const c = Object.entries(D.meta.confidence_legend).map(([k,v])=>`<li><b>${esc(k)}</b> — ${esc(v)}</li>`).join('');
  const risk = D.risks.map(r=>`<tr><td class="mono">${esc(r.id)}</td><td>${esc(r.category)}</td><td>${esc(r.fact)}</td>
      <td><span class="badge ${r.level==='高'?'low':r.level==='中'?'mid':'high'}">${esc(r.level)}</span></td><td class="note">${esc(r.source)}</td></tr>`).join('');
  const om = D.oman.map(o=>`<tr><td class="mono">${esc(o.id)}</td><td>${esc(o.entity)}</td><td>${esc(o.scope)}</td>
      <td class="note">${esc(o.amount)}</td><td class="note">${esc(o.status)}</td><td class="note">${esc(o.source)}</td></tr>`).join('');
  const bm = Object.entries(D.benchmark).map(([k,v])=>`<tr><td>${esc(k)}</td><td class="num">${v.revenue??'—'}</td>
      <td class="num">${pct(v.overseas_gm)}</td><td class="num">${pct(v.domestic_gm)}</td><td class="num">${pct(v.overseas_share)}</td></tr>`).join('');
  return `<h2>数据边界（主动声明）</h2><ul class="dense">${b}</ul>
    <h2>置信度三级</h2><ul class="dense">${c}</ul>
    <h2>风险清单</h2>
    <table><tr><th>编号</th><th>类别</th><th>事实</th><th>等级</th><th>来源</th></tr>${risk}</table>
    <h2>非总包类落点（阿曼专题）</h2>
    <table><tr><th>编号</th><th>主体</th><th>标的</th><th>金额</th><th>状态</th><th>信源</th></tr>${om}</table>
    <h2>境外毛利率锚点（2025 年报）</h2>
    <table><tr><th>集团</th><th class="num">2025 营收(亿元)</th><th class="num">境外毛利率</th><th class="num">境内毛利率</th><th class="num">境外占比</th></tr>${bm}</table>
    <p class="note">本页所有数字均来自 ${esc(D.meta.generated_at)} 的台账快照；报告口径与主口径见源台账 sheet「06_口径与定义」。</p>`;
}

function render(){
  document.querySelector('.tabs').querySelectorAll('button').forEach(b=>b.classList.toggle('on', b.dataset.t===tab));
  document.getElementById('side').classList.toggle('hide', tab!=='profile');
  document.querySelector('main').style.gridTemplateColumns = tab==='profile' ? '260px 1fr' : '1fr';
  document.getElementById('view').innerHTML = tab==='profile'?profile():tab==='market'?market():method();
  sideList();
}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>{tab=b.dataset.t;render();});
render();
</script></body></html>""".replace("__DATA__", data)


if __name__ == "__main__":
    main()
