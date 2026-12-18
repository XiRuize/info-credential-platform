# -*- coding: utf-8 -*-
"""纯函数解析器：输入「一次原始响应」，输出「规范化记录」，不做任何 IO。

这样解析器可以离线单测（fixture 直接喂 dict），采集与解析互不牵连；
``数据获取模块.collect.*`` 与 ``数据获取模块.pipeline.adapters`` 共用同一套解析结果，
避免出现「脚本一套、管道一套」的双轨解析。
"""
from __future__ import annotations

import re
from typing import Any

from 数据分析模块.core.normalize import clean_text

# 地区名 → 统一口径（只做归一，不做推断；未命中的保留原文并标 foreign=None）
REGION_MAP = {
    "中国": ("CN", 0), "中国大陆": ("CN", 0), "境内": ("CN", 0), "国内": ("CN", 0),
    "中国香港": ("HK", 1), "香港": ("HK", 1), "中国澳门": ("MO", 1), "澳门": ("MO", 1),
    "中国台湾": ("TW", 1), "台湾": ("TW", 1),
    "亚洲": ("ASIA", 1), "亚洲其他": ("ASIA", 1), "亚洲(除中国)": ("ASIA", 1),
    "东南亚": ("SEA", 1), "亚太": ("APAC", 1), "亚太地区": ("APAC", 1),
    "欧洲": ("EU", 1), "欧盟": ("EU", 1), "欧洲及其他": ("EU", 1),
    "北美": ("NA", 1), "美国": ("US", 1), "美洲": ("AM", 1), "南美": ("AM", 1),
    "非洲": ("AF", 1), "大洋洲": ("OC", 1), "澳洲": ("OC", 1),
    "中东": ("ME", 1), "中亚": ("CAS", 1), "俄罗斯": ("RU", 1), "日本": ("JP", 1),
    "韩国": ("KR", 1), "印度": ("IN", 1), "巴西": ("BR", 1), "墨西哥": ("MX", 1),
    "境外": ("OVERSEAS", 1), "海外": ("OVERSEAS", 1), "国外": ("OVERSEAS", 1),
    "其他国家/地区": ("OTHER", 1), "其他地区": ("OTHER", 1), "其他": ("OTHER", None),
}

DOMESTIC_HINT = ("华北", "华东", "华南", "华中", "东北", "西北", "西南", "西区", "东区",
                 "南区", "北区", "总部", "国内", "境内", "本省", "省内", "省外", "大区")


def canon_region(name: str) -> tuple[str, int | None]:
    """地区名 → (region_code, is_foreign)。is_foreign: 1 境外 / 0 境内 / None 无法判定。"""
    key = (name or "").strip()
    if not key:
        return "未披露", None
    if key in REGION_MAP:
        return REGION_MAP[key]
    for k, v in REGION_MAP.items():
        if k and k != "其他" and k in key:
            return v
    if any(h in key for h in DOMESTIC_HINT) or key.endswith(("区", "区域")):
        return "CN_DOMESTIC", 0
    if key in ("其他", "其他业务", "其他主营业务", "其他收入"):
        return "OTHER", None
    return key, None


def strip_em(text: str | None) -> str:
    return re.sub(r"</?em>", "", text or "")


# ---------------------------------------------------------------- 标题分类（唯一口径）
# 这组规则原来只写在 warehouse/build.py，采集侧要按类目挑公告（决定抓不抓 PDF）时
# 只能复制一份，容易两套口径漂移。现收口到这里，构建与采集共用同一套正则。
COUNTRIES = [
    "阿联酋", "沙特阿拉伯", "沙特", "卡塔尔", "科威特", "阿曼", "巴林", "伊拉克", "伊朗", "以色列",
    "土耳其", "埃及", "阿尔及利亚", "摩洛哥", "突尼斯", "利比亚", "苏丹", "埃塞俄比亚", "肯尼亚",
    "坦桑尼亚", "尼日利亚", "加纳", "南非", "安哥拉", "赞比亚", "津巴布韦", "莫桑比克", "刚果",
    "印度尼西亚", "印尼", "马来西亚", "泰国", "越南", "老挝", "柬埔寨", "缅甸", "菲律宾", "新加坡",
    "文莱", "印度", "巴基斯坦", "孟加拉", "斯里兰卡", "尼泊尔", "哈萨克斯坦", "乌兹别克斯坦",
    "吉尔吉斯斯坦", "塔吉克斯坦", "土库曼斯坦", "蒙古", "俄罗斯", "白俄罗斯", "乌克兰", "波兰",
    "德国", "法国", "英国", "爱尔兰", "荷兰", "比利时", "卢森堡", "瑞士", "奥地利", "意大利",
    "西班牙", "葡萄牙", "希腊", "瑞典", "挪威", "丹麦", "芬兰", "捷克", "匈牙利", "罗马尼亚",
    "塞尔维亚", "美国", "加拿大", "墨西哥", "巴西", "阿根廷", "智利", "秘鲁", "哥伦比亚",
    "厄瓜多尔", "委内瑞拉", "玻利维亚", "乌拉圭", "巴拉圭", "澳大利亚", "新西兰",
    "日本", "韩国", "中国香港", "香港", "中国澳门", "澳门", "中国台湾", "台湾",
    # 出海常见目的地/离岸地（2026-12 补：正文与标题都会出现，缺了会把「开曼设立」判成未披露）
    "赞比亚", "纳米比亚", "博茨瓦纳", "乌干达", "卢旺达", "科特迪瓦", "喀麦隆", "塞内加尔",
    "几内亚", "加蓬", "马达加斯加", "毛里塔尼亚", "吉布提", "约旦", "阿塞拜疆", "格鲁吉亚",
    "亚美尼亚", "斯洛伐克", "斯洛文尼亚", "克罗地亚", "保加利亚", "立陶宛", "拉脱维亚",
    "爱沙尼亚", "冰岛", "巴拿马", "毛里求斯", "塞舌尔", "英属维尔京群岛", "维尔京群岛",
    "开曼群岛", "开曼", "百慕大", "泽西岛", "根西岛", "马绍尔群岛", "萨摩亚", "斐济",
    "巴布亚新几内亚", "东帝汶",
    "马里", "尼日尔", "乍得", "索马里", "利比里亚", "塞拉利昂", "冈比亚", "多哥", "贝宁",
    "布基纳法索", "马拉维", "布隆迪", "莱索托", "赤道几内亚", "南苏丹", "马尔代夫", "不丹",
]
COUNTRY_CANON = {"沙特": "沙特阿拉伯", "印尼": "印度尼西亚", "香港": "中国香港",
                 "澳门": "中国澳门", "台湾": "中国台湾"}

RE_IP = re.compile(r"专利|知识产权|商标|著作权")
RE_FIN = re.compile(r"境外上市|H股|GDR|全球存托|境外发行|美元债|境外债券|境外融资|境外配股")
RE_ODI = re.compile(r"境外投资|对外投资|境外子公司|境外机构|设立.{0,12}(子公司|公司)|新设|合资|境外并购|海外并购")
RE_AWARD = re.compile(r"中标|重大合同|合同|订单|框架协议|签约")
RE_CAPEX = re.compile(r"增资|扩产|投产|项目投资|建设|产能")
RE_OVERSEAS = re.compile(r"境外|海外|出海|国际化|全球")


def find_country(text: str) -> str | None:
    hits = [c for c in COUNTRIES if c in (text or "")]
    if not hits:
        return None
    hits.sort(key=len, reverse=True)
    return COUNTRY_CANON.get(hits[0], hits[0])


def classify_title(title: str) -> tuple[str, str | None]:
    """返回 (一级分类, 国别/None)。顺序即优先级，可审计。"""
    c = find_country(title)
    if RE_IP.search(title or ""):
        return "知识产权", c
    if RE_FIN.search(title or ""):
        return "境外融资", c
    if RE_ODI.search(title or ""):
        return "境外投资", c
    if RE_AWARD.search(title or ""):
        return "中标合同", c
    if RE_CAPEX.search(title or ""):
        return "增资扩产", c
    return "其他", c


def is_overseas(title: str, country: str | None) -> bool:
    return bool(country) or bool(RE_OVERSEAS.search(title or ""))


# ---------------------------------------------------------------- 巨潮公告
def cninfo_records(data: dict, *, keyword: str, meta: dict) -> list[dict]:
    """巨潮全文检索一页 → 若干 ``{announcement, meta, keywords}`` 记录。

    ``meta`` 为本次响应的元信息（url/status/captured_at/sha256/bytes），逐条挂上去，
    这样每条公告都能回放到「哪次请求的哪个响应」。
    """
    out: list[dict] = []
    for a in (data.get("announcements") or []):
        if not a.get("announcementId"):
            continue
        out.append({"announcement": a, "meta": dict(meta), "keywords": [keyword]})
    return out


def _keywords_of(rec: dict) -> set[str]:
    """兼容两种落盘：管道记录用 ``keywords``（列表），历史落盘用 ``keyword``（单个）。"""
    kws = set(rec.get("keywords") or [])
    single = rec.get("keyword")
    if isinstance(single, str) and single:
        kws.add(single)
    return kws


def merge_cninfo(records: list[dict]) -> list[dict]:
    """同一 announcementId 的多关键词命中合并成一条（关键词取并集，meta 取首次）。"""
    merged: dict[str, dict] = {}
    for rec in records:
        aid = (rec.get("announcement") or {}).get("announcementId")
        if not aid:
            continue
        kws = _keywords_of(rec)
        cur = merged.get(aid)
        if cur is None:
            merged[aid] = {"announcement": rec["announcement"], "meta": rec["meta"],
                           "keywords": sorted(kws)}
            continue
        cur["keywords"] = sorted(set(cur["keywords"]) | kws)
    return list(merged.values())


# ---------------------------------------------------------------- 东财 F10
def f10_org_record(secucode: str, data: dict, meta: dict) -> dict | None:
    rows = ((data.get("result") or {}).get("data")) or []
    if not rows:
        return None
    return {"secucode": secucode, "meta": dict(meta), "record": rows[0]}


def f10_holders_record(secucode: str, data: dict, meta: dict) -> dict | None:
    rows = ((data.get("result") or {}).get("data")) or []
    if not rows:
        return None
    latest = rows[0]["END_DATE"]
    return {"secucode": secucode, "end_date": latest[:10], "meta": dict(meta),
            "holders": [r for r in rows if r["END_DATE"] == latest]}


def f10_region_record(secucode: str, data: dict, meta: dict, *, periods: int = 3) -> dict | None:
    rows = ((data.get("result") or {}).get("data")) or []
    if not rows:
        return None
    region_rows = [r for r in rows if str(r.get("MAINOP_TYPE")) == "3"]
    dates: list[str] = []
    for r in region_rows:
        d = (r.get("REPORT_DATE") or "")[:10]
        if d and d not in dates:
            dates.append(d)
    dates = sorted(dates, reverse=True)   # 不依赖上游排序，最新报告期永远在前
    keep = set(dates[:periods])
    items = []
    for r in region_rows:
        d = (r.get("REPORT_DATE") or "")[:10]
        if d not in keep:
            continue
        name = clean_text(r.get("ITEM_NAME"))
        code, foreign = canon_region(name)
        items.append({
            "period": d, "item_name": name, "region_code": code, "is_foreign": foreign,
            "income": r.get("MAIN_BUSINESS_INCOME"), "cost": r.get("MAIN_BUSINESS_COST"),
            "profit": r.get("MAIN_BUSINESS_RPOFIT"), "ratio": r.get("MBI_RATIO"),
        })
    return {"secucode": secucode, "name": rows[0].get("SECURITY_NAME_ABBR"), "meta": dict(meta),
            "periods": sorted(keep, reverse=True), "items": items}


PARSERS = {
    "cninfo": cninfo_records,
    "f10_org": f10_org_record,
    "f10_holders": f10_holders_record,
    "f10_region": f10_region_record,
    "gleif_lei": None,   # A 侧已解析交付，B 侧直接消费 records.jsonl
}


def parse(parser: str, *args: Any, **kw: Any) -> Any:
    fn = PARSERS.get(parser)
    if fn is None:
        raise KeyError(f"解析器未实现或由上游交付：{parser}")
    return fn(*args, **kw)