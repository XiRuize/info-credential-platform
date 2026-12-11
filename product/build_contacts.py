# -*- coding: utf-8 -*-
"""
出海罗盘 · 联系与触达渠道层 v0 构建器
=====================================
输入（只读，不改动原始台账）：
  1. 出海企业邮箱台账/全量池_A股公司邮箱_*.xlsx
       - 全量池 sheet → A 股上市主体联系主数据（6,193 家，董秘/邮箱/行业/省份/网址）
  2. 出海企业邮箱台账/出海企业邮箱台账.xlsx
       - 邮箱台账 sheet → 已核实出海动态企业的公开商务邮箱（一手来源）
       - 待核清单 sheet → 已识别动态、邮箱未核实的公司
  3. 商会邮箱台账/商会邮箱台账.xlsx
       - 国内商会 / 中东商会 sheet → 触达渠道层（银行客户经理触达出海企业的中介路径）
  4. data/entities.json（若存在，由 build_entities.py 生成）
       - 用于 v0 实体匹配：集团名 ↔ A 股上市主体

输出（只写 product/data/ 目录）：
  product/data/contacts.json

设计约束（写进代码，答辩要能讲）：
  - fail-closed：任何一条输出记录必须带 来源 + 采集日期 + 置信度（高/中/低），
    缺任一项 → 进隔离区 quarantine 并带原因，不静默丢弃、不降级放行。
  - 只收公开商务邮箱（董秘 / IR / 官网商务口径），不含个人私人邮箱。
  - 事实与用途分离：邮箱只是「触达渠道」字段，不据此推断企业出海意图
    （出海意图判定属于 L2 归一层的公告/ODI 信号，不在这里）。
  - 缺失单列不补零：全量池无邮箱的企业只计数，不伪造联系方式。
  - 全量池置信度统一为「中」：东财 datacenter 转引年报口径，原文未逐条核对；
    升级路径 = 用交易所定期报告摘要原文逐条核对后改「高」。
"""
import io, json, re, glob, os, sys, datetime
import openpyxl

BASE = r"C:/Users/生升/Desktop/dataroom/央企海外中标尽调"
OUT = r"C:/Users/生升/Desktop/花旗杯/product"
DATA = OUT + "/data"
if len(sys.argv) > 1:                      # 便于在仓库克隆目录内验证运行
    OUT = sys.argv[1].rstrip("/")
    DATA = OUT + "/data"

POOL_GLOB   = BASE + "/出海企业邮箱台账/全量池_A股公司邮箱_*.xlsx"
BIZ_LEDGER  = BASE + "/出海企业邮箱台账/出海企业邮箱台账.xlsx"
CHAMBER     = BASE + "/商会邮箱台账/商会邮箱台账.xlsx"
ENTITIES    = DATA + "/entities.json"

VALID_CONF = {"高", "中", "低"}


def latest(pattern):
    cands = sorted(glob.glob(pattern))
    if not cands:
        raise FileNotFoundError(pattern)
    return cands[-1]


def txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def rows_of(ws, header_row=1):
    """按表头名取值的 dict 列表；跳过全空行。"""
    hdr = [txt(c.value) for c in ws[header_row]]
    idx = {h: i for i, h in enumerate(hdr) if h}
    out = []
    for r in ws.iter_rows(min_row=header_row + 1, values_only=True):
        rec = {h: (r[i] if i < len(r) else None) for h, i in idx.items()}
        if all(v in (None, "") for v in rec.values()):
            continue
        out.append(rec)
    return out


def gate(rec, required, origin):
    """fail-closed 闸门：必填字段缺失或置信度非法 → 隔离区，带原因。"""
    missing = [k for k in required if not txt(rec.get(k))]
    if txt(rec.get("置信度")) and txt(rec.get("置信度")) not in VALID_CONF:
        missing.append("置信度(非法值:%s)" % rec.get("置信度"))
    if missing:
        return None, {"origin": origin, "reason": "缺失:" + ",".join(missing),
                      "raw": {k: txt(v)[:80] for k, v in rec.items() if txt(v)}}
    return rec, None


def main():
    os.makedirs(DATA, exist_ok=True)
    quarantine = []

    # ---------- 1) 企业联系主数据（全量池，6,193 家 A 股） ----------
    pool_book = openpyxl.load_workbook(latest(POOL_GLOB), data_only=True)
    ws = pool_book["全量池"]
    master, n_no_email, n_unnamed = [], 0, 0
    for rec in rows_of(ws):
        # 身份键三级回退：证券简称 → 公司全称 → 证券代码。
        # 全量池有 248 行东财未回填简称（停牌/退市类），直接跳过会损失约 4% 主数据。
        name = txt(rec.get("证券简称")) or txt(rec.get("公司全称"))
        code = txt(rec.get("证券代码"))
        if not name:
            if code:
                name = code
                n_unnamed += 1
            else:
                n_no_email += 1 if txt(rec.get("联系邮箱")) else 0
                continue
        email = txt(rec.get("联系邮箱"))
        if not email:
            n_no_email += 1          # 缺失单列：只计数，不补零、不输出空记录
            continue
        rec["置信度"] = txt(rec.get("置信度")) or "中"   # 台账口径：转引年报 = 中
        rec["来源"] = txt(rec.get("数据来源")) or "东方财富 datacenter 基本资料（转引年报）"
        g, q = gate(rec, ["证券代码", "证券简称", "联系邮箱", "来源", "采集日期", "置信度"], "全量池")
        if q:
            quarantine.append(q)
            continue
        master.append({
            "code": txt(rec.get("证券代码")),
            "abbr": name,
            "full_name": txt(rec.get("公司全称")),
            "board": txt(rec.get("板块")),
            "industry_em": txt(rec.get("东财行业")),
            "industry_csrc": txt(rec.get("证监会行业")),
            "province": txt(rec.get("省份")),
            "secretary": txt(rec.get("董秘")),
            "email": email,
            "website": txt(rec.get("公司网址")),
            "office": txt(rec.get("办公地址"))[:120],
            "source": rec["来源"],
            "collected": txt(rec.get("采集日期")),
            "confidence": rec["置信度"],
        })
    pool_book.close()

    # ---------- 2) 已核实出海企业联系人（一手来源） ----------
    biz_book = openpyxl.load_workbook(BIZ_LEDGER, data_only=True)
    verified, pending_biz = [], []
    for rec in rows_of(biz_book["邮箱台账"]):
        if not txt(rec.get("公司名称")):
            continue
        g, q = gate(rec, ["公司名称", "邮箱", "来源（文件/渠道）", "采集日期", "置信度"], "邮箱台账")
        if q:
            quarantine.append(q)
            continue
        verified.append({
            "company": txt(rec.get("公司名称")),
            "code": txt(rec.get("证券代码")),
            "industry": txt(rec.get("行业")),
            "expansion_signal": txt(rec.get("出海动态摘要"))[:120],
            "signal_date": txt(rec.get("动态日期")),
            "email": txt(rec.get("邮箱")),
            "email_type": txt(rec.get("邮箱类型")),
            "source": txt(rec.get("来源（文件/渠道）")),
            "source_url": txt(rec.get("来源URL")),
            "collected": txt(rec.get("采集日期")),
            "confidence": txt(rec.get("置信度")),
            "note": txt(rec.get("备注"))[:80],
        })
    for rec in rows_of(biz_book["待核清单"]):
        if not txt(rec.get("公司名称")):
            continue
        pending_biz.append({
            "company": txt(rec.get("公司名称")),
            "expansion_signal": txt(rec.get("出海动态摘要"))[:120],
            "signal_date": txt(rec.get("动态日期")),
            "planned_channel": txt(rec.get("拟查邮箱渠道")),
            "status": txt(rec.get("状态")),
        })
    biz_book.close()

    # ---------- 3) 触达渠道层（商会） ----------
    ch_book = openpyxl.load_workbook(CHAMBER, data_only=True)
    channels = {"domestic": [], "middle_east": []}
    pending_ch = []
    for sheet, key in [("国内商会", "domestic"), ("中东商会", "middle_east")]:
        for rec in rows_of(ch_book[sheet]):
            if not txt(rec.get("商会（机构）名称")):
                continue
            g, q = gate(rec, ["商会（机构）名称", "邮箱", "来源", "采集日期", "置信度"], sheet)
            if q:
                quarantine.append(q)
                continue
            channels[key].append({
                "region": txt(rec.get("区域")),
                "name": txt(rec.get("商会（机构）名称")),
                "type": txt(rec.get("类型")),
                "dept_function": txt(rec.get("部门/邮箱职能")),
                "email": txt(rec.get("邮箱")),
                "contact": txt(rec.get("联系人")),
                "phone": txt(rec.get("电话")),
                "website": txt(rec.get("网址")),
                "source": txt(rec.get("来源")),
                "source_url": txt(rec.get("来源URL")),
                "collected": txt(rec.get("采集日期")),
                "confidence": txt(rec.get("置信度")),
            })
    for rec in rows_of(ch_book["待核清单"]):
        if not txt(rec.get("机构名称")):
            continue
        pending_ch.append({
            "region": txt(rec.get("区域")),
            "name": txt(rec.get("机构名称")),
            "planned_channel": txt(rec.get("拟查渠道")),
            "status": txt(rec.get("状态")),
        })
    ch_book.close()

    # ---------- 4) v0 实体匹配：集团名 ↔ A 股上市主体 ----------
    # 局限（写进 meta，不藏）：纯名称包含匹配，无同义词典、无股权穿透；
    # 集团未上市/主体非 A 股的集团匹配不到，属结构性缺口，由 B3 实体解析层后续接管。
    entity_match, matchable = [], None
    if os.path.exists(ENTITIES):
        ents = json.load(open(ENTITIES, encoding="utf-8")).get("entities", [])
        matchable = [e["name"] for e in ents]
        code_by_abbr = {m["abbr"]: m for m in master}
        for g in matchable:
            hits = [m for m in master if g and (g in m["abbr"] or g in m["full_name"])]
            entity_match.append({
                "group": g,
                "matched": [
                    {"code": m["code"], "abbr": m["abbr"], "email": m["email"],
                     "secretary": m["secretary"], "confidence": m["confidence"]}
                    for m in hits[:5]
                ],
                "match_method": "名称包含（v0 粗匹配，待 B3 实体解析替换）",
            })
    # 已核实出海企业是否已落在 15 家实体层内
    entity_names = set(matchable or [])
    for v in verified:
        v["in_entity_layer"] = any(n and (n in v["company"] or v["company"] in n)
                                   for n in entity_names)

    # ---------- 5) 汇总与自检 ----------
    n_me_countries = sorted({c["region"] for c in channels["middle_east"] if c["region"]})
    meta = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "master_count": len(master),
        "master_pool_total": len(master) + n_no_email,
        "master_no_email_count": n_no_email,
        "master_identity_fallback_count": n_unnamed,
        "verified_overseas_count": len(verified),
        "verified_pending_count": len(pending_biz),
        "channel_domestic_count": len(channels["domestic"]),
        "channel_middle_east_count": len(channels["middle_east"]),
        "channel_pending_count": len(pending_ch),
        "middle_east_regions": n_me_countries,
        "entity_layer_matched": sum(1 for e in entity_match if e["matched"]),
        "entity_layer_total": len(entity_match),
        "quarantine_count": len(quarantine),
        "boundaries": [
            "企业联系主数据覆盖 %d 家 A 股上市主体（邮箱覆盖率 %.1f%%），是上市口径，"
            "非全量中资出海企业名录；非上市国企与海外主体不在其中。"
            % (len(master), 100.0 * len(master) / max(len(master) + n_no_email, 1)),
            "全量池置信度统一为「中」：东方财富 datacenter 转引年报口径，原文未逐条核对；"
            "升级路径 = 交易所定期报告摘要原文逐条核对。",
            "邮箱仅作触达渠道字段，不据此推断企业出海意图；出海意图判定归公告/ODI 信号层。",
            "仅收公开商务邮箱（董秘/IR/官网口径），不含个人私人邮箱；对外使用须遵守反垃圾邮件与数据合规要求。",
            "实体匹配为 v0 名称包含粗匹配（%d/%d 个集团命中），集团未上市或主体非 A 股的"
            "匹配不到，属结构性缺口。" % (sum(1 for e in entity_match if e["matched"]), len(entity_match)),
            "隔离区 %d 条记录因必填字段缺失被拒绝输出（fail-closed），原因与原文截断保留在 quarantine。"
            % len(quarantine),
        ],
        "confidence_legend": {
            "高": "官网 / 政府门户 / 交易所披露文件直读，原文可复核",
            "中": "官方披露经第三方平台转引（如东财 datacenter），原文未逐条核对",
            "低": "仅媒体报道，未经官方渠道印证；只入待核，不入主数据",
        },
    }
    out = {
        "meta": meta,
        "enterprise_master": master,
        "verified_overseas": {"contacts": verified, "pending": pending_biz},
        "channels": {"domestic": channels["domestic"],
                     "middle_east": channels["middle_east"],
                     "pending": pending_ch},
        "entity_match": entity_match,
        "quarantine": quarantine,
    }
    with io.open(DATA + "/contacts.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    # ---------- 自检（不过即退出非 0） ----------
    assert len(master) + n_no_email >= 6000, "全量池行数异常"
    assert n_unnamed < 300, "身份回退行数异常（应 <300，东财简称缺失口径）"
    assert all(m["confidence"] in VALID_CONF and m["source"] and m["collected"] for m in master)
    assert all(c["confidence"] in VALID_CONF and c["source"] for k in ("domestic", "middle_east")
               for c in channels[k])
    assert len(verified) + len(pending_biz) > 0 and len(quarantine) == 0, "邮箱台账存在被隔离记录"
    print("contacts.json 完成：主数据 %d(+%d 无邮箱单列) | 已核实出海 %d | 待核 %d | "
          "渠道 国内 %d + 中东 %d（%s）| 实体命中 %d/%d | 隔离区 %d"
          % (len(master), n_no_email, len(verified), len(pending_biz),
             len(channels["domestic"]), len(channels["middle_east"]),
             "/".join(n_me_countries) or "无",
             sum(1 for e in entity_match if e["matched"]), len(entity_match), len(quarantine)))


if __name__ == "__main__":
    main()
