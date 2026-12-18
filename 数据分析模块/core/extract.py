# -*- coding: utf-8 -*-
"""Text-level extraction shared by every live collector.

Everything here is deterministic and inspectable: given the same title it always
returns the same class, country and stage, and it always returns the matched
phrase so the UI can show *why*. No model call sits in this path, because a
credit-file fact has to be reproducible by a reviewer who does not have the model.
"""
from __future__ import annotations

import re
from typing import Any

from .normalize import clean_text, parse_amount_usd

# --- 国别 / 地区 -----------------------------------------------------------
COUNTRIES: dict[str, str] = {
    # 中东北非
    "沙特": "沙特阿拉伯", "saudi": "沙特阿拉伯", "阿联酋": "阿联酋", "迪拜": "阿联酋",
    "阿布扎比": "阿联酋", "uae": "阿联酋", "卡塔尔": "卡塔尔", "qatar": "卡塔尔",
    "阿曼": "阿曼", "oman": "阿曼", "科威特": "科威特", "kuwait": "科威特",
    "巴林": "巴林", "bahrain": "巴林", "埃及": "埃及", "egypt": "埃及",
    "摩洛哥": "摩洛哥", "morocco": "摩洛哥", "阿尔及利亚": "阿尔及利亚", "algeria": "阿尔及利亚",
    "突尼斯": "突尼斯", "tunisia": "突尼斯", "利比亚": "利比亚", "libya": "利比亚",
    "苏丹": "苏丹", "sudan": "苏丹", "约旦": "约旦", "jordan": "约旦",
    "黎巴嫩": "黎巴嫩", "lebanon": "黎巴嫩", "伊拉克": "伊拉克", "iraq": "伊拉克",
    "伊朗": "伊朗", "iran": "伊朗", "以色列": "以色列", "israel": "以色列",
    "土耳其": "土耳其", "turkey": "土耳其", "türkiye": "土耳其", "叙利亚": "叙利亚",
    "也门": "也门", "yemen": "也门", "巴勒斯坦": "巴勒斯坦", "吉布提": "吉布提",
    "毛里塔尼亚": "毛里塔尼亚", "索马里": "索马里", "科摩罗": "科摩罗", "塞浦路斯": "塞浦路斯",
    # 亚洲
    "印尼": "印度尼西亚", "印度尼西亚": "印度尼西亚", "indonesia": "印度尼西亚",
    "越南": "越南", "vietnam": "越南", "泰国": "泰国", "thailand": "泰国",
    "马来西亚": "马来西亚", "malaysia": "马来西亚", "新加坡": "新加坡", "singapore": "新加坡",
    "菲律宾": "菲律宾", "philippines": "菲律宾", "缅甸": "缅甸", "柬埔寨": "柬埔寨",
    "老挝": "老挝", "孟加拉": "孟加拉国", "巴基斯坦": "巴基斯坦", "pakistan": "巴基斯坦",
    "印度": "印度", "india": "印度", "斯里兰卡": "斯里兰卡", "尼泊尔": "尼泊尔",
    "哈萨克斯坦": "哈萨克斯坦", "哈萨克": "哈萨克斯坦", "kazakhstan": "哈萨克斯坦",
    "乌兹别克斯坦": "乌兹别克斯坦", "乌兹别克": "乌兹别克斯坦", "uzbekistan": "乌兹别克斯坦",
    "吉尔吉斯": "吉尔吉斯斯坦", "塔吉克": "塔吉克斯坦", "土库曼": "土库曼斯坦",
    "蒙古": "蒙古", "mongolia": "蒙古", "日本": "日本", "japan": "日本",
    "韩国": "韩国", "korea": "韩国", "香港": "中国香港", "澳门": "中国澳门", "台湾": "中国台湾",
    # 欧洲
    "匈牙利": "匈牙利", "hungary": "匈牙利", "波兰": "波兰", "poland": "波兰",
    "塞尔维亚": "塞尔维亚", "serbia": "塞尔维亚", "罗马尼亚": "罗马尼亚", "保加利亚": "保加利亚",
    "希腊": "希腊", "greece": "希腊", "意大利": "意大利", "italy": "意大利",
    "西班牙": "西班牙", "spain": "西班牙", "葡萄牙": "葡萄牙", "法国": "法国",
    "france": "法国", "德国": "德国", "germany": "德国", "荷兰": "荷兰",
    "比利时": "比利时", "英国": "英国", "uk": "英国", "爱尔兰": "爱尔兰",
    "瑞士": "瑞士", "奥地利": "奥地利", "捷克": "捷克", "斯洛伐克": "斯洛伐克",
    "克罗地亚": "克罗地亚", "波黑": "波黑", "北马其顿": "北马其顿", "阿尔巴尼亚": "阿尔巴尼亚",
    "俄罗斯": "俄罗斯", "russia": "俄罗斯", "乌克兰": "乌克兰", "白俄罗斯": "白俄罗斯",
    "立陶宛": "立陶宛", "拉脱维亚": "拉脱维亚", "爱沙尼亚": "爱沙尼亚", "瑞典": "瑞典",
    "挪威": "挪威", "芬兰": "芬兰", "丹麦": "丹麦", "冰岛": "冰岛",
    # 美洲
    "美国": "美国", "usa": "美国", "united states": "美国", "加拿大": "加拿大", "canada": "加拿大",
    "墨西哥": "墨西哥", "mexico": "墨西哥", "巴西": "巴西", "brazil": "巴西",
    "智利": "智利", "chile": "智利", "秘鲁": "秘鲁", "peru": "秘鲁",
    "阿根廷": "阿根廷", "argentina": "阿根廷", "哥伦比亚": "哥伦比亚", "厄瓜多尔": "厄瓜多尔",
    "委内瑞拉": "委内瑞拉", "玻利维亚": "玻利维亚", "乌拉圭": "乌拉圭", "巴拉圭": "巴拉圭",
    "巴拿马": "巴拿马", "古巴": "古巴", "牙买加": "牙买加", "特立尼达": "特立尼达和多巴哥",
    # 非洲
    "南非": "南非", "south africa": "南非", "尼日利亚": "尼日利亚", "nigeria": "尼日利亚",
    "肯尼亚": "肯尼亚", "kenya": "肯尼亚", "埃塞俄比亚": "埃塞俄比亚", "ethiopia": "埃塞俄比亚",
    "坦桑尼亚": "坦桑尼亚", "乌干达": "乌干达", "卢旺达": "卢旺达", "加纳": "加纳",
    "科特迪瓦": "科特迪瓦", "塞内加尔": "塞内加尔", "喀麦隆": "喀麦隆", "刚果": "刚果（金）",
    "赞比亚": "赞比亚", "津巴布韦": "津巴布韦", "莫桑比克": "莫桑比克", "安哥拉": "安哥拉",
    "纳米比亚": "纳米比亚", "博茨瓦纳": "博茨瓦纳", "马达加斯加": "马达加斯加", "马里": "马里",
    "几内亚": "几内亚", "布基纳法索": "布基纳法索", "贝宁": "贝宁", "多哥": "多哥",
    "加蓬": "加蓬", "赤道几内亚": "赤道几内亚", "毛里求斯": "毛里求斯", "塞舌尔": "塞舌尔",
    # 大洋洲
    "澳大利亚": "澳大利亚", "australia": "澳大利亚", "新西兰": "新西兰", "new zealand": "新西兰",
    "巴布亚新几内亚": "巴布亚新几内亚", "斐济": "斐济",
}

REGIONS: dict[str, list[str]] = {
    "中东": ["中东", "海湾", "gcc", "gulf", "中东北非", "mena"],
    "非洲": ["非洲", "africa"],
    "东南亚": ["东南亚", "asean", "东盟", "southeast asia"],
    "中亚": ["中亚", "central asia"],
    "欧洲": ["欧洲", "europe", "欧盟", "eu "],
    "拉美": ["拉美", "南美", "latin america", "latam"],
    "北美": ["北美", "north america"],
    "大洋洲": ["大洋洲", "oceania"],
    "南亚": ["南亚", "south asia"],
}

OVERSEAS_HINT = re.compile(
    r"海外|境外|出海|国际化|全球|一带一路|海外业务|国外|跨国|foreign|overseas|"
    r"international|global|abroad",
    re.I,
)

# --- 动作分类 --------------------------------------------------------------
# 噪声闸门：这些是公告的"文书类型"或"证券事务"，不是出海动作，先排除再看动作词
NOISE = re.compile(
    # 证券事务与合规文书
    r"投资者关系|投资者活动|调研|评级报告|跟踪评级|信用评级|澄清|传闻|说明会|业绩说明|"
    r"股东大会|董事会决议|监事会|分红|权益分派|利润分配|回购|减持|增持|质押|解押|"
    r"募集资金|募集说明书|保荐|持续督导|独立董事|会计师事务所|审计报告|更正|补充公告|"
    r"股票交易异常|风险提示|停牌|复牌|限售|激励|员工持股|"
    # 中介机构文书（本次新增：此前把"重组核查意见/评估报告"误判为并购）
    r"核查意见|评估报告|法律意见书|独立财务顾问|专项核查|监管指引|管理办法|"
    r"不构成|拟置出|业绩异常|股票异常交易|上市公告书|招股说明|受托管理|"
    # 境外证券事务流水（H 股每日披露，无情报价值）
    r"翌日披露|稳定价格|超额配股权|换股|转股|回售|更名公告|持股比例变动|"
    r"权益变动|董事名单|公司秘书|月报表|翌日|暂停办理股份过户|"
    # 债券存续期事务（付息/兑付/摘牌）：是债务管理流水，不是新增融资
    r"付息|兑付|摘牌|本息|票面利率|债券受托|"
    # 股东层面的司法与监管流水（本次新增：曾把控股股东股份冻结、问询函回复当作主体风险）
    r"股份冻结|司法冻结|解除冻结|冻结事项进展|问询函|监管措施|整改情况|五年被证券监管|"
    # 只有披露渠道、没有业务内容的标题（"XX公司海外监管公告"整条就是渠道标签）
    r"海外监管公告$|海外監管公告$")

ACTIONS: list[tuple[str, str, re.Pattern[str]]] = [
    ("award", "中标/授标", re.compile(
        r"中标|中选|预中标|第一中标候选人|中标通知|中标候选|中标结果|成交结果|成交公告|"
        r"成交确认|获授合同|授标")),
    ("contract", "签约/合同", re.compile(
        r"签署|签订|签约|框架协议|总承包|EPC|承包合同|供货合同|采购合同|订单|中标合同")),
    ("invest", "设立/投资", re.compile(
        r"设立|新设|注册成立|增资|出资|对外投资|境外投资|投资建设|新设子|扩产|扩建|购买土地|购置土地")),
    ("ma", "并购/交割", re.compile(
        r"收购|并购|股权收购|交割|私有化|要约收购|资产重组|合并|股权投资|增资扩股")),
    ("build", "开工/建设", re.compile(
        r"开工|动工|奠基|建设|施工|安装|调试|试运行|封顶|主体工程")),
    ("operate", "投产/运营", re.compile(
        r"投产|运营|并网|竣工|验收|达产|开业|下线|交付|投入运行|正式生产|投入使用|发电")),
    ("finance", "融资/资本", re.compile(
        r"定增|定向增发|可转债|配股|发债|债券|银团|银行贷款|项目融资|中期票据|ABS|REITs|H股|境外上市")),
    ("patent", "知识产权", re.compile(
        r"专利|知识产权|商标|认证|注册批件|许可|license|批准文号|CE认证|UL认证")),
    ("risk", "司法/合规风险", re.compile(
        r"诉讼|仲裁|被执行|失信|冻结|处罚|监管问询|监管措施|监管函|警示函|立案调查|监管处罚|"
        r"问询|破产|重整|计提|查封|败诉|立案|警示")),
]

# 动作词的可信度门槛：太泛的动词必须有国别/金额/出海词陪跑
WEAK_ONLY = {"contract", "invest", "build", "operate"}

# 动作 → 出海阶段
ACTION_STAGE = {
    "award": "S2", "contract": "S2", "invest": "S1", "ma": "S5",
    "build": "S3", "operate": "S4", "finance": "S1", "patent": "S1", "risk": "S2",
}

STAGE_OF_ACTION_LABEL = {
    "award": "订单/签约", "contract": "订单/签约", "invest": "准入/筹备", "ma": "扩张/并购",
    "build": "建设/交付", "operate": "运营/投产", "finance": "准入/筹备",
    "patent": "准入/筹备", "risk": "风险事件",
}


def find_countries(text: str) -> list[str]:
    """Return canonical country names mentioned in the text.

    Longest key first with span consumption, so 印度尼西亚 is not同时 counted as
    印度, and 内蒙古 does not produce 蒙古.
    """
    s = clean_text(text)
    if not s:
        return []
    low = s.lower()
    taken: list[tuple[int, int]] = []
    out: list[str] = []
    for key in sorted(COUNTRIES, key=len, reverse=True):
        k = key.lower()
        start = 0
        while True:
            idx = low.find(k, start)
            if idx < 0:
                break
            start = idx + len(k)
            end = idx + len(k)
            if any(a <= idx < b or a < end <= b for a, b in taken):
                continue
            # 误命中守卫：内蒙古 → 蒙古
            if key == "蒙古" and idx > 0 and low[idx - 1] == "内":
                continue
            if key == "印度" and low[idx:idx + 4].startswith("印度尼"):
                continue
            taken.append((idx, end))
            canon = COUNTRIES[key]
            if canon not in out:
                out.append(canon)
    return out


def find_region(text: str) -> str:
    s = clean_text(text).lower()
    for region, keys in REGIONS.items():
        if any(k in s for k in keys):
            return region
    return ""


def is_noise(title: str) -> bool:
    return bool(NOISE.search(clean_text(title)))


def classify(title: str) -> list[dict[str, Any]]:
    """Return every action class matched in the title, most specific first."""
    s = clean_text(title)
    out = []
    for code, label, pattern in ACTIONS:
        m = pattern.search(s)
        if m:
            out.append({"action": code, "action_label": label, "matched": m.group(0)})
    return out


STRONG_OVERSEAS = re.compile(r"海外|境外|出海|一带一路|overseas|foreign|abroad", re.I)


def is_overseas(title: str, extra: str = "") -> bool:
    text = clean_text(title) + " " + clean_text(extra)
    if STRONG_OVERSEAS.search(text):
        return True
    return bool(find_countries(text))


def amount_of(text: str) -> tuple[float | None, float | None, str]:
    low, high, cur = parse_amount_usd(text)
    return low, high, cur or ""


def title_signature(title: str) -> str:
    """Strip boilerplate so near-duplicate titles collapse."""
    s = clean_text(title)
    s = re.sub(r"^.*?[：:]", "", s)
    s = re.sub(r"（[^）]*）|\([^)]*\)", "", s)
    s = re.sub(r"关于|公告|的|提示性|自愿性|补充|更正|英文版|修订版", "", s)
    return re.sub(r"\s+", "", s)


SECTOR_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("电力能源", re.compile(r"电力|电站|光伏|风电|储能|输变电|电网|发电|新能源|氢能|核电|燃气")),
    ("交通基建", re.compile(r"公路|铁路|地铁|轨道|桥梁|隧道|道路|机场|港口|码头|航道|枢纽")),
    ("房建市政", re.compile(r"房建|建筑|幕墙|市政|住宅|医院|学校|体育场|场馆|综合体|装修")),
    ("水务环保", re.compile(r"水务|污水|供水|水处理|海水淡化|垃圾|固废|环保|管网|泵站")),
    ("油气化工", re.compile(r"石油|油气|天然气|炼化|化工|化肥|管道|LNG|甲醇|乙烯")),
    ("矿业资源", re.compile(r"矿|铜|锂|钴|镍|黄金|金矿|铝土|氧化铝|电解铝|稀土|资源开发|选矿|冶炼")),
    ("制造装备", re.compile(r"设备|装备|机械|重工|压缩机|电机|变压器|锅炉|制冷|工程机械")),
    ("汽车产业链", re.compile(r"汽车|整车|零部件|轮胎|客车|商用车|新能源车|充电桩")),
    ("数字通信", re.compile(r"数据|通信|5G|光缆|网络|信息化|软件|云|IDC|数据中心|智能")),
    ("医药医疗", re.compile(r"医药|药品|医疗|生物|疫苗|器械|原料药|制剂|CXO")),
    ("消费贸易", re.compile(r"食品|饮料|零售|商贸|贸易|纺织|服装|家居|陶瓷|家电")),
]


def sector_of(text: str) -> str:
    s = clean_text(text)
    for name, pat in SECTOR_RULES:
        if pat.search(s):
            return name
    return "综合"