# -*- coding: utf-8 -*-
"""出海罗盘 · 渠道台账构建器（build_channels.py）

把一次真实尽调研究（中东大型炼糖厂在华采购渠道调研，2026-12-07）的四线
调研笔记（Markdown 表格）归一为统一口径的渠道主体清单 channels.json。

与 build_entities.py 的关系：
  build_entities.py  —— 需求侧：中资出海企业画像 + 金融产品需求（从招标台账）
  build_channels.py  —— 供给侧：中国可承接采购/供货/代理的主体清单（从尽调研究）
两者共用同一套口径纪律：核验状态三级标注、每条必带来源、排除必带理由、
缺失不估算。schema 见 data/channels.json 的 meta.schema_note。

输入（只读，不改动）：
  ../dataroom/央企海外中标尽调/01_原始信源/炼糖厂咨询_2026-12-07/
    A_原糖贸易商与转口渠道.md      A 线：原糖贸易与转口渠道（5 个主体表 + 1 个排除表）
    B1_炼糖设备与工程商.md         B1 线：炼糖设备与工程商（7 个主体表 + 1 个排除表）
    B2_耗材包装与物流.md           B2 线：耗材/包装/物流供应商（17 个主体表）
    D_采购代理与供应链公司.md      D 线：采购代理与供应链公司（6 个主体表）

输出：
  data/channels.json               归一后的渠道主体清单（含排除记录与统计）
"""
import datetime
import json
import re
from pathlib import Path

BASE = Path(r"C:/Users/生升/Desktop/dataroom/央企海外中标尽调")
SRC = BASE / "01_原始信源" / "炼糖厂咨询_2026-12-07"
OUT = Path(r"C:/Users/生升/Desktop/花旗杯/数据分析模块/data")
OUT.mkdir(parents=True, exist_ok=True)

SEP = re.compile(r"^\s*\|[\s:\-\|]+\|\s*$")
MD_LINK = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")
BARE_URL = re.compile(r"https?://[^\s|，,；;)）\]]+")

LINES = {
    "A": "A 原糖贸易与转口",
    "B1": "B1 炼糖设备与工程",
    "B2": "B2 耗材包装与物流",
    "D": "D 采购代理与供应链",
}

# 核验状态三级（与 产品开发报告与调研/口径定义-核验与信源.md 对齐）
VERIF = {"已核验", "部分核验", "未核验"}


def norm_verif(raw):
    """原始标注（可能是多级混合）→ 单一级别。

    判定顺序写死，不依赖集合迭代顺序（早期版本用 `next(v for v in VERIF ...)`，
    结果受 PYTHONHASHSEED 影响，同一份源笔记每次跑出的分布都不同）。
    依据口径文档：主体已核验 + 字段未核验，整条按"部分核验"记，不是"已核验"。
    """
    text = raw or ""
    if "部分核验" in text:
        return "部分核验"
    if "已核验" in text and "未核验" in text:
        return "部分核验"
    if "已核验" in text:
        return "已核验"
    return "未核验"


def cells_of(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def strip_md(text):
    """去 markdown 修饰，保留文本与 URL。"""
    text = re.sub(r"<br\s*/?>", "；", text, flags=re.I)
    text = text.replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip()


def extract_urls(text):
    urls = [m.group(2) for m in MD_LINK.finditer(text)]
    for m in BARE_URL.finditer(text):
        u = m.group(0)
        if u not in urls:
            urls.append(u)
    return urls


def parse_file(path):
    """返回 (rows, excluded_rows)；row=(group, header, cells)。"""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    rows, excluded = [], []
    heading, ncol = "", 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#"):
            heading = ln.strip("# ").strip()
            i += 1
            continue
        if ln.lstrip().startswith("|") and i + 1 < len(lines) and SEP.match(lines[i + 1]):
            header = cells_of(ln)
            j = i + 2
            body = []
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                cells = cells_of(lines[j])
                if len(cells) < len(header):
                    cells += [""] * (len(header) - len(cells))
                elif len(cells) > len(header):
                    cells = cells[: len(header) - 1] + ["；".join(cells[len(header) - 1:])]
                body.append(cells)
                j += 1
            h0 = header[0] if header else ""
            is_entity = "公司名称" in "".join(header[:2]) and h0 != "排名" and h0 != "指标"
            is_excluded = h0 in {"公司", "条目"}
            for cells in body:
                if all(not c for c in cells):
                    continue
                if is_entity:
                    rows.append((heading, header, cells))
                elif is_excluded and "排除" in heading + header[-1] or (is_excluded and h0 == "公司"):
                    excluded.append((heading, header, cells))
            i = j
            continue
        i += 1
    return rows, excluded


def map_entity(line_key, group, header, cells):
    """四线异构列名 → 统一字段。返回 dict 或 None。"""
    h = {name: k for k, name in enumerate(header)}
    name = cells[h.get("#", 0) + 1] if "#" in h else cells[0]
    name = strip_md(name)
    if not name or name in {"—", "合计"}:
        return None
    c = h.get("#", -1) + 1  # 主体表首列偏移

    def get(col):
        idx = h.get(col)
        return strip_md(cells[idx]) if idx is not None and idx < len(cells) else ""

    url_text = get("来源 URL") or get("来源URL")
    verif = get("核验状态")
    verif_norm = norm_verif(verif)

    if line_key == "A":
        category = "；".join(x for x in (get("性质"), get("上市及代码")) if x)
        detail = get("糖业务主营")
        qualification = get("自营进口资质/配额")
        overseas = get("转口与出口经验")
        finance = get("融资与单证能力")
        scale = get("贸易规模与主要货源国")
    elif line_key == "B1":
        category = get("设备/工艺段")
        detail = "；".join(x for x in (get("代表产品与规格或产能"), get("技术来源")) if x)
        qualification = get("资质认证")
        overseas = get("海外业绩（国家+项目+年份）")
        finance = get("EPC 总包能力")
        scale = ""
    elif line_key == "B2":
        category = get("品类")
        detail = get("代表产品与规格")
        qualification = get("资质认证")
        overseas = get("出口经验与中东/食品行业客户案例")
        finance = ""
        scale = get("产能或服务规模")
    else:  # D
        category = get("类型")
        detail = get("服务范围")
        qualification = ""
        overseas = get("中东或食品行业案例")
        finance = "；".join(x for x in (get("收费模式"), get("结算与付款结构")) if x)
        scale = ""

    contact = get("官网与联系方式") or get("联系方式")
    notes = get("备注与风险提示")
    return {
        "name": name,
        "line": LINES[line_key],
        "group": group,
        "category": category,
        "detail": detail,
        "scale": scale,
        "qualification": qualification,
        "overseas": overseas,
        "finance": finance,
        "contact": contact,
        "sources": extract_urls(url_text),
        "verification": verif_norm,
        "verification_raw": verif,
        "notes": notes,
    }


def map_excluded(line_key, group, header, cells):
    h = {name: k for k, name in enumerate(header)}
    name = strip_md(cells[h.get("公司", h.get("条目", 0))])
    reason = strip_md(cells[h.get("核验结论", h.get("排除原因", 1))])
    extra = strip_md(cells[h.get("可能提供的信息（若人工访问）", h.get("性质/代码", 1))])
    urls = extract_urls(cells[h["来源 URL"]]) if "来源 URL" in h else []
    verif = strip_md(cells[h["核验状态"]]) if "核验状态" in h else ""
    verif_norm = norm_verif(verif)
    return {
        "name": name,
        "line": LINES[line_key],
        "group": group,
        "role": "excluded",
        "reason": reason,
        "extra": extra,
        "sources": urls,
        "verification": verif_norm,
        "notes": extra,
    }


def main():
    channels, excluded = [], []
    for key, fname in [("A", "A_原糖贸易商与转口渠道.md"), ("B1", "B1_炼糖设备与工程商.md"),
                       ("B2", "B2_耗材包装与物流.md"), ("D", "D_采购代理与供应链公司.md")]:
        rows, exc = parse_file(SRC / fname)
        for group, header, cells in rows:
            rec = map_entity(key, group, header, cells)
            if rec:
                channels.append(rec)
        for group, header, cells in exc:
            excluded.append(map_excluded(key, group, header, cells))

    # 编号：线内连续
    counters = {}
    for rec in channels:
        key = rec["line"].split(" ")[0]
        counters[key] = counters.get(key, 0) + 1
        rec["id"] = "%s-%02d" % (key, counters[key])
        rec["role"] = "excluded" if "排除" in rec["group"] else "channel"

    # ---------- 自检（DoD：每条必带核验状态与来源；排除必带理由） ----------
    problems = []
    for rec in channels:
        if rec["verification"] not in VERIF:
            problems.append("%s 核验状态异常: %s" % (rec["id"], rec["verification"]))
        if not rec["sources"]:
            problems.append("%s 无来源 URL" % rec["id"])
        if not rec["name"]:
            problems.append("%s 无名称" % rec["id"])
    for rec in excluded:
        if not rec["reason"]:
            problems.append("排除记录 %s 无理由" % rec["name"])
    if problems:
        raise SystemExit("自检失败：\n" + "\n".join(problems))

    def dist(items, field):
        out = {}
        for rec in items:
            k = rec[field] or "—"
            out[k] = out.get(k, 0) + 1
        return out

    meta = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "research": "中东大型炼糖厂在华采购渠道调研（2026-12-07）",
        "channel_count": len(channels),
        "excluded_count": len(excluded),
        "count_by_line": dist(channels, "line"),
        "verification_dist": dist(channels, "verification"),
        "verification_legend": {
            "已核验": "来源可点击且内容一致（对应置信度：高）",
            "部分核验": "主体真实但关键字段无公开披露（对应置信度：中）",
            "未核验": "仅有企业自述或推断，不得作为决策依据（对应置信度：低）",
        },
        "source_types": {
            "官方发布": "政府公告/官方门户（最高权重，如海关总署、商务部）",
            "协会发布": "行业协会/交易所（如中国通用机械工业协会分离机械分会）",
            "媒体报道": "主流财经媒体（标注发布日期）",
            "平台页面": "B2B 平台/工商信息（产能与案例仅作线索）",
            "企业自述": "官网自述（凡未经第三方佐证的能力声明，一律标未核验或部分核验）",
        },
        "boundaries": [
            "本清单为供给侧渠道样例（中国可承接采购/供货/代理的主体），与 build_entities.py 的需求侧企业画像互补；",
            "各主体实际费率、中东具体业绩、非上市主体资质与财务均无公开披露，字段中一律标『须询价/须尽调』，未做估算；",
            "排除记录表示『经核验否定』（如经核验无糖业务），不是『信号弱』——拒绝也要留痕；",
            "时效性信息（运价/船期/政策）以原始调研核验日期 2026-12-07 为准，使用前须复核是否失效。",
        ],
        "schema_note": {
            "id": "线前缀 + 线内序号，如 A-01 / B1-07",
            "line": "四线之一：A 原糖贸易与转口 / B1 炼糖设备与工程 / B2 耗材包装与物流 / D 采购代理与供应链",
            "role": "channel=候选主体；excluded=经核验排除（附 reason）",
            "verification": "已核验 | 部分核验 | 未核验（三级，判定规则见 产品开发报告与调研/口径定义-核验与信源.md）",
            "sources": "来源 URL 列表，来自原始调研笔记的『来源 URL』列，未做任何改写",
        },
    }

    payload = {"meta": meta, "channels": channels, "excluded": excluded}
    out_path = OUT / "channels.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    print("saved:", out_path)
    print(json.dumps({k: v for k, v in meta.items() if k not in ("boundaries", "schema_note",
                                                                 "verification_legend", "source_types")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
