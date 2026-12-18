# -*- coding: utf-8 -*-
"""企业出海识别算法层：出海意愿与战略（OEI）/ 出海纠纷风险（ODR）/ 海外信用（OCC）。

输入（全部为已落盘、可回溯的公开数据）：
  数据存储模块/raw/ds_f10_org              A 股 6,193 家工商级字段（证券代码、名称、注册资本、成立/上市日期、员工、行业、省份）
  数据存储模块/raw/ds_f10_region          主营构成·分地区（境外收入与占比，最近 3 期）
  数据存储模块/raw/ds_cninfo_doc          巨潮公告正文抽取（境外投资/境外融资/中标合同，金额与国别）
  数据存储模块/raw/ds_gleif_lei_ashare    GLEIF LEI 定向匹配（registration_status：ISSUED/LAPSED/DUPLICATE）
  数据存储模块/raw/ds_cninfo_overseas_signals  出海动作公告信号（关键词标题命中）
  数据存储模块/raw/ds_cninfo_ip_signals        知识产权公告信号
  数据存储模块/raw/ds_cninfo_legal_risk        司法与监管风险公告信号
  数据存储模块/raw/ds_un_sanctions             UN 制裁名单（英文/中文规范化匹配）
输出：out/ 下 CSV/JSON 与 校验.md；本脚本无第三方依赖，可重复运行。

原则：每个分值都能拆到“哪个数据、哪几条证据、权重多少”；缺失数据计 0 并打 missing 标记，不臆造。
"""
from __future__ import annotations

import csv, json, math, os, re, sys
from collections import Counter, defaultdict
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RAW = os.path.join(ROOT, "数据存储模块", "raw")
OUT = os.path.join(HERE, "out")
REF_DATE = date(2026, 12, 18)
os.makedirs(OUT, exist_ok=True)


def load_jsonl(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def decay(pub: str, half_life: float) -> float:
    try:
        d = datetime.strptime(pub[:10], "%Y-%m-%d").date()
    except Exception:  # noqa: BLE001
        return 0.0
    days = max(0, (REF_DATE - d).days)
    return 0.5 ** (days / half_life)


def norm(s: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (s or "").lower())


# ---------------- 信号权重（全部显式写死，便于审计与调参） ----------------
OVERSEAS_W = {
    "境外投资": 3.0, "境外子公司": 3.0, "海外子公司": 3.0, "海外工厂": 4.0, "境外项目": 3.0, "境外机构": 2.0,
    "境外上市": 3.0, "海外订单": 3.0, "海外业务": 2.0, "海外市场": 2.0, "国际业务": 2.0,
    "出口": 1.5, "外销": 2.0, "对外承包": 3.0, "国际工程": 2.0, "国际认证": 2.0,
    "跨境电商": 2.0, "出海": 2.0, "全球化": 1.0,
}
CAPACITY_KW = {"境外投资", "境外子公司", "海外子公司", "海外工厂", "境外项目", "境外机构"}
MARKET_KW = {"海外订单", "海外业务", "海外市场", "国际业务", "出口", "外销", "对外承包", "国际工程", "国际认证", "跨境电商"}

IP_W = {
    "国际专利": 4.0, "境外专利": 4.0, "商标": 1.5, "发明专利": 1.5, "专利": 1.0,
    "实用新型": 0.8, "软件著作权": 1.0, "知识产权": 1.0, "外观设计": 0.5, "著作权": 0.8,
}
INTL_IP_KW = {"国际专利", "境外专利"}

LEGAL_W = {
    "失信": 8.0, "被执行人": 6.0, "限制消费": 6.0, "破产": 7.0, "冻结": 4.0, "司法拍卖": 3.0,
    "立案": 3.0, "行政处罚": 2.5, "逾期": 2.5, "警示函": 2.0, "违规": 2.0, "仲裁": 1.5, "诉讼": 1.0,
}
SEVERE_KW = {"失信", "被执行人", "限制消费", "破产"}
FOREIGN_TERMS = ("境外", "海外", "香港", "新加坡", "美国", "欧盟", "欧洲", "德国", "法国", "英国", "日本", "韩国",
                 "越南", "印度", "印尼", "马来西亚", "泰国", "墨西哥", "巴西", "非洲", "中东", "沙特", "阿联酋",
                 "跨境", "ICC", "SIAC", "HKIAC", "国际仲裁")

# ---------------- 读取 ----------------
comp = {}
for r in load_jsonl(os.path.join(RAW, "ds_f10_org", "records.jsonl")):
    rec = r.get("record") or {}
    sec = (rec.get("SECURITY_CODE") or "").strip()
    if not sec:
        continue
    comp[sec] = {
        "sec_code": sec, "secucode": rec.get("SECUCODE") or r.get("secucode") or "",
        "name": rec.get("ORG_NAME") or r.get("secucode") or "", "name_en": rec.get("ORG_NAME_EN") or "",
        "reg_capital_wan": fnum(rec.get("REG_CAPITAL")), "emp_num": int(fnum(rec.get("EMP_NUM"))),
        "found_date": (rec.get("FOUND_DATE") or "")[:10], "listing_date": (rec.get("LISTING_DATE") or "")[:10],
        "province": rec.get("PROVINCE") or "", "industry": rec.get("INDUSTRYCSRC1") or "",
        "industry_em": rec.get("EM2016") or "", "market": rec.get("TRADE_MARKET") or "",
        "credit_code": rec.get("REG_NUM") or "",
    }
print("工商主体", len(comp))

# 分地区收入
region = {}
for r in load_jsonl(os.path.join(RAW, "ds_f10_region", "records.jsonl")):
    sec = (r.get("secucode") or "")[:6]
    items = r.get("items") or []
    periods = r.get("periods") or []
    if not sec or not items:
        continue
    p = items[0].get("period") if items else None
    its = [i for i in items if i.get("period") == p]
    tot = sum(fnum(i.get("income")) for i in its)
    ov = [i for i in its if i.get("is_foreign") == 1 or i.get("region_code") == "OVERSEAS"]
    # 同义标签（境外/国外）去重：只保留名称相同的一组，避免重复计入
    by_name = defaultdict(float)
    for i in ov:
        by_name[i.get("item_name") or ""] += fnum(i.get("income"))
    ov_income = max(by_name.values()) if len(by_name) > 1 else sum(by_name.values())
    ratio = min(1.0, ov_income / tot) if tot > 0 else 0.0
    n_ov = 0
    for pp in sorted({i.get("period") for i in items}):
        s = sum(fnum(i.get("income")) for i in items if i.get("period") == pp and (i.get("is_foreign") == 1 or i.get("region_code") == "OVERSEAS"))
        if s > 0:
            n_ov += 1
    region[sec] = {"period": p, "overseas_income": ov_income, "total_income": tot,
                   "overseas_ratio": round(ratio, 4), "n_periods_overseas": n_ov}

# 公告正文抽取（金额：百万美元）
docs = defaultdict(lambda: {"inv_docs": 0, "inv_amount": 0.0, "fin_docs": 0, "fin_amount": 0.0,
                            "contract_docs": 0, "contract_amount": 0.0, "countries": set(), "total_amount": 0.0})
for r in load_jsonl(os.path.join(RAW, "ds_cninfo_doc", "records.jsonl")):
    sec = (r.get("sec_code") or "")[:6]
    if not sec:
        continue
    lo, hi = r.get("amount_usd_low"), r.get("amount_usd_high")
    vals = [fnum(v) for v in (lo, hi) if v is not None]
    amt = sum(vals) / len(vals) if vals else 0.0
    d = docs[sec]
    d["total_amount"] += amt
    cat = r.get("category") or ""
    if cat == "境外投资":
        d["inv_docs"] += 1; d["inv_amount"] += amt
    elif cat == "境外融资":
        d["fin_docs"] += 1; d["fin_amount"] += amt
    elif cat == "中标合同":
        d["contract_docs"] += 1; d["contract_amount"] += amt
    for c in (r.get("country_all") or []):
        if c: d["countries"].add(c)
    if r.get("country"):
        d["countries"].add(r["country"])

# GLEIF
gleif = {}
for r in load_jsonl(os.path.join(RAW, "ds_gleif_lei_ashare", "records.jsonl")):
    f = r.get("fields") or {}
    sec = (r.get("company_hint") or {}).get("secucode", "")[:6]
    if not sec:
        continue
    st = f.get("registration_status") or ""
    rank = {"ISSUED": 3, "DUPLICATE": 2, "LAPSED": 1}.get(st, 0)
    if sec not in gleif or rank > gleif[sec]["rank"]:
        gleif[sec] = {"status": st, "rank": rank, "lei": f.get("lei") or ""}
for r in load_jsonl(os.path.join(RAW, "ds_gleif_lei_ashare", "coverage.jsonl")):
    sec = (r.get("secucode") or "")[:6]
    if sec and sec not in gleif:
        gleif[sec] = {"status": "NO_LEI", "rank": 0, "lei": ""}

# 公告信号：出海动作
overseas_ev = defaultdict(list)
for r in load_jsonl(os.path.join(RAW, "ds_cninfo_overseas_signals", "records.jsonl")):
    f = r.get("fields") or {}
    sec = (f.get("sec_code") or "")[:6]
    if not sec:
        continue
    overseas_ev[sec].append({"pub": f.get("pub_date") or "", "kw": f.get("keywords") or [],
                             "title": f.get("title") or ""})
# 公告信号：知识产权
ip_ev = defaultdict(list)
for r in load_jsonl(os.path.join(RAW, "ds_cninfo_ip_signals", "records.jsonl")):
    f = r.get("fields") or {}
    sec = (f.get("sec_code") or "")[:6]
    if not sec:
        continue
    ip_ev[sec].append({"pub": f.get("pub_date") or "", "kw": f.get("keywords") or [],
                       "title": f.get("title") or ""})
# 公告信号：司法与监管
legal_ev = defaultdict(list)
for r in load_jsonl(os.path.join(RAW, "ds_cninfo_legal_risk", "records.jsonl")):
    f = r.get("fields") or {}
    sec = (f.get("sec_code") or "")[:6]
    if not sec:
        continue
    legal_ev[sec].append({"pub": f.get("pub_date") or "", "kw": f.get("keywords") or [],
                          "title": f.get("title") or ""})

# 官方破产重整（全国企业破产重整案件信息网）
pccz_ev = defaultdict(list)
pccz_path = os.path.join(RAW, "ds_pccz_bankruptcy", "records.jsonl")
if os.path.exists(pccz_path):
    for r in load_jsonl(pccz_path):
        f = r.get("fields") or {}
        sec = (f.get("sec_code") or "")[:6]
        if sec:
            pccz_ev[sec].append({"pub": f.get("publish_date") or "", "direct": bool(f.get("likely_issuer")),
                                 "type": f.get("notice_type") or "", "title": f.get("title") or ""})
# 官方司法拍卖（人民法院诉讼资产网）
auct_ev = defaultdict(list)
auct_path = os.path.join(RAW, "ds_rmfysszc_auction", "records.jsonl")
if os.path.exists(auct_path):
    for r in load_jsonl(auct_path):
        f = r.get("fields") or {}
        sec = (f.get("sec_code") or "")[:6]
        if sec:
            t = f.get("auction_title") or ""
            kw = f.get("asset_keywords") or ""
            full_name = (comp.get(sec) or {}).get("name") or ""
            # 只有标题同时含“股票/股权”且能确认为该公司的股权/证券，才算股权拍卖；其余（房产/车辆/地名）噪声大，不计分
            equity = ("股票" in t or "股权" in t) and ((full_name and full_name in t) or ("证券代码" in t and sec in t))
            auct_ev[sec].append({"pub": f.get("publish_date") or "", "equity": equity, "title": t})

# 证监会行政处罚（按公司全称在标题/摘要中的出现归属）
csrc_ev = defaultdict(list)
csrc_path = os.path.join(RAW, "ds_csrc_penalties", "records.jsonl")
if os.path.exists(csrc_path):
    name_idx = {c["name"]: s for s, c in comp.items() if c["name"]}
    name_pat = re.compile(r"[\u4e00-\u9fffA-Za-z（）()]{4,40}?(?:股份有限公司|有限责任公司|有限公司)")
    for r in load_jsonl(csrc_path):
        f = r.get("fields") or {}
        txt = (f.get("title") or "") + " " + (f.get("memo_head") or "")
        secs = set()
        for cand in set(name_pat.findall(txt)):
            c2 = re.sub(r"[（(].*?[）)]", "", cand)
            for cc in (cand, c2):
                if cc in name_idx:
                    secs.add(name_idx[cc])
        for s in secs:
            csrc_ev[s].append({"pub": f.get("pub_date") or "", "doc_no": f.get("doc_no") or "",
                               "title": f.get("title") or ""})
# 上交所监管措施/纪律处分（按证券代码直接归属）
sse_ev = defaultdict(list)
sse_path = os.path.join(RAW, "ds_sse_regulatory", "records.jsonl")
if os.path.exists(sse_path):
    for r in load_jsonl(sse_path):
        f = r.get("fields") or {}
        sec = (f.get("stock_code") or "").strip()[:6]
        if sec:
            sse_ev[sec].append({"pub": f.get("pub_date") or "", "type": f.get("measure_type") or ""})
SSE_W = {"公开谴责": 6.0, "公开认定": 5.0, "通报批评": 4.0, "监管警示": 2.5, "监管关注": 2.0, "监管工作函": 1.0}

# 制裁名单（只匹配 entity，保守口径：规范化全名精确相等，或英文名 ≥2 个实词且含国别敏感词）
san_names = set()
san_display = {}
for r in load_jsonl(os.path.join(RAW, "ds_un_sanctions", "records.jsonl")):
    if (r.get("entity_type") or "") != "entity":
        continue
    n = norm(r.get("name") or r.get("name_norm") or "")
    if len(n) >= 6:
        san_names.add(n)
        san_display.setdefault(n, r.get("name") or "")
san_hits = {}
for sec, c in comp.items():
    cands = [norm(c["name"]), norm(c["name_en"])]
    for cand in cands:
        if cand and cand in san_names:
            san_hits[sec] = san_display.get(cand, cand)
print("制裁 entity 名单", len(san_names), "精确命中中国企业", len(san_hits))


def cap(x):
    return min(1.0, x)


def logscale(x, ref):
    if x <= 0:
        return 0.0
    return min(1.0, math.log1p(x) / math.log1p(ref))


rows = []
for sec, c in comp.items():
    # ---------- 出海行为 ----------
    beh_raw, cap_raw, mkt_raw, beh_n = 0.0, 0.0, 0.0, 0
    cap_hits = mkt_hits = 0
    for e in overseas_ev.get(sec, []):
        w = max((OVERSEAS_W.get(k, 0.0) for k in e["kw"]), default=0.0)
        d = w * decay(e["pub"], 540)
        beh_raw += d; beh_n += 1
        if set(e["kw"]) & CAPACITY_KW:
            cap_raw += d; cap_hits += 1
        if set(e["kw"]) & MARKET_KW:
            mkt_raw += d; mkt_hits += 1
    # ---------- 知识产权 ----------
    ip_raw, intl_ip_n, ip_n = 0.0, 0, 0
    for e in ip_ev.get(sec, []):
        w = max((IP_W.get(k, 0.0) for k in e["kw"]), default=0.0)
        ip_raw += w * decay(e["pub"], 540); ip_n += 1
        if set(e["kw"]) & INTL_IP_KW:
            intl_ip_n += 1
    # ---------- 司法风险 ----------
    leg_raw, leg_n, leg_12m, severe_n, overseas_leg_n = 0.0, 0, 0, 0, 0
    sev_types = set()
    for e in legal_ev.get(sec, []):
        w = max((LEGAL_W.get(k, 0.0) for k in e["kw"]), default=0.0)
        title = e["title"]
        foreign = any(t in title for t in FOREIGN_TERMS)
        if foreign:
            overseas_leg_n += 1
            w *= 1.5
        # 归属调整：控股子公司/股东/客户等关联方事项，以及“进展公告”重复披露，均按比例折减
        affiliate = any(t in title for t in ("控股子公司", "全资子公司", "子公司", "参股公司", "控股股东", "实际控制人", "股东", "客户", "供应商", "债务人", "下游"))
        progress = any(t in title for t in ("进展公告", "进展", "提示性公告", "延期", "更正"))
        if affiliate:
            w *= 0.35
        if progress:
            w *= 0.40
        leg_raw += w * decay(e["pub"], 540)
        leg_n += 1
        if e["pub"] >= "2025-12-18":
            leg_12m += 1
        if (set(e["kw"]) & SEVERE_KW) and not affiliate and not progress:
            severe_n += 1; sev_types |= (set(e["kw"]) & SEVERE_KW)
    # ---------- 官方破产重整（按 likely_issuer 区分自身/关联提及） ----------
    pccz_direct_n = pccz_related_n = 0
    pccz_types, pccz_latest = set(), ""
    for e in pccz_ev.get(sec, []):
        if e["direct"]:
            pccz_direct_n += 1
            leg_raw += 12.0 * decay(e["pub"], 540)
            severe_n += 1
            sev_types.add("破产重整(官方)")
            if e["type"]:
                pccz_types.add(e["type"])
            pccz_latest = max(pccz_latest, e["pub"])
        else:
            pccz_related_n += 1
            leg_raw += 0.5 * decay(e["pub"], 540)
    # ---------- 官方司法拍卖（股权/股票拍卖重权，其他资产弱权） ----------
    auct_n, auct_eq_n, auct_latest = 0, 0, ""
    for e in auct_ev.get(sec, []):
        auct_n += 1
        auct_latest = max(auct_latest, e["pub"])
        if e["equity"]:
            auct_eq_n += 1
            leg_raw += 0.6 * decay(e["pub"], 540)   # 股权/股票拍卖常是股东层面，权重压低
        # 非股权类拍卖（房产/车辆/地名等）噪声大，只计数不计分
    # ---------- 证监会行政处罚 / 上交所监管措施 ----------
    csrc_n, csrc_latest = 0, ""
    for e in csrc_ev.get(sec, []):
        csrc_n += 1
        csrc_latest = max(csrc_latest, e["pub"])
        leg_raw += 5.0 * decay(e["pub"], 540)
    sse_n, sse_latest, sse_types = 0, "", set()
    for e in sse_ev.get(sec, []):
        sse_n += 1
        sse_latest = max(sse_latest, e["pub"])
        if e["type"]:
            sse_types.add(e["type"])
        leg_raw += SSE_W.get(e["type"], 1.0) * decay(e["pub"], 540)
    # ---------- 规模 ----------
    found_year = int(c["found_date"][:4]) if c["found_date"][:4].isdigit() else None
    list_year = int(c["listing_date"][:4]) if c["listing_date"][:4].isdigit() else None
    age = (REF_DATE.year - found_year) if found_year else 0
    list_years = (REF_DATE.year - list_year) if list_year else 0
    scale01 = cap(0.40 * logscale(c["reg_capital_wan"], 500000) + 0.30 * logscale(c["emp_num"], 50000)
                  + 0.30 * cap(list_years / 20.0))
    # ---------- 收入暴露 ----------
    rg = region.get(sec)
    ov_ratio = rg["overseas_ratio"] if rg else 0.0
    ov_income = rg["overseas_income"] if rg else 0.0
    revenue_present = bool(rg)
    # ---------- 落地金额/国别 ----------
    dd = docs.get(sec) or {"inv_docs": 0, "inv_amount": 0.0, "fin_docs": 0, "fin_amount": 0.0,
                           "contract_docs": 0, "contract_amount": 0.0, "countries": set(), "total_amount": 0.0}
    deal_amt = dd["inv_amount"] + dd["fin_amount"]
    deal01 = cap(0.6 * logscale(deal_amt, 3000) + 0.4 * cap(len(dd["countries"]) / 8.0))
    # ---------- GLEIF ----------
    g = gleif.get(sec) or {"status": "NO_LEI", "rank": 0, "lei": ""}
    lei01 = {"ISSUED": 1.0, "DUPLICATE": 0.35, "LAPSED": 0.35}.get(g["status"], 0.0)
    # ---------- 分项 ----------
    s_beh = 30.0 * logscale(beh_raw, 25.0)
    s_rev = 25.0 * cap(ov_ratio / 0.5)
    s_deal = 20.0 * deal01
    s_lei = 10.0 * lei01
    s_ip = 10.0 * logscale(ip_raw, 12.0)
    s_scale = 5.0 * scale01
    oei = round(s_beh + s_rev + s_deal + s_lei + s_ip + s_scale, 2)

    # ---------- 战略分类 ----------
    flags = []
    if cap_hits >= 2 or dd["inv_docs"] >= 2:
        flags.append("产能出海")
    if cap_hits >= 1 or dd["inv_docs"] >= 1:
        flags.append("对外投资")
    if dd["fin_docs"] >= 1 or any("境外上市" in e["kw"] for e in overseas_ev.get(sec, [])):
        flags.append("资本出海")
    if mkt_hits >= 1 or dd["contract_docs"] >= 1 or ov_ratio >= 0.15:
        flags.append("市场开拓")
    if intl_ip_n > 0 or any(set(e["kw"]) & {"商标"} for e in ip_ev.get(sec, [])):
        flags.append("IP国际化")
    if any(set(e["kw"]) & {"境外上市"} for e in overseas_ev.get(sec, [])):
        flags.append("境外上市")
    if "境外上市" in flags or "资本出海" in flags and dd["fin_docs"] >= 2:
        strategy = "资本出海型"
    elif "产能出海" in flags:
        strategy = "产能出海型"
    elif "市场开拓" in flags:
        strategy = "市场开拓型"
    elif ov_ratio > 0.03 or ip_raw > 0 or beh_raw > 0:
        strategy = "贸易/渠道型"
    else:
        strategy = "未出海/无证据"
    if oei < 12 and strategy in ("市场开拓型", "贸易/渠道型"):
        strategy = "弱信号/待验证"

    # ---------- 纠纷风险 ----------
    odr = round(100.0 * (1.0 - math.exp(-leg_raw / 12.0)), 2)
    odr_level = "低" if odr < 10 else ("关注" if odr < 25 else ("中" if odr < 45 else "高"))

    # ---------- 海外信用 ----------
    income01 = logscale(ov_income / 1e8, 1000) if ov_income > 0 else 0.0  # 单位：亿元，1000 亿封顶
    cap_credit = 45.0 * (0.5 * cap(ov_ratio / 0.5) + 0.5 * income01)
    ext = 15.0 * ((10.0 * lei01 + 5.0 * (0.0 if sec in san_hits else 1.0)) / 15.0)
    clean = 40.0 - min(35.0, odr * 0.35) - min(10.0, severe_n * 3.0)
    occ = round(max(0.0, min(100.0, cap_credit + ext + clean)), 2)
    occ_tier = "A" if occ >= 70 else ("B" if occ >= 55 else ("C" if occ >= 40 else "D"))

    missing = []
    if not revenue_present: missing.append("境外收入缺失")
    if not dd["inv_docs"] and not dd["fin_docs"] and not dd["contract_docs"]: missing.append("无公告金额抽取")
    if g["status"] == "NO_LEI": missing.append("无LEI")
    conf = "高" if (revenue_present and (beh_n or dd["total_amount"])) else ("中" if (revenue_present or beh_n or dd["total_amount"]) else "低")

    rows.append({
        "sec_code": sec, "secucode": c["secucode"], "name": c["name"], "name_en": c["name_en"],
        "province": c["province"], "industry": c["industry"], "reg_capital_wan": round(c["reg_capital_wan"], 2),
        "emp_num": c["emp_num"], "found_date": c["found_date"], "listing_date": c["listing_date"],
        "credit_code": c["credit_code"],
        "oei": oei, "oei_behavior": round(s_beh, 2), "oei_revenue": round(s_rev, 2), "oei_deal": round(s_deal, 2),
        "oei_lei": round(s_lei, 2), "oei_ip": round(s_ip, 2), "oei_scale": round(s_scale, 2),
        "strategy": strategy, "strategy_flags": "|".join(flags),
        "overseas_ratio": ov_ratio, "overseas_income_yuan": round(ov_income, 2),
        "overseas_ratio_period": rg["period"] if rg else "",
        "overseas_signal_events": beh_n, "capacity_events": cap_hits, "market_events": mkt_hits,
        "ip_events": ip_n, "intl_ip_events": intl_ip_n,
        "inv_docs": dd["inv_docs"], "inv_amount_musd": round(dd["inv_amount"], 2),
        "fin_docs": dd["fin_docs"], "fin_amount_musd": round(dd["fin_amount"], 2),
        "contract_docs": dd["contract_docs"], "contract_amount_musd": round(dd["contract_amount"], 2),
        "deal_countries": len(dd["countries"]), "deal_country_list": "|".join(sorted(dd["countries"])[:12]),
        "lei_status": g["status"], "lei": g["lei"], "sanctions_hit": san_hits.get(sec, ""),
        "legal_events": leg_n, "legal_events_12m": leg_12m, "severe_events": severe_n,
        "overseas_linked_legal_events": overseas_leg_n,
        "odr": odr, "odr_level": odr_level, "severe_types": "|".join(sorted(sev_types)),
        "pccz_direct_events": pccz_direct_n, "pccz_related_events": pccz_related_n,
        "pccz_types": "|".join(sorted(pccz_types)), "pccz_latest_date": pccz_latest,
        "auction_events": auct_n, "auction_equity_events": auct_eq_n, "auction_latest_date": auct_latest,
        "csrc_penalties": csrc_n, "csrc_latest_date": csrc_latest,
        "sse_measures": sse_n, "sse_latest_date": sse_latest, "sse_measure_types": "|".join(sorted(sse_types)),
        "occ": occ, "occ_tier": occ_tier, "confidence": conf, "missing": "|".join(missing),
    })

rows.sort(key=lambda r: (-r["oei"], r["sec_code"]))
cols = list(rows[0].keys())
with open(os.path.join(OUT, "企业出海评分_全量.csv"), "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols)
    w.writeheader(); w.writerows(rows)
print("输出全量", len(rows))


def write_top(rows_in, key, n, fname, desc=True):
    s = sorted(rows_in, key=lambda r: (-r[key] if desc else r[key], r["sec_code"]))[:n]
    with open(os.path.join(OUT, fname), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader(); w.writerows(s)


write_top(rows, "oei", 50, "出海意愿TOP50.csv")
write_top(rows, "odr", 50, "出海纠纷风险TOP50.csv")
write_top(rows, "occ", 50, "海外信用TOP50.csv")

# 汇总表
def cnt(key):
    c = Counter(r[key] for r in rows)
    return c

strat = cnt("strategy"); odrl = cnt("odr_level"); occt = cnt("occ_tier")
with open(os.path.join(OUT, "分类汇总.csv"), "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh); w.writerow(["维度", "类别", "企业数", "占比"])
    for k in ("strategy", "odr_level", "occ_tier", "confidence"):
        c = cnt(k)
        for name, v in c.most_common():
            w.writerow([{"strategy": "出海战略", "odr_level": "纠纷风险等级", "occ_tier": "海外信用分层", "confidence": "置信度"}[k], name, v, "%.1f%%" % (100.0 * v / len(rows))])

# ---------------- 校验：OEI 对代理标签的区分度 ----------------
def auc(scores, labels):
    pairs = sorted(zip(scores, labels), key=lambda x: x[0])
    pos = sum(labels); neg = len(labels) - pos
    if pos == 0 or neg == 0:
        return None
    rank_sum, i = 0.0, 0
    for _, y in pairs:
        i += 1
        if y == 1:
            rank_sum += i
    return (rank_sum - pos * (pos + 1) / 2) / (pos * neg)


# 收敛效度：每次把“被预测的那个维度”从总分里剔除，看其余维度能否预测它（避免同义反复）
label_rev = [1 if r["overseas_ratio"] >= 0.10 else 0 for r in rows]
score_norev = [r["oei"] - r["oei_revenue"] for r in rows]
a_oei = auc(score_norev, label_rev)

label_beh = [1 if r["overseas_signal_events"] > 0 else 0 for r in rows]
score_nobeh = [r["oei"] - r["oei_behavior"] for r in rows]
a_oei2 = auc(score_nobeh, label_beh)

label_deal = [1 if r["inv_docs"] >= 1 else 0 for r in rows]
score_nodeal = [r["oei"] - r["oei_deal"] for r in rows]
a_oei3 = auc(score_nodeal, label_deal)

# 战略 vs 行为一致性：产能出海型的 capacity_events 均值
stats = {}
for st in sorted(set(r["strategy"] for r in rows)):
    sub = [r for r in rows if r["strategy"] == st]
    stats[st] = {"n": len(sub), "oei_mean": round(sum(r["oei"] for r in sub) / len(sub), 2),
                 "odr_mean": round(sum(r["odr"] for r in sub) / len(sub), 2),
                 "occ_mean": round(sum(r["occ"] for r in sub) / len(sub), 2),
                 "overseas_ratio_mean": round(sum(r["overseas_ratio"] for r in sub) / len(sub), 3)}

with open(os.path.join(OUT, "校验结果.json"), "w", encoding="utf-8") as fh:
    json.dump({"n": len(rows),
               "auc_norev_vs_overseas_ratio10pct": round(a_oei, 3) if a_oei else None,
               "auc_nobeh_vs_has_overseas_signal": round(a_oei2, 3) if a_oei2 else None,
               "auc_nodeal_vs_has_inv_doc": round(a_oei3, 3) if a_oei3 else None,
               "positives_ratio10": sum(label_rev), "positives_signal": sum(label_beh), "positives_inv_doc": sum(label_deal),
               "strategy_stats": stats,
               "score_quantiles": {k: [round(sorted(r[k] for r in rows)[int(len(rows) * q)], 2) for q in (0.25, 0.5, 0.75, 0.9, 0.99)] for k in ("oei", "odr", "occ")},
               "counts": {"legal_events_total": sum(r["legal_events"] for r in rows),
                          "companies_with_legal": sum(1 for r in rows if r["legal_events"] > 0),
                          "companies_with_severe": sum(1 for r in rows if r["severe_events"] > 0),
                          "companies_with_overseas_legal": sum(1 for r in rows if r["overseas_linked_legal_events"] > 0),
                          "companies_with_inv_docs": sum(1 for r in rows if r["inv_docs"] > 0),
                          "companies_with_overseas_revenue": sum(1 for r in rows if r["overseas_ratio"] > 0),
                          "companies_with_pccz_direct": sum(1 for r in rows if r["pccz_direct_events"] > 0),
                          "companies_with_pccz_related": sum(1 for r in rows if r["pccz_related_events"] > 0),
                          "companies_with_auction": sum(1 for r in rows if r["auction_events"] > 0),
                          "companies_with_auction_equity": sum(1 for r in rows if r["auction_equity_events"] > 0),
                          "companies_with_csrc_penalty": sum(1 for r in rows if r["csrc_penalties"] > 0),
                          "companies_with_sse_measure": sum(1 for r in rows if r["sse_measures"] > 0)},
               "sanctions_exact_hits": san_hits}, fh, ensure_ascii=False, indent=2)
print("AUC", a_oei, a_oei2, a_oei3)
print(json.dumps(stats, ensure_ascii=False, indent=1))
