"""B4 需求映射规则表 —— 板块归类 / 产品线强度 / 敞口系数。

口径纪律（答辩要能讲）：
- 产品线名沿用花旗挑战题面「银行产品线」原文，一字不改（移植自 product/build_entities.py），
  便于对照评分；保函不属于题面产品线，单列为「前置需求」。
  ⚠️ 待核原文：文档口径写「六条产品线 + 保函」，本仓已交付 demo 与老脚本均为
  5 条产品线 + 保函；题面原文文件不在本机，第六条无法核实——沿用 5+保函，不自行编造。
- 板块 → 强度（0-3）：3 = 结构性刚需，1 = 弱相关。依据：EPC 与装备出口的银行产品结构
  （保函/信用证/项目贷），运维类以结算与现金管理为主。
- 敞口系数为**行业经验值**（设计说明 G3）：敞口只能排序，不能做授信。
- 老管线板块取自台账「业务板块」现成列；平台侧标的来自门户标题，故新增关键词归类器
  classify_sector（确定性关键词匹配，非模型——可解释、可复算）。
"""

from __future__ import annotations

# 产品线（题面原文）+ 保函（前置需求）
PRODUCT_LINES: dict[str, str] = {
    "settlement": "跨境结算与账户",
    "fx": "外汇避险",
    "trade_finance": "贸易融资",
    "cash_mgmt": "现金管理",
    "ma_project": "并购和项目融资",
}
GUARANTEE_LABEL = "保函（投标/履约/预付款）"

# 每个板块 → 需求强度（0-3）。逐字移植自 product/build_entities.py。
SECTOR_RULES: dict[str, dict[str, int]] = {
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
# 未命中任何板块规则的兜底（与老脚本 sector_rule 默认一致）
SECTOR_RULES_DEFAULT = {"settlement": 2, "fx": 1, "cash_mgmt": 1}

# 敞口估算系数（占归属合同额的区间）。全部标注为「估算」，依据文本随行。
EXPOSURE: dict[str, tuple[float, float, str]] = {
    "guarantee":    (0.08, 0.15, "投标/履约/预付款保函，EPC 前置条件；按合同额 8–15% 估"),
    "ma_project":   (0.30, 0.55, "项目贷/银团/出口信贷，长周期 EPC 的主要资金缺口"),
    "trade_finance": (0.15, 0.30, "设备与材料采购的信用证/福费廷/买方信贷"),
    "settlement":   (1.00, 1.00, "全周期结算流量，按合同额 100% 计（流量口径，非余额）"),
    "fx":           (0.50, 0.80, "美元计价、人民币/第三国货币成本 → 远期结售汇覆盖比例"),
    "cash_mgmt":    (0.00, 0.00, "多国账户与资金归集，按项目数定性，不折金额"),
}

# ---------------------------------------------------------------- 板块归类（标题关键词 → 板块）
# 分层匹配（classify_sector）：
#   tier 0  运维服务：服务性质词（运维/O&M/维保…）——「电站长期运维 O&M」归运维而非电力；
#   tier 1  板块专名（清单内顺序即同长平手时的优先序：特异板块在前，海洋油气先于油气化工、
#           新能源先于电力），层内最长关键词优先；
#   tier 2  泛施工词（安装/施工/总承包/epc…）——只在前两层无命中时兜底，
#           防「炼化一体化…总承包」被泛词压过专名。
# 关键词覆盖中英双语；匹配用「包含」语义（大小写不敏感）。
TIER0_SECTORS: dict[str, tuple[str, ...]] = {
    "运维服务": ("运维", "运营维护", "检修", "维保", "o&m", "maintenance",
                 "operation and maintenance"),
}
TIER1_SECTORS: list[tuple[str, tuple[str, ...]]] = [
    ("海洋油气EPC", ("海上钻井平台", "海上平台", "海洋工程", "offshore platform", "offshore rig")),
    ("新能源EPC",   ("光伏", "风电", "太阳能", "储能电站", "solar", "wind power", "wind farm")),
    ("轨交装备",    ("地铁", "轻轨", "铁路", "机车", "动车", "轨交", "metro", "railway",
                     "rolling stock", "locomotive")),
    ("油气化工EPC", ("炼化", "炼油", "石化", "化工", "油气田", "输气管道", "输油管道",
                     "refinery", "petrochemical", "pipeline")),
    ("电力EPC",     ("电站", "电厂", "输电", "变电", "电网", "电力", "燃机",
                     "power plant", "substation", "transmission", "grid")),
    ("水务EPC",     ("海水淡化", "水厂", "供水", "污水", "净水", "水务",
                     "water treatment", "desalination", "water supply")),
    ("交通基建",    ("公路", "大桥", "桥梁", "港口", "码头", "机场", "道路",
                     "road", "bridge", "port", "airport", "highway")),
    ("油服钻井",    ("钻井", "油服", "测井", "固井", "drilling", "oil service", "workover")),
    ("房建",        ("房建", "住宅", "保障房", "写字楼", "楼", "building", "housing", "tower")),
]
TIER2_SECTORS: list[tuple[str, tuple[str, ...]]] = [
    ("安装施工",    ("安装", "施工", "总承包", "安装工程", "installation", "construction", "epc")),
]

# 供外部查看的完整清单（tier 0 → 1 → 2 拼接）
SECTOR_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    *[(s, k) for s, k in TIER0_SECTORS.items()],
    *TIER1_SECTORS,
    *TIER2_SECTORS,
]

# EPC/施工/装备类板块：保函前置需求的触发集合（与老脚本 epc_like 口径一致，含房建）
EPC_LIKE_SECTORS = ("电力EPC", "新能源EPC", "水务EPC", "油气化工EPC", "海洋油气EPC",
                    "房建", "交通基建", "轨交装备", "油服钻井", "安装施工")

_TIERED: list[tuple[int, str, tuple[str, ...]]] = [
    *[(0, s, k) for s, k in TIER0_SECTORS.items()],
    *[(1, s, k) for s, k in TIER1_SECTORS],
    *[(2, s, k) for s, k in TIER2_SECTORS],
]


def classify_sector(title: str) -> str:
    """标题文本 → 业务板块。确定性分层匹配，非模型（可解释、可复算）。

    优先级：tier 0 运维词 > tier 1 板块专名（层内最长关键词优先、同长按清单序）>
    tier 2 泛施工词兜底。未命中返回空串（未分类）。
    """
    t = str(title).casefold()
    best = (9, 0, 99, "")   # (tier, -kwlen, list_idx, sector)
    for idx, (tier, sector, keywords) in enumerate(_TIERED):
        for kw in keywords:
            if kw.casefold() in t:
                cand = (tier, -len(kw), idx, sector)
                if cand[:3] < best[:3]:
                    best = cand
    return best[3] if best[3] else ""


def sector_rule(sector: str) -> dict[str, int]:
    """板块 → 产品线强度。未命中规则的板块用兜底（结算为主）。"""
    if not sector:
        return dict(SECTOR_RULES_DEFAULT)
    for key, rule in SECTOR_RULES.items():
        if key in sector:
            return rule
    return dict(SECTOR_RULES_DEFAULT)


def is_epc_like(sector: str) -> bool:
    """板块是否触发保函前置需求。"""
    return any(k in sector for k in EPC_LIKE_SECTORS)
