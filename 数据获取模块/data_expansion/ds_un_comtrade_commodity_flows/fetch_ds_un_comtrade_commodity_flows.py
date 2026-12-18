# -*- coding: utf-8 -*-
"""
ds_un_comtrade_commodity_flows —— 主要大宗商品的出口流/进口流/伙伴网络/单位价值

来源：UN Comtrade 公开预览接口
      https://comtradeapi.un.org/public/v1/preview/C/A/HS
口径：HS6 商品 × 报告国 × 伙伴国 × 流向（X 出口 / M 进口 / RX 再出口 / RM 再进口）× 年度或月度；
      primaryValue 为美元值（进口按 CIF、出口按 FOB，Comtrade 惯例），netWgt 为净重（kg），
      单位价值 = primaryValue / (netWgt/1000) 即美元/吨，可直接与 Pink Sheet 的 $/mt 基准价对比。

用途：
- 出口流 / 进口流：某商品中国的进出口规模与来源地集中度；
- 伙伴网络：按伙伴国的份额与集中度（HHI）；
- 量价结构 / 单位价值：单价与基准价的偏离（隐含运保费与品质差）；
- 转口/再出口：香港（344）的 RX/RM 流向，识别经港转口；
- 季节性：月度序列；
- 异常信号：可由月度值做 z-score（公式见链路数据地图）。

用法：
  python 数据获取模块/data_expansion/ds_un_comtrade_commodity_flows/fetch_ds_un_comtrade_commodity_flows.py --dry-run
  python 数据获取模块/data_expansion/ds_un_comtrade_commodity_flows/fetch_ds_un_comtrade_commodity_flows.py
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_un_comtrade_commodity_flows"
API_A = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"   # 年度
API_M = "https://comtradeapi.un.org/public/v1/preview/C/M/HS"   # 月度
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "compass-data-expansion/1.0", "Accept": "application/json"}
CST = timezone(timedelta(hours=8))

# 13 个 HS6：能源 / 金属矿 / 农产品 / 化肥
CODES = {
    "270900": "原油", "271111": "液化天然气", "270112": "烟煤",
    "260111": "铁矿石（未烧结）", "260112": "铁矿石（烧结）", "260300": "铜矿砂",
    "740311": "精炼铜（阴极）", "760110": "未锻轧铝（非合金）",
    "120190": "大豆", "100190": "小麦", "100590": "玉米", "151190": "棕榈油", "310210": "尿素",
}
HS_DESC = {
    "270900": "Petroleum oils, crude", "271111": "Natural gas, liquefied",
    "270112": "Coal; bituminous", "260111": "Iron ores and concentrates, non-agglomerated",
    "260112": "Iron ores and concentrates, agglomerated", "260300": "Copper ores and concentrates",
    "740311": "Copper; refined, cathodes and sections of cathodes",
    "760110": "Aluminium; unwrought, not alloyed",
    "120190": "Soya beans; other than seed", "100190": "Wheat; other than durum",
    "100590": "Maize (corn); other than seed", "151190": "Palm oil; refined but not chemically modified",
    "310210": "Urea; whether or not in aqueous solution",
}

PARTNERS = {"0": "World", "36": "Australia", "76": "Brazil", "643": "Russia", "682": "Saudi Arabia",
            "360": "Indonesia", "392": "Japan", "410": "Korea", "840": "USA", "276": "Germany",
            "124": "Canada", "710": "South Africa"}

REPORTERS = {"156": "China", "36": "Australia", "76": "Brazil", "682": "Saudi Arabia",
             "360": "Indonesia", "643": "Russia"}
SUPPLIERS = ["36", "76", "682", "360", "643"]

QUERIES = []
# preview 接口：每次只允许 1 个 period
for _y in range(2018, 2026):
    QUERIES.append(("china_annual_%d" % _y,
                    {"reporterCode": "156", "period": str(_y), "cmdCode": ",".join(CODES),
                     "flowCode": "X,M", "partnerCode": "0"}, "A"))
for _m in range(1, 13):
    QUERIES.append(("china_monthly_2024%02d" % _m,
                    {"reporterCode": "156", "period": "2024%02d" % _m, "cmdCode": ",".join(CODES),
                     "flowCode": "X,M", "partnerCode": "0"}, "M"))
for _y in ("2024", "2025"):
    QUERIES.append(("china_partners_%s" % _y,
                    {"reporterCode": "156", "period": _y, "cmdCode": ",".join(CODES),
                     "flowCode": "X,M", "partnerCode": ",".join(PARTNERS)}, "A"))
for _rep in SUPPLIERS:
    for _y in ("2024", "2025"):
        QUERIES.append(("supplier_%s_%s" % (_rep, _y),
                        {"reporterCode": _rep, "period": _y, "cmdCode": ",".join(CODES),
                         "flowCode": "X", "partnerCode": "0"}, "A"))

def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def call(params: dict, freq: str = "A", tries: int = 6) -> tuple[bytes, dict]:
    base = API_A if freq == "A" else API_M
    url = base + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                b = r.read()
            return b, json.loads(b)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3.0 * (i + 1))
    raise RuntimeError("请求失败 %s: %s" % (url, last))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    files, records = [], []

    for name, params, freq in QUERIES:
        blob, d = call(params, freq)
        rows = d.get("data") or []
        err = d.get("error") or d.get("validationErrors")
        print("[%s] %d 行%s" % (name, len(rows), ("  !! %s" % str(err)[:120]) if err else ""))
        fname = "%s.json" % name
        with open(os.path.join(ORIG_DIR, fname), "wb") as fh:
            fh.write(blob)
        files.append({"path": "originals/" + fname, "bytes": len(blob), "sha256": sha(blob),
                      "url": (API_A if freq == "A" else API_M) + "?" + urllib.parse.urlencode(params)})
        if args.dry_run:
            continue

        for row in rows:
            cmd = str(row.get("cmdCode") or "")
            if cmd not in CODES:
                continue
            flow = row.get("flowCode") or ""
            pv_partner = row.get("partnerCode")
            partner = "" if pv_partner is None else str(pv_partner)   # 注意：0=World，不能用 or 兜底
            period = str(row.get("period") or row.get("refPeriodId") or "")
            freq = row.get("freqCode") or ("A" if len(period) == 4 else "M")
            pv = row.get("primaryValue")
            nw = row.get("netWgt")
            uv = None
            try:
                if pv and nw and float(nw) > 0:
                    uv = round(float(pv) / (float(nw) / 1000.0), 4)   # 美元/吨
            except (TypeError, ValueError):
                uv = None
            rid = "TRF_" + hashlib.sha256(("|".join([DATASET_ID, str(row.get("reporterCode")), cmd,
                                                      flow, partner, period])).encode()).hexdigest()[:20]
            records.append({
                "record_id": rid, "dataset_id": DATASET_ID,
                "source_url": (API_A if freq == "A" else API_M) + "?" + urllib.parse.urlencode(params),
                "captured_at": captured, "as_of": period,
                "raw_ref": "originals/%s#data[cmdCode=%s,flow=%s,partner=%s,period=%s]" % (fname, cmd, flow, partner, period),
                "raw_sha256": sha(blob),
                "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                "title": "%s %s %s %s %s = %s USD" % (reporter_name(row.get("reporterCode")), period, result_flow(flow),
                                                      CODES[cmd], partner_name(partner),
                                                      ("%.0f" % float(pv)) if pv not in (None, "") else "-"),
                "fields": {
                    "reporter_code": row.get("reporterCode"), "reporter": reporter_name(row.get("reporterCode")),
                    "partner_code": row.get("partnerCode"), "partner": partner_name(partner),
                    "hs6": cmd, "hs_desc": row.get("cmdDesc") or HS_DESC.get(cmd, ""), "commodity_zh": CODES[cmd],
                    "flow": flow, "flow_desc": result_flow(flow),
                    "freq": freq, "period": period,
                    "value_usd": pv, "net_wgt_kg": nw, "qty": row.get("qty"),
                    "qty_unit": row.get("qtyUnitAbbr"), "unit_value_usd_t": uv,
                    "cif_usd": row.get("cifvalue"), "fob_usd": row.get("fobvalue"),
                },
                "confidence": "高", "is_estimate": False,
                "notes": "UN Comtrade preview；进口按 CIF、出口按 FOB；单位价值=value/(netWgt/1000)",
            })
        time.sleep(2.5)

    if args.dry_run:
        print(json.dumps(records[:2], ensure_ascii=False, indent=1)[:800])
        return 0

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    periods = sorted({r["fields"]["period"] for r in records})
    flows = {}
    for r in records:
        flows[r["fields"]["flow"]] = flows.get(r["fields"]["flow"], 0) + 1
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "UN Comtrade·主要大宗商品贸易流（中国年度/月度 + 伙伴 + 香港转口）",
        "publisher": "UN Comtrade（联合国统计司）",
        "kind": "other",
        "source_url": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": periods[-1] if periods else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "UN Comtrade 公开数据，需注明来源；免费预览接口有每日调用上限",
        "confidence": "高",
        "fields": ["reporter", "partner", "hs6", "hs_desc", "commodity_zh", "flow", "freq", "period",
                   "value_usd", "net_wgt_kg", "qty", "qty_unit", "unit_value_usd_t", "cif_usd", "fob_usd"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"commodity": "hs6（与自建 commodity→HS6 映射表对接）", "price": "period + commodity（与 Pink Sheet 月度价对比单位价值）"},
        "known_gaps": [
            "只覆盖 13 个 HS6 与 4 组查询，非全商品；其他国家作为报告国未接入",
            "2025 年部分月份/国家的数据可能尚未上报完成（Comtrade 有 1–6 个月滞后）",
            "再出口仅取香港（344），未覆盖新加坡/迪拜等转口枢纽",
            "价值口径：进口 CIF、出口 FOB，直接相减会混入运保费，不能当贸易差额",
        ],
        "notes": "流向计数 %s；期间 %s ~ %s" % (flows, periods[0] if periods else "-", periods[-1] if periods else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 期间=%s~%s dir_sha256=%s" % (len(records), periods[0], periods[-1], dir_sha[:16]))
    return 0


def result_flow(flow: str) -> str:
    return {"X": "出口", "M": "进口", "RX": "再出口", "RM": "再进口"}.get(flow, flow)


def reporter_name(code) -> str:
    return REPORTERS.get(str(code), str(code))


def partner_name(code: str) -> str:
    return PARTNERS.get(str(code), str(code))


if __name__ == "__main__":
    sys.exit(main())