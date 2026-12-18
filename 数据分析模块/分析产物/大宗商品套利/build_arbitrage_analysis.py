# -*- coding: utf-8 -*-
"""
大宗商品套利与成本模型分析（读取 ds_wb_commodity_prices / ds_un_comtrade_commodity_flows / ds_sse_freight_index）

产出（写在同目录 out/）：
  01_品质价差.csv        同一商品不同等级的价差序列统计（最新值、2024 均值、5 年分位、z 值）
  02_成本曲线轮廓.csv     各商品基准价的 10 年分位阶梯（作为"供给成本曲线轮廓"的价格代理）
  03_到岸溢价.csv        中国 2024 单位价值 vs 基准价（换算到 $/t）→ 隐含到岸溢价
  04_成本模型基准.csv     成本模型在基准情形下逐项拆解（含参数来源与置信度）
  05_敏感性.csv          汇率/运费/关税/基准价 单因子敏感性
  06_压力测试.csv        4 个冲击情景下的到岸成本与盈亏
  07_套利方向.csv        按商品给出方向判断与依据
  99_summary.json        机读汇总（含数据截止日、参数版本）

原则：
  - 能用实测数据的（基准价、单位价值、等级价差）一律实测；
  - 拿不到的（运费单价、关税、保险费率、港杂）**不编造**，全部进 params.csv，标注 confidence 与来源要求；
  - 所有含假设的数字都带 `assumption=true`，报告里同样标注。
"""
from __future__ import annotations

import csv, json, os, statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW = os.path.join(ROOT, "数据存储模块", "raw")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
CST = timezone(timedelta(hours=8))

# ---------------------------------------------------------------- 口径换算（与 ds_commodity_param_map 一致）
# 系列 → (商品键, 单位到 $/t 的乘数, 乘数说明)
SERIES = {
    "Crude oil, average":       ("crude_oil", 7.33, "1 吨≈7.33 桶（近似）"),
    "Crude oil, Brent":         ("crude_oil", 7.33, "同"),
    "Crude oil, Dubai":         ("crude_oil", 7.33, "同"),
    "Crude oil, WTI":           ("crude_oil", 7.33, "同"),
    "Liquefied natural gas, Japan": ("lng", 50.0, "1 吨 LNG≈50 mmbtu（48–52 取中值）"),
    "Coal, Australian":         ("coal", 1.0, "$/mt"),
    "Coal, South African":      ("coal", 1.0, "$/mt"),
    "Iron ore, cfr spot":       ("iron_ore", 1.0, "实为 62% Fe 粉矿 美元/干吨；标签 $/dmtu 不可再乘 62"),
    "Copper":                   ("refined_copper", 1.0, "$/mt"),
    "Aluminum":                 ("aluminium", 1.0, "$/mt"),
    "Soybeans":                 ("soybeans", 1.0, "$/mt"),
    "Soybean meal":             ("soybeans", 1.0, "$/mt"),
    "Soybean oil":              ("soybeans", 1.0, "$/mt"),
    "Wheat, US HRW":            ("wheat", 1.0, "$/mt"),
    "Wheat, US SRW":            ("wheat", 1.0, "$/mt"),
    "Maize":                    ("maize", 1.0, "$/mt"),
    "Palm oil":                 ("palm_oil", 1.0, "$/mt"),
    "Urea":                     ("urea", 1.0, "$/mt"),
}
# 主基准系列（每个商品挑一个"最常用于合同定价"的）
PRIMARY = {"crude_oil": "Crude oil, Brent", "lng": "Liquefied natural gas, Japan",
           "coal": "Coal, Australian", "iron_ore": "Iron ore, cfr spot",
           "refined_copper": "Copper", "aluminium": "Aluminum", "soybeans": "Soybeans",
           "wheat": "Wheat, US HRW", "maize": "Maize", "palm_oil": "Palm oil", "urea": "Urea"}
# 等级对照对（品质/地区升贴水）
PAIRS = [("Crude oil, Brent", "Crude oil, Dubai", "轻质低硫 vs 中质含硫（地区+品质）"),
         ("Crude oil, WTI", "Crude oil, Brent", "北美内陆 vs 海运基准（物流+出口瓶颈）"),
         ("Wheat, US HRW", "Wheat, US SRW", "高蛋白 vs 低蛋白（品质）"),
         ("Rice, Thai 5%", "Rice, Thai 25%", "碎米率 5% vs 25%（品质）"),
         ("Coffee, Arabica", "Coffee, Robusta", "精品 vs 商用（品质）"),
         ("Rubber, RSS3", "Rubber, TSR20", "烟片 vs 标准胶（品质+产地）"),
         ("Sugar, world", "Sugar, US", "国际 vs 美国国内（关税+配额）"),
         ("Coal, Australian", "Coal, South African", "高卡低灰 vs 中卡高灰（品质+运费）")]


def load_prices():
    series = defaultdict(dict)
    units = {}
    for line in open(os.path.join(RAW, "ds_wb_commodity_prices", "records.jsonl"), encoding="utf-8"):
        f = json.loads(line)["fields"]
        name = f["commodity"].replace(" **", "").strip()
        series[name][f["period"]] = f["value"]
        units[name] = f["unit"]
    return series, units


def load_flows():
    """返回 {(hs6, flow): {'value':x,'wgt_t':y,'unit_value':z,'partner_share':{...}}}"""
    recs = [json.loads(l)["fields"] for l in open(os.path.join(RAW, "ds_un_comtrade_commodity_flows", "records.jsonl"), encoding="utf-8")]
    out = {}
    for cn in (r for r in recs if r["reporter"] == "China" and r["period"] == "2024"):
        if cn["partner"] != "World":
            continue
        out[(cn["hs6"], cn["flow"])] = {"value": cn["value_usd"], "wgt_t": (cn["net_wgt_kg"] or 0) / 1000.0,
                                        "unit_value": cn["unit_value_usd_t"]}
    # 伙伴份额（2024）
    shares = defaultdict(dict)
    for r in recs:
        if r["reporter"] == "China" and r["period"] == "2024" and r["partner"] != "World" and r["flow"] == "M":
            shares[r["hs6"]][r["partner"]] = r["value_usd"] or 0
    for hs, d in shares.items():
        tot = sum(d.values())
        world = (out.get((hs, "M")) or {}).get("value") or 0
        if tot > 0:
            out.setdefault((hs, "M"), {})["partner_share"] = {k: round(v / tot, 4) for k, v in d.items()}
            hhi = sum((v / tot) ** 2 for v in d.values())
            out[(hs, "M")]["hhi"] = round(hhi, 4)
            out[(hs, "M")]["coverage"] = round(tot / world, 4) if world else None
    return out


NOTE = {
    "crude_oil": "基准与到岸价高度可比（同为轻质低硫），溢价≈0 说明口径可信",
    "lng": "世行为日本长协到岸价，中国进口为澳/卡/美长协，合约结构不同，-10% 不宜直接当套利",
    "coal": "基准为澳洲 6,000 NAR 高卡煤，中国进口以印尼中低卡为主，价差主要是热值品质差异",
    "refined_copper": "LME 现货 vs 中国 CIF 溢价（含关税与洋山溢价），+2.5% 属正常区间",
    "aluminium": "LME 结算 vs 中国进口，含区域溢价与关税",
    "soybeans": "CBOT FOB vs 中国 CFR，+8.6% 主要是运费+巴西升贴水，合理",
    "maize": "Pink Sheet 为美湾 FOB，中国进口以巴西/乌克兰为主且 HS100590 含特种玉米，+43% 需复核，慎用",
    "palm_oil": "FOB 马来/印尼 vs 中国 CFR，-4.2% 偏小，可能是月度错位",
    "iron_ore": "中国不报净重，单位价值不可得",
    "wheat": "中国不报净重，单位价值不可得",
    "urea": "中国是净出口国，进口量极小（0.0 亿美元），无统计意义",
}


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 4)


def write_csv(name, rows, fields):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    return path


def main() -> int:
    series, units = load_prices()
    flows = load_flows()
    os.makedirs(OUT, exist_ok=True)

    # ---------- 01 品质价差
    rows1 = []
    for a, b, meaning in PAIRS:
        if a not in series or b not in series:
            continue
        common = sorted(set(series[a]) & set(series[b]))
        diffs = [round(series[a][p] - series[b][p], 4) for p in common]
        latest_p = max(common)
        latest = round(series[a][latest_p] - series[b][latest_p], 4)
        last5y = [d for p, d in zip(common, diffs) if p >= "2021"]
        mean5 = round(statistics.fmean(last5y), 4) if last5y else None
        sd5 = round(statistics.pstdev(last5y), 4) if len(last5y) > 1 else None
        z = round((latest - mean5) / sd5, 2) if mean5 is not None and sd5 else None
        rows1.append({"等级A": a, "等级B": b, "含义": meaning, "单位": units.get(a, ""),
                      "最新期": latest_p, "最新价差": latest, "5年均值": mean5, "5年分位P10": pct(last5y, 10),
                      "5年分位P50": pct(last5y, 50), "5年分位P90": pct(last5y, 90), "z值": z,
                      "样例数": len(common)})
    write_csv("01_品质价差.csv", rows1, ["等级A", "等级B", "含义", "单位", "最新期", "最新价差", "5年均值",
                                        "5年分位P10", "5年分位P50", "5年分位P90", "z值", "样例数"])

    # ---------- 02 成本曲线轮廓（价格分位代理）
    rows2 = []
    for key, s in PRIMARY.items():
        vals = {p: v * SERIES[s][1] for p, v in series[s].items()}
        v10 = [v for p, v in vals.items() if p >= "2015"]
        v24 = [v for p, v in vals.items() if p.startswith("2024")]
        rows2.append({"商品": key, "基准系列": s, "美元/吨_2024均值": round(statistics.fmean(v24), 1) if v24 else "",
                      "P10": pct(v10, 10), "P25": pct(v10, 25), "P50": pct(v10, 50),
                      "P75": pct(v10, 75), "P90": pct(v10, 90),
                      "最新": round(vals[max(vals)], 1), "口径": "近 10 年价格分位（成本曲线代理，非成本调查）"})
    write_csv("02_成本曲线轮廓.csv", rows2, ["商品", "基准系列", "美元/吨_2024均值", "P10", "P25", "P50", "P75", "P90", "最新", "口径"])

    # ---------- 03 到岸溢价
    HS_OF = {"crude_oil": "270900", "lng": "271111", "coal": "270112", "iron_ore": "260111",
             "refined_copper": "740311", "aluminium": "760110", "soybeans": "120190",
             "wheat": "100190", "maize": "100590", "palm_oil": "151190", "urea": "310210"}
    rows3 = []
    for key, hs in HS_OF.items():
        s = PRIMARY[key]
        v24 = [v * SERIES[s][1] for p, v in series[s].items() if p.startswith("2024")]
        bench = round(statistics.fmean(v24), 2) if v24 else None
        imp = flows.get((hs, "M"), {})
        uv = imp.get("unit_value")
        premium = round(uv - bench, 2) if uv and bench else None
        rows3.append({"商品": key, "HS6": hs, "基准价_美元/吨_2024均值": bench,
                      "中国进口单位价值_美元/吨_2024": round(uv, 2) if uv else "",
                      "隐含到岸溢价_美元/吨": premium,
                      "隐含溢价率_%": round(premium / bench * 100, 2) if premium is not None and bench else "",
                      "进口额_亿美元": round((imp.get("value") or 0) / 1e8, 1) if imp else "",
                      "伙伴集中度HHI": imp.get("hhi", ""),
                      "样本伙伴覆盖率": imp.get("coverage", ""),
                      "可算性": "可算" if premium is not None else "不可算（源侧缺净重）",
                      "可比性备注": NOTE.get(key, "")})
    write_csv("03_到岸溢价.csv", rows3, ["商品", "HS6", "基准价_美元/吨_2024均值", "中国进口单位价值_美元/吨_2024",
                                       "隐含到岸溢价_美元/吨", "隐含溢价率_%", "进口额_亿美元", "伙伴集中度HHI",
                                       "样本伙伴覆盖率", "可算性", "可比性备注"])

    # ---------- 04 成本模型基准（以原油为例逐项拆解）
    crude_bench = [v * 7.33 for p, v in series["Crude oil, Brent"].items() if p.startswith("2024")]
    crude_bt = round(statistics.fmean(crude_bench), 2)
    fx = 7.10          # 见 params.csv：USD/CNY 基准（分析当日中间价口径）
    params = {"FOB 基准价": crude_bt, "海运运费": 20.0, "保险费率_%": 0.3, "关税_%": 0.0,
              "增值税_%": 13.0, "港杂与检验": 6.0}
    def landed(p):
        cif = p["FOB 基准价"] * (1 + p["保险费率_%"] / 100) + p["海运运费"]
        duty = cif * p["关税_%"] / 100
        vat = (cif + duty) * p["增值税_%"] / 100
        return cif, duty, vat, cif + duty + p["港杂与检验"] + vat
    cif, duty, vat, total = landed(params)
    rows4 = [
        {"项目": "FOB 基准价（Brent 2024 均值 ×7.33）", "美元/吨": round(crude_bt, 2), "人民币/吨": round(crude_bt * fx, 2), "来源": "ds_wb_commodity_prices（实测）"},
        {"项目": "海运运费（中东→中国 VLCC 分摊，假设）", "美元/吨": 20.0, "人民币/吨": round(20.0 * fx, 2), "来源": "assumption（无公开企业级运价）"},
        {"项目": "保险费（CIF 0.3%）", "美元/吨": round(cif - crude_bt - 20.0, 2), "人民币/吨": round((cif - crude_bt - 20.0) * fx, 2), "来源": "assumption"},
        {"项目": "关税（0%）", "美元/吨": round(duty, 2), "人民币/吨": round(duty * fx, 2), "来源": "需按海关税则核对"},
        {"项目": "增值税（13%，可抵扣）", "美元/吨": round(vat, 2), "人民币/吨": round(vat * fx, 2), "来源": "assumption（税率固定，抵扣依主体）"},
        {"项目": "港杂/检验（假设）", "美元/吨": 6.0, "人民币/吨": round(6.0 * fx, 2), "来源": "assumption"},
        {"项目": "到岸成本合计", "美元/吨": round(total, 2), "人民币/吨": round(total * fx, 2), "来源": "模型汇总"},
    ]
    write_csv("04_成本模型基准.csv", rows4, ["项目", "美元/吨", "人民币/吨", "来源"])

    # ---------- 05 敏感性（原油，单因子）
    rows5 = []
    base_total = total
    for label, key, factors in [("汇率 USD/CNY", "fx", [0.97, 0.98, 1.0, 1.02, 1.03]),
                                ("海运运费 美元/吨", "freight", [0, 10, 20, 30, 40]),
                                ("关税 %", "tariff", [0, 2, 5, 8, 10]),
                                ("FOB 基准价", "bench", [0.85, 0.925, 1.0, 1.075, 1.15])]:
        for f in factors:
            p = dict(params)
            if key == "fx":
                cur_fx = fx * f
            else:
                cur_fx = fx
            if key == "freight":
                p["海运运费"] = f
            if key == "tariff":
                p["关税_%"] = f
            if key == "bench":
                p["FOB 基准价"] = crude_bt * f
            _, _, _, t = landed(p)
            rows5.append({"因子": label, "取值": f, "到岸成本_美元/吨": round(t, 2),
                          "到岸成本_人民币/吨": round(t * cur_fx, 2),
                          "相对基准变动_%": round((t * cur_fx - base_total * fx) / (base_total * fx) * 100, 2)})
    write_csv("05_敏感性.csv", rows5, ["因子", "取值", "到岸成本_美元/吨", "到岸成本_人民币/吨", "相对基准变动_%"])

    # ---------- 06 压力测试（组合情景）
    scenarios = [
        ("基准", {"海运运费": 20.0, "关税_%": 0.0}, 1.00, 1.00),
        ("红海绕行（运费翻倍）", {"海运运费": 40.0, "关税_%": 0.0}, 1.00, 1.00),
        ("人民币贬值 5%", {"海运运费": 20.0, "关税_%": 0.0}, 1.05, 1.00),
        ("关税上调 5 个百分点", {"海运运费": 20.0, "关税_%": 5.0}, 1.00, 1.00),
        ("基准价下跌 20%", {"海运运费": 20.0, "关税_%": 0.0}, 1.00, 0.80),
        ("三重冲击（运费×2 + 贬值5% + 关税5pp）", {"海运运费": 40.0, "关税_%": 5.0}, 1.05, 1.00),
    ]
    rows6 = []
    for name, delta, fx_mul, bench_mul in scenarios:
        p = dict(params); p.update(delta); p["FOB 基准价"] = crude_bt * bench_mul
        _, _, _, t = landed(p)
        rows6.append({"情景": name, "到岸成本_美元/吨": round(t, 2),
                      "到岸成本_人民币/吨": round(t * fx * fx_mul, 2),
                      "较基准变动_人民币/吨": round(t * fx * fx_mul - base_total * fx, 2),
                      "较基准变动_%": round((t * fx * fx_mul - base_total * fx) / (base_total * fx) * 100, 2)})
    write_csv("06_压力测试.csv", rows6, ["情景", "到岸成本_美元/吨", "到岸成本_人民币/吨", "较基准变动_人民币/吨", "较基准变动_%"])

    # ---------- 07 套利方向
    rows7 = []
    for r in rows3:
        prem = r["隐含溢价率_%"]
        if prem == "":
            direction, why = "数据不足", "中国未报净重，单位价值不可得"
        elif prem <= -3:
            direction, why = "进口窗口偏开", "到岸成交价低于基准价，进口成本有优势"
        elif prem >= 8:
            direction, why = "进口窗口偏闭", "到岸成交价显著高于基准价，成本压力大（或含高额品质/长协升水）"
        else:
            direction, why = "中性", "到岸价与基准价接近，套利空间主要看运费与汇率"
        cov = r["样本伙伴覆盖率"]
        if cov == "" or cov is None:
            strength = "弱（伙伴覆盖缺失）"
        elif cov < 0.6:
            strength = "弱（覆盖 %.0f%%，集中度不可解读）" % (cov * 100)
        elif cov < 0.8:
            strength = "中（覆盖 %.0f%%）" % (cov * 100)
        else:
            strength = "强（覆盖 %.0f%%）" % (cov * 100)
        rows7.append({"商品": r["商品"], "隐含溢价率_%": prem, "方向": direction, "依据": why,
                      "伙伴集中度HHI": r["伙伴集中度HHI"], "解读强度": strength})
    write_csv("07_套利方向.csv", rows7, ["商品", "隐含溢价率_%", "方向", "依据", "伙伴集中度HHI", "解读强度"])

    # ---------- summary
    summary = {
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "data_as_of": {"prices": "2026M11", "flows": "2024 年度（China, partner=World）"},
        "fx_usd_cny_assumed": fx,
        "crude_benchmark_usd_t_2024": crude_bt,
        "crude_landed_usd_t_base": round(base_total, 2),
        "rows": {"品质价差": len(rows1), "成本曲线": len(rows2), "到岸溢价": len(rows3),
                 "敏感性": len(rows5), "压力测试": len(rows6), "套利方向": len(rows7)},
        "note": "运费/关税/保险费/港杂为参数假设，非实测；见 params.csv 与报告第 5 节",
    }
    with open(os.path.join(OUT, "99_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())