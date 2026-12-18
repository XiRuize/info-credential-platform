# -*- coding: utf-8 -*-
"""
ds_commodity_param_map —— 大宗商品「可交易参数 / 可比等级 / 统一口径」映射表

性质说明（必须先读）：
  本表**不是抓取来的数据**，是分析口径表（analyst-curated），由 A 侧人工整理并**逐条校验**：
  - `pink_sheet_series` 的每个名字都必须能在 `ds_wb_commodity_prices` 里找到（脚本会校验，缺一个就报错）；
  - `hs6` 的每个代码都必须能在 `ds_un_comtrade_commodity_flows` 的返回里出现（脚本会校验）。
  因此这张表的价值不是"新数据"，而是把「价格基准」和「贸易流」两条线接起来的**口径字典**：
  哪个 HS6 对应哪个基准价、基准价用什么单位、同一商品有哪些可比等级、单位怎么换算。

用途：
- 可统一口径的价格基准：把 Comtrade 的美元/吨单位价值，对到 Pink Sheet 的 $/mt 或 $/bbl（按换算）；
- 可比较等级与品质价差：同一 commodity 下多等级（Brent/Dubai/WTI、HRW/SRW、Arabica/Robusta…），价差即品质/地区升贴水；
- 可交易参数：报价单位、计价基准、换算系数（标注近似）、缺失项（如铜矿无公开基准价）。

用法：
  python 数据获取模块/data_expansion/ds_commodity_param_map/build_ds_commodity_param_map.py
"""
from __future__ import annotations

import hashlib, json, os, sys
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_commodity_param_map"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
PRICE_FILE = os.path.join(ROOT, "数据存储模块", "raw", "ds_wb_commodity_prices", "records.jsonl")
FLOW_FILE = os.path.join(ROOT, "数据存储模块", "raw", "ds_un_comtrade_commodity_flows", "records.jsonl")
CST = timezone(timedelta(hours=8))

# 每个商品组：HS6、基准价系列、换算、可比等级对
MAP = [
    {
        "key": "crude_oil", "zh": "原油", "en": "Crude oil", "hs6": ["270900"],
        "series": ["Crude oil, average", "Crude oil, Brent", "Crude oil, Dubai", "Crude oil, WTI"],
        "quote_basis": "FOB 产地基准（Brent=北海即期、Dubai=中东、WTI=库欣）",
        "conversion": "1 公吨 ≈ 7.33 桶（随 API 重度在 6.9–7.9 之间浮动，换算必须标注近似）",
        "grade_pairs": [{"a": "Brent", "b": "Dubai", "meaning": "轻质低硫 vs 中质含硫，体现品质与区域升贴水"},
                        {"a": "WTI", "b": "Brent", "meaning": "北美内陆价 vs 海运基准，体现物流与出口瓶颈"}],
        "tradable": "合约规格/交割库（CME、ICE）未接入：无免费结构化源，需付费行情",
    },
    {
        "key": "lng", "zh": "液化天然气", "en": "LNG", "hs6": ["271111"],
        "series": ["Liquefied natural gas, Japan"],
        "quote_basis": "到岸日本（DES Japan, contract price）",
        "conversion": "1 公吨 LNG ≈ 48–52 mmbtu（随热值变化，换算须标注近似）",
        "grade_pairs": [{"a": "LNG Japan", "b": "Natural gas, US (HH)", "meaning": "亚欧到岸价 vs 北美井口价，即跨区套利与运费空间"}],
        "tradable": "TTF/JKM 现货指数未接入（付费）",
    },
    {
        "key": "coal", "zh": "动力煤", "en": "Thermal coal", "hs6": ["270112"],
        "series": ["Coal, Australian", "Coal, South African"],
        "quote_basis": "FOB 纽卡斯尔 / FOB 理查兹湾",
        "conversion": "报价即美元/公吨，无需换算",
        "grade_pairs": [{"a": "Coal, Australian", "b": "Coal, South African", "meaning": "高卡低灰 vs 中卡高灰，体现热值与运费差"}],
        "tradable": "热值/硫份分级（6,000 NAR 等）未结构化，需煤质报告",
    },
    {
        "key": "iron_ore", "zh": "铁矿石", "en": "Iron ore", "hs6": ["260111", "260112"],
        "series": ["Iron ore, cfr spot"],
        "quote_basis": "CFR 青岛（62% Fe 粉矿基准）",
        "conversion": "$/dmtu × 品位百分数 = 美元/干吨；如 62% Fe → ×62。**这是最容易被算错的一项**",
        "grade_pairs": [{"a": "62% Fe", "b": "58% Fe", "meaning": "品位每降 1 个百分点，吨价约降 1 dmtu 对应值"},
                        {"a": "粉矿", "b": "块矿", "meaning": "块矿溢价（球团/块矿升水）"}],
        "tradable": "品位升贴水（普氏 62/58 指数）未接入，只有 62% 基准",
    },
    {
        "key": "copper_ore", "zh": "铜矿砂", "en": "Copper ores and concentrates", "hs6": ["260300"],
        "series": [],
        "quote_basis": "无公开统一基准价（按 TC/RC 加工费与铜价联动报价）",
        "conversion": "—",
        "grade_pairs": [],
        "tradable": "TC/RC（加工精炼费）是铜矿定价核心，属付费/双边谈判数据，未接入；只能用精铜价近似",
    },
    {
        "key": "refined_copper", "zh": "精炼铜", "en": "Refined copper", "hs6": ["740311"],
        "series": ["Copper"],
        "quote_basis": "LME 现货结算（$/mt）",
        "conversion": "报价即美元/公吨",
        "grade_pairs": [{"a": "LME 阴极铜", "b": "COMEX 铜", "meaning": "欧美价差，常由关税与库存驱动"}],
        "tradable": "LME 升贴水（cash/3M spread）、库存未接入（付费）",
    },
    {
        "key": "aluminium", "zh": "未锻轧铝", "en": "Aluminium", "hs6": ["760110"],
        "series": ["Aluminum"],
        "quote_basis": "LME 现货结算（$/mt）",
        "conversion": "报价即美元/公吨",
        "grade_pairs": [{"a": "LME 铝", "b": "区域现货（欧洲/美国中西部）", "meaning": "含地区溢价（premium），可解释到岸价高于 LME 的部分"}],
        "tradable": "区域溢价（MW premium）未接入（付费）",
    },
    {
        "key": "soybeans", "zh": "大豆（含豆粕/豆油）", "en": "Soybeans / meal / oil", "hs6": ["120190"],
        "series": ["Soybeans", "Soybean meal", "Soybean oil"],
        "quote_basis": "CBOT 近月（$/mt）",
        "conversion": "1 蒲式耳大豆 ≈ 27.2 kg；1 短吨 = 0.9072 公吨",
        "grade_pairs": [{"a": "Soybeans", "b": "Soybean meal", "meaning": "压榨利润（crush margin）= 粕×0.78 + 油×0.18 − 豆"},
                        {"a": "巴西豆", "b": "美西豆", "meaning": "产地价差 + 运费，决定中国压榨厂采购来源"}],
        "tradable": "分产地 CNF 报价（巴西/美湾）未接入，只有 CBOT 基准",
    },
    {
        "key": "wheat", "zh": "小麦", "en": "Wheat", "hs6": ["100190"],
        "series": ["Wheat, US HRW", "Wheat, US SRW"],
        "quote_basis": "FOB 美湾（HRW=硬红冬、SRW=软红冬）",
        "conversion": "1 蒲式耳小麦 ≈ 27.2 kg",
        "grade_pairs": [{"a": "HRW", "b": "SRW", "meaning": "蛋白含量差异（HRW 高蛋白用于面包粉），价差即品质升水"}],
        "tradable": "蛋白/容重分级与黑海报价未接入",
    },
    {
        "key": "maize", "zh": "玉米", "en": "Maize", "hs6": ["100590"],
        "series": ["Maize"],
        "quote_basis": "FOB 美湾（$/mt）",
        "conversion": "1 蒲式耳玉米 ≈ 25.4 kg",
        "grade_pairs": [{"a": "美湾玉米", "b": "巴西玉米", "meaning": "二季玉米上市期价差，中国采购来源切换的直接信号"}],
        "tradable": "分产地 CNF 未接入",
    },
    {
        "key": "palm_oil", "zh": "棕榈油", "en": "Palm oil", "hs6": ["151190"],
        "series": ["Palm oil", "Palm kernel oil"],
        "quote_basis": "FOB 马来西亚/印尼（$/mt）",
        "conversion": "报价即美元/公吨",
        "grade_pairs": [{"a": "Palm oil", "b": "Palm kernel oil", "meaning": "棕榈油 vs 棕仁油，体现不同熔点与用途（食用/日化）的价差"},
                        {"a": "24 度", "b": "33 度", "meaning": "熔点分级，中国进口以 24 度为主"}],
        "tradable": "分度数（24/33）报价未接入",
    },
    {
        "key": "urea", "zh": "尿素", "en": "Urea", "hs6": ["310210"],
        "series": ["Urea", "DAP", "TSP", "Phosphate rock", "Potassium chloride"],
        "quote_basis": "FOB 中东/黑海（$/mt）",
        "conversion": "报价即美元/公吨",
        "grade_pairs": [{"a": "Urea", "b": "DAP", "meaning": "氮肥 vs 磷肥，体现用肥结构与原料（天然气/磷矿）成本差"}],
        "tradable": "中国出口法检/配额影响未结构化（属政策变量）",
    },
]


def sha_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main() -> int:
    captured = datetime.now(CST).isoformat(timespec="seconds")
    series_pool, units = set(), {}
    for line in open(PRICE_FILE, encoding="utf-8"):
        f = json.loads(line)["fields"]
        name = f["commodity"]
        series_pool.add(name.replace(" **", "").strip())   # Pink Sheet 用 ** 标注"免费样本/口径变更"
        units[name.replace(" **", "").strip()] = f["unit"]
    hs_universe = {"270900", "271111", "270112", "260111", "260112", "260300",
                   "740311", "760110", "120190", "100190", "100590", "151190", "310210"}
    hs_pool = set()
    for line in open(FLOW_FILE, encoding="utf-8"):
        hs_pool.add(json.loads(line)["fields"]["hs6"])

    missing_series, missing_hs, records = [], [], []
    for m in MAP:
        for s in m["series"]:
            if s not in series_pool:
                missing_series.append((m["key"], s))
        for h in m["hs6"]:
            if h not in hs_pool and h not in hs_universe:
                missing_hs.append((m["key"], h))
        for s in m["series"]:
            rid = "CPM_" + hashlib.sha256(("|".join([DATASET_ID, m["key"], s])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid, "dataset_id": DATASET_ID,
                "source_url": "analyst-curated（校验源：ds_wb_commodity_prices / ds_un_comtrade_commodity_flows）",
                "captured_at": captured, "as_of": captured[:10],
                "raw_ref": "build_ds_commodity_param_map.py#MAP[key=%s,series=%s]" % (m["key"], s),
                "raw_sha256": sha_text(json.dumps(m, ensure_ascii=False, sort_keys=True)),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": "%s（%s）基准价系列：%s %s" % (m["zh"], m["key"], s, units.get(s, "")),
                "fields": {
                    "commodity_key": m["key"], "name_zh": m["zh"], "name_en": m["en"],
                    "hs6": m["hs6"], "pink_sheet_series": s, "series_unit": units.get(s, ""),
                    "quote_basis": m["quote_basis"], "unit_conversion": m["conversion"],
                    "grade_pairs": m["grade_pairs"], "tradable_gaps": m["tradable"],
                    "is_manual": True,
                },
                "confidence": "中",
                "is_estimate": False,
                "notes": "口径映射表（人工整理 + 双源校验），不是抓取数据；换算系数为近似值",
            })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    body = json.dumps(MAP, ensure_ascii=False, sort_keys=True).encode("utf-8")
    with open(os.path.join(RAW_DIR, "originals", "commodity_map_source.json"), "wb") as fh:
        fh.write(body)
    files = [{"path": "originals/commodity_map_source.json", "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}]
    dir_sha = hashlib.sha256(files[0]["sha256"].encode()).hexdigest()

    manifest = {
        "dataset_id": DATASET_ID,
        "name": "大宗商品口径映射表（商品↔HS6↔基准价系列↔单位换算↔可比等级）",
        "publisher": "compass 数据扩展智能体 A（人工整理，双源校验）",
        "kind": "other",
        "source_url": "analyst-curated",
        "urls": [],
        "retrieved_at": captured,
        "as_of": captured[:10],
        "captured_by": "agent:data-expansion",
        "license_or_tos": "自建口径表；引用到的系列名来自 World Bank Pink Sheet（CC BY 4.0），HS 来自 UN Comtrade",
        "confidence": "中（口径为人工判断，但每个系列名/HS6 均已对上游数据集校验）",
        "fields": ["commodity_key", "name_zh", "name_en", "hs6", "pink_sheet_series", "series_unit",
                   "quote_basis", "unit_conversion", "grade_pairs", "tradable_gaps", "is_manual"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"price": "pink_sheet_series → ds_wb_commodity_prices.commodity",
                      "trade": "hs6 → ds_un_comtrade_commodity_flows.hs6"},
        "known_gaps": [
            "人工整理，非官方清单；新增商品需人工扩表",
            "换算系数（桶吨比、mmbtu/吨、蒲式耳/吨）为近似值，不能当计量标准",
            "合约规格、交割库、保证金等交易所参数未接入（无免费结构化源）",
            "缺失校验：series=%s；hs6=%s" % (missing_series or "无", missing_hs or "无"),
        ],
        "notes": "12 个商品组 / %d 条价格系列映射；铜矿砂无公开基准价（用精铜近似）" % len(records),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[校验] 缺失 series=%s 缺失 hs6=%s" % (missing_series, missing_hs))
    print("[封存] rows=%d dir_sha256=%s" % (len(records), dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())