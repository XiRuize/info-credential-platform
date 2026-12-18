# -*- coding: utf-8 -*-
"""Source registry with an explicit L1-L4 reliability grade.

Why a grade and not a single "confidence" number
------------------------------------------------
The bank's credit file needs to know *what kind of thing* a fact is, not just
how sure we are. A 中标 announcement is a first-party disclosure with legal
liability attached; a search-engine hit is a lead. Mixing them into one score
destroys the audit trail, so every dataset, signal and evidence row carries the
grade of the source it came from.

L1  一手法定披露 / 官方 API
    交易所公告、多边机构招标 API、招投标门户原件。有披露义务或官方发布主体，
    可回原件逐字复核。
L2  官方转载 / 官方登记镜像 / 结构化官方库
    官方门户的镜像转载、法院公告、破产重整公告、部委名录的转载版本。
    内容权威但可能滞后或被截断，须标注"待核原件"。
L3  商业数据库 / 行业协会 / 媒体整理
    企查查天眼查类、商会台账、研究报告整理。字段齐全但口径不透明，仅作线索与补全。
L4  搜索引擎发现 / 社媒 / 未核验线索
    只用于"发现"，进入候选池，不直接生成结论；必须回落到 L1/L2 才能升级。

The status field records what the crawler actually saw, so a blocked source is
visible in the product instead of silently missing.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import CACHE_DIR

GRADE_LABEL = {
    "L1": "L1 一手法定披露/官方API",
    "L2": "L2 官方转载/登记镜像",
    "L3": "L3 商业库/协会/媒体",
    "L4": "L4 搜索发现/未核验线索",
}
GRADE_SCORE = {"L1": 100, "L2": 78, "L3": 55, "L4": 30}


@dataclass
class Source:
    source_id: str
    name: str
    cls: str                 # announcement / tender / mdb / registry / judicial / patent / job / master / wealth / channel
    grade: str               # L1..L4
    grade_reason: str
    access: str              # api / html / bulk / manual / blocked
    endpoint: str
    status: str = "unknown"  # live / degraded / blocked / manual / bulk
    status_detail: str = ""
    freq: str = "daily"
    license: str = "公开可访问页面，控频采集，不绕过验证码"
    note: str = ""
    probe_http: int = 0
    probe_ms: int = 0
    probe_at: str = ""
    rows_seen: int = 0

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["grade_label"] = GRADE_LABEL.get(self.grade, self.grade)
        d["grade_score"] = GRADE_SCORE.get(self.grade, 0)
        return d


def _s(**kw: Any) -> Source:
    return Source(**kw)


SOURCES: list[Source] = [
    # ---------------- 一手法定披露 ----------------
    _s(source_id="cninfo_ann", name="巨潮资讯·上市公司公告（沪深）", cls="announcement", grade="L1",
       grade_reason="交易所指定信息披露平台，公告具法定披露义务，可回 PDF 原件逐字复核",
       access="api", endpoint="http://www.cninfo.com.cn/new/hisAnnouncement/query", freq="daily",
       note="标题检索 + 全量标题流双通道；分页上限 30 条/页"),
    _s(source_id="cninfo_hke", name="巨潮资讯·港股公告", cls="announcement", grade="L1",
       grade_reason="港股法定披露文件的集中转载，原件为港交所披露易",
       access="api", endpoint="http://www.cninfo.com.cn/new/hisAnnouncement/query?column=hke", freq="daily",
       note="覆盖中资港股与红筹，用于补充 A 股看不到的境外主体动作"),
    _s(source_id="szse_ann", name="深圳证券交易所·公告检索", cls="announcement", grade="L1",
       grade_reason="交易所自有接口，可作为巨潮通道的交叉校验源",
       access="api", endpoint="https://www.szse.cn/api/disc/announcement/annList", freq="daily",
       note="仅深市；用于抽样比对巨潮覆盖率"),
    _s(source_id="sse_ann", name="上海证券交易所·公告检索", cls="announcement", grade="L1",
       grade_reason="交易所自有接口", access="api",
       endpoint="http://query.sse.com.cn/security/stock/queryCompanyBulletinNew.do", freq="daily",
       note="接口参数随前端改版，当前仅作可用性探针，不作主通道"),
    _s(source_id="worldbank_proc", name="世界银行·采购公告 API", cls="mdb", grade="L1",
       grade_reason="多边机构官方 REST API，字段结构化、含投标截止日",
       access="api", endpoint="https://search.worldbank.org/api/v2/procnotices", freq="daily"),
    _s(source_id="eu_ted", name="欧盟公共采购公告（TED API）", cls="mdb", grade="L1",
       grade_reason="欧盟官方结构化检索 API，无需密钥，字段含截标日/买方国别/CPV/预算金额",
       access="api", endpoint="https://api.ted.europa.eu/v3/notices/search", freq="daily",
       note="按 CPV 定向（工程建设/电气/机械/水务/油气/运输/软件/咨询），只保留未截标公告"),
    _s(source_id="gulf_portals", name="中东北非 26 国招标门户（含主权基金通道）", cls="tender", grade="L2",
       grade_reason="官方门户原件为主，但台账中部分行为聚合站/镜像转引，逐行标注置信度",
       access="bulk", endpoint="01_原始信源/门户抓取 + 03_交付物 台账", freq="daily",
       note="沙特 Etimad 为登录墙，故该国多数行为镜像转引，置信度记「中」"),
    # ---------------- 官方登记 / 法院 ----------------
    _s(source_id="pccz", name="全国企业破产重整案件信息网", cls="judicial", grade="L2",
       grade_reason="最高人民法院主办，公告权威；检索接口未全部开放，按关键词列表页取数",
       access="html", endpoint="https://pccz.court.gov.cn/pcajxxw/index/xxwsy", freq="weekly"),
    _s(source_id="zxgk", name="中国执行信息公开网（被执行人/失信）", cls="judicial", grade="L2",
       grade_reason="最高法官方库；查询强制图形验证码", access="blocked",
       endpoint="http://zxgk.court.gov.cn/zhzxgk/", status="blocked",
       status_detail="查询表单提交携带 checkyzm 验证码校验；合规要求不绕过，改为人工/授权通道",
       note="产品上以「公告披露的被执行/失信事项」作代理指标，并标注 proxy=1"),
    _s(source_id="creditchina", name="信用中国（行政处罚/失信）", cls="judicial", grade="L2",
       grade_reason="国家公共信用信息中心官方库", access="blocked",
       endpoint="https://www.creditchina.gov.cn/", status="blocked",
       status_detail="前置 WAF 返回 412，需浏览器指纹与 Cookie 会话"),
    _s(source_id="gsxt", name="国家企业信用信息公示系统（工商）", cls="registry", grade="L2",
       grade_reason="市场监管总局官方工商登记库，最权威的股东/注册资本/分支机构来源",
       access="blocked", endpoint="http://www.gsxt.gov.cn/", status="blocked",
       status_detail="返回 521，Cloudflare 类挑战；需人工会话或采购接口",
       note="境外子公司的工商信息改为「公告披露的设立/增资 + 台账业主名称」双源派生，标注 L2 派生"),
    _s(source_id="customs_credit", name="中国海关企业进出口信用信息公示平台", cls="registry", grade="L2",
       grade_reason="海关总署官方，含海关注册编码、信用等级、注册国别，对跨境结算极有价值",
       access="blocked", endpoint="http://credit.customs.gov.cn/", status="blocked",
       status_detail="412 前置校验，需带 Cookie 的浏览器会话"),
    _s(source_id="mofcom_odi", name="商务部·境外投资企业(机构)名录", cls="registry", grade="L1",
       grade_reason="对外投资备案的官方名录，是境外主体的权威底册", access="blocked",
       endpoint="https://femhzs.mofcom.gov.cn/fecpmvc/pages/fem/CorpJWList.html", status="blocked",
       status_detail="域名 TLS 握手失败（旧版 TLS 套件），需降级代理或采购"),
    # ---------------- 知识产权 ----------------
    _s(source_id="cninfo_patent", name="上市公司公告·专利证书/海外专利", cls="patent", grade="L1",
       grade_reason="源自 L1 公告标题，属一手披露", access="derived",
       endpoint="cninfo_ann 派生", freq="daily"),
    _s(source_id="wipo_patscope", name="WIPO PATENTSCOPE", cls="patent", grade="L1",
       grade_reason="WIPO 官方 PCT 检索库，可判海外布局国别", access="html",
       endpoint="https://patentscope.wipo.int/search/en/search.jsf", freq="weekly",
       note="检索结果为 JSF 表单会话，仅作抽样核验，未纳入批量入库"),
    # ---------------- 招聘 ----------------
    _s(source_id="job_51job", name="前程无忧（51job）", cls="job", grade="L4",
       grade_reason="商业招聘平台，岗位可被撤回或改写，只作线索", access="blocked",
       endpoint="https://we.51job.com/api/job/search-pc", status="blocked",
       status_detail="阿里云 WAF：返回 _waf_ 挑战页，需 JS 执行"),
    _s(source_id="job_zhipin", name="BOSS 直聘", cls="job", grade="L4",
       grade_reason="商业招聘平台，仅作线索", access="blocked",
       endpoint="https://www.zhipin.com/wapi/zpgeek/search/joblist.json", status="blocked",
       status_detail="返回 code=37「您的环境存在异常」，风控拦截"),
    _s(source_id="job_bing", name="Bing 检索·海外岗位发现", cls="job", grade="L4",
       grade_reason="搜索引擎结果页，仅用于发现岗位存在，须回原站核验",
       access="html", endpoint="https://cn.bing.com/search", freq="weekly",
       note="以 site: 限定招聘站与雇主官网，命中即登记为公司级线索，不当作已录用证据"),
    # ---------------- 派生 / 购买 ----------------
    _s(source_id="a_share_master", name="A 股公司主数据（6193 家）", cls="master", grade="L3",
       grade_reason="公开整理的主数据（代码/简称/行业/邮箱），字段口径为二次整理",
       access="bulk", endpoint="出海企业邮箱台账/全量池_A股公司邮箱_20261208.xlsx", freq="monthly"),
    _s(source_id="wealth_map", name="全球富豪 Mapping（2000-2025）", cls="wealth", grade="L3",
       grade_reason="Forbes/Hurun 等榜单的研究整理，非一手", access="bulk",
       endpoint="全球富豪mapping研究/01_交付物", freq="quarterly"),
    _s(source_id="chamber_ledger", name="商会/贸促会邮箱台账", cls="channel", grade="L3",
       grade_reason="协会公开信息整理，联系人可能变动", access="bulk",
       endpoint="商会邮箱台账/商会邮箱台账.xlsx", freq="monthly"),
_s(source_id="bing_discovery", name="Bing 检索·出海事件发现", cls="discovery", grade="L4",
       grade_reason="搜索引擎，用于补齐公告盲区（未上市企业、境外媒体、地方国资）",
       access="html", endpoint="https://cn.bing.com/search", freq="weekly",
       note="发现结果一律进入候选池，需人工或二级抓取升级"),
    # ---------------- 采集管道（数据获取模块.pipeline）在用 -------------------------
    _s(source_id="f10_org", name="东方财富 F10·公司概况（工商级字段）", cls="master", grade="L3",
       grade_reason="聚合平台转引上市公司年报/公告，字段齐全但口径为二次整理，须回年报核对",
       access="api", endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
       freq="weekly", note="dataset ds_f10_org；按证券代码逐家查询，已抓代码断点续跑"),
    _s(source_id="f10_holders", name="东方财富 F10·十大股东", cls="master", grade="L3",
       grade_reason="转引定期报告，股东代码可做实体关系边；同名/代持需人工判断",
       access="api", endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
       freq="weekly", note="dataset ds_f10_holders；每主体只取最新一期"),
    _s(source_id="f10_region", name="东方财富 F10·主营构成（按地区）", cls="master", grade="L3",
       grade_reason="转引定期报告的分地区收入，是「出海进度」的量化刻度，非审计口径",
       access="api", endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
       freq="weekly", note="dataset ds_f10_region；MAINOP_TYPE=3，最近 3 个报告期"),
    _s(source_id="gleif_lei", name="GLEIF 法人识别编码（LEI）", cls="registry", grade="L1",
       grade_reason="全球法人识别编码基金会官方登记库，CC0；registered_as 即统一社会信用代码",
       access="api", endpoint="https://api.gleif.org/api/v1/lei-records", freq="monthly",
       note="dataset ds_gleif_lei_ashare；数据扩展智能体 A 交付，B 侧接管入库"),
    _s(source_id="cninfo_doc", name="巨潮公告正文（PDF 原件）", cls="announcement", grade="L1",
       grade_reason="交易所披露原件的 PDF，可逐字复核；正文抽取用于补国别/金额/对手方",
       access="api", endpoint="http://static.cninfo.com.cn/", freq="daily",
       note="dataset ds_cninfo_doc；消费 ds_cninfo_ann 标题流，按类目下载 PDF 并抽正文"),
]

# ---- 2026-12-17 链路批次：A 交付的官方公开数据（bulk 快照；B 只校验 + 入库，不抓取） ----
_CHAIN_SOURCES = [
    ("portwatch_ports", "IMF PortWatch·全球港口主数据", "IMF PortWatch",
     "https://portwatch.imf.org/", "ds_imf_portwatch_ports"),
    ("portwatch_chokepoints", "IMF PortWatch·海上卡口日度通行", "IMF PortWatch",
     "https://portwatch.imf.org/", "ds_imf_portwatch_chokepoints"),
    ("sse_freight_index", "上海航运交易所·SCFI/CCFI 分航线运价", "上海航运交易所",
     "https://www.sse.net.cn/", "ds_sse_freight_index"),
    ("chinamoney_funding_cost", "中国货币网·SHIBOR + LPR", "中国外汇交易中心",
     "https://www.chinamoney.com.cn/", "ds_chinamoney_funding_cost"),
    ("safe_cny_parity", "国家外汇管理局·人民币汇率中间价", "国家外汇管理局",
     "https://www.safe.gov.cn/safe/rmbhlzjj/index.html", "ds_safe_cny_parity"),
    ("nyfed_usd_rates", "纽约联储·SOFR / EFFR", "FRB New York",
     "https://markets.newyorkfed.org/api/rates/", "ds_nyfed_usd_rates"),
    ("wb_commodity_prices", "世界银行 Pink Sheet·大宗商品月度价格", "World Bank",
     "https://www.worldbank.org/en/research/commodity-markets", "ds_wb_commodity_prices"),
    ("commodity_param_map", "大宗商品口径映射表", "compass A（人工整理）",
     "analyst-curated", "ds_commodity_param_map"),
    ("un_comtrade_commodity_flows", "UN Comtrade·主要大宗商品贸易流", "UN Comtrade",
     "https://comtradeapi.un.org/", "ds_un_comtrade_commodity_flows"),
    ("wb_lpi", "世界银行·物流绩效指数 LPI", "World Bank",
     "https://lpi.worldbank.org/", "ds_wb_lpi"),
    ("policy_registry", "政策与合规条文库", "财政部/商务部/税务总局等",
     "http://gss.mof.gov.cn/gzdt/zhengcefabu/", "ds_policy_registry"),
    ("policy_state_machine", "政策合规状态机", "compass A（人工建模）",
     "analyst-curated", "ds_policy_state_machine"),
]
for _sid, _nm, _pub, _url, _ds in _CHAIN_SOURCES:
    SOURCES.append(_s(
        source_id=_sid, name=_nm, cls="chain", grade="L1",
        grade_reason=f"{_pub} 公开数据；数据扩展智能体 A 以 bulk 快照交付，落盘带 originals 与 manifest，可复算",
        access="bulk", endpoint=_url, freq="monthly", status="bulk",
        note=f"dataset {_ds}；intake.scan() 校验交付一致性（integrated/changed/unregistered/invalid）",
    ))

# ---- 2026-12-18 公司风险/出海信号批次：A 交付的公告信号与法院公告（bulk 快照；B 只校验 + 入库） ----
# (source_id, 名称, cls, grade, grade_reason, endpoint, dataset_id)
_SIGNAL_SOURCES = [
    ("cninfo_ip_signals", "巨潮资讯·A股知识产权公告信号（标题检索）", "announcement", "L1",
     "交易所指定披露平台的公告标题检索；标题口径为弱信号，须回 PDF 正文核对",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=", "ds_cninfo_ip_signals"),
    ("cninfo_legal_risk", "巨潮资讯·A股司法与监管风险公告信号（标题检索）", "announcement", "L1",
     "交易所指定披露平台的公告标题检索；标题口径不等于判决结果，归属需读正文",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=", "ds_cninfo_legal_risk"),
    ("cninfo_overseas_signals", "巨潮资讯·A股出海动作公告信号（标题检索）", "announcement", "L1",
     "交易所指定披露平台的公告标题检索；多关键词命中合并，进展公告会重复计数",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=", "ds_cninfo_overseas_signals"),
    ("pccz_bankruptcy", "全国企业破产重整案件信息网·A股破产/重整公告检索", "judicial", "L2",
     "最高人民法院主办的破产重整公告库；按证券简称标题检索，同名/关联/债权提及需用 likely_issuer 过滤",
     "https://pccz.court.gov.cn/pcajxxw/pcgg/ggdh?lx=0", "ds_pccz_bankruptcy"),
    ("rmfysszc_auction", "人民法院诉讼资产网·A股司法拍卖公告检索", "judicial", "L2",
     "最高人民法院诉讼资产网；按证券简称标题检索口径，命中不等于发行主体被强制执行",
     "https://www.rmfysszc.gov.cn/", "ds_rmfysszc_auction"),
    ("csrc_penalties", "中国证监会·行政处罚决定书（官方列表）", "judicial", "L1",
     "证监会官网行政处罚栏目官方 JSON 列表；仅摘要与文号，罚款金额需回正文；按公司全称精确子串归属 A 股主体",
     "http://www.csrc.gov.cn/csrc/c101928/common_list.shtml", "ds_csrc_penalties"),
    ("sse_regulatory", "上海证券交易所·监管信息公开（监管措施/纪律处分）", "judicial", "L1",
     "上交所官方监管信息公开接口；仅沪市，深交所/北交所未打通；涉及对象须看 subject_type",
     "https://www.sse.com.cn/disclosure/credibility/supervision/measures/", "ds_sse_regulatory"),
]
for _sid, _nm, _cls, _grade, _why, _url, _ds in _SIGNAL_SOURCES:
    SOURCES.append(_s(
        source_id=_sid, name=_nm, cls=_cls, grade=_grade, grade_reason=_why,
        access="bulk", endpoint=_url, freq="monthly", status="bulk",
        note=f"dataset {_ds}；A 交付 bulk 快照；intake.scan() 校验交付一致性（integrated/changed/unregistered/invalid）",
    ))

BY_ID = {s.source_id: s for s in SOURCES}
PROBE_CACHE = CACHE_DIR / "source_probe.json"

# 首页能打开、但真正要用的检索接口被风控/质量不达标的源：探针 200 也不改判 live
HOMEPAGE_ONLY_OK = {
    "job_51job", "job_zhipin", "job_bing", "bing_discovery",
    "wipo_patscope",   # 首页 200，但 PATENTSCOPE 是 JSF 会话 + 结果页需会话令牌
}


def as_list() -> list[dict[str, Any]]:
    return [s.as_dict() for s in SOURCES]


def get(source_id: str) -> Source:
    return BY_ID[source_id]


def grade_of(source_id: str) -> str:
    s = BY_ID.get(source_id)
    return s.grade if s else "L4"


def grade_label(source_id: str) -> str:
    s = BY_ID.get(source_id)
    return GRADE_LABEL.get(s.grade, "L4 未分级") if s else "L4 未分级"


def load_probe() -> dict[str, Any]:
    if PROBE_CACHE.exists():
        try:
            return json.loads(PROBE_CACHE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_probe(data: dict[str, Any]) -> None:
    PROBE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    PROBE_CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def apply_probe(results: dict[str, Any]) -> None:
    """Fold a probe run into the in-memory registry (status/HTTP/latency).

    首页 200 不等于"可用"。招聘站与搜索引擎的**检索接口**另有风控（WAF 挑战页、
    code=37 环境异常、结果质量不达标），实测已确认不可用。这类源在注册表里标为
    ``degraded`` 并写清原因，避免"探针 200 → 显示 live → 实际采不到数据"的自欺。
    """
    for sid, r in results.items():
        s = BY_ID.get(sid)
        if not s:
            continue
        s.probe_http = int(r.get("status") or 0)
        s.probe_ms = int(r.get("ms") or 0)
        s.probe_at = r.get("at") or ""
        if s.access == "blocked":
            s.status = "blocked"
            if r.get("detail") and not s.status_detail:
                s.status_detail = r["detail"]
            continue
        if sid in HOMEPAGE_ONLY_OK:
            # 首页可达、检索不可用：保留 degraded 与人工实测结论
            s.status = "degraded"
            if s.probe_http != 200:
                s.status_detail = "探针 HTTP %s（首页亦不可达）" % s.probe_http
            continue
        if s.probe_http == 200:
            s.status = "live"
        elif s.probe_http in (0, 404, 405):
            s.status = "degraded"
            s.status_detail = s.status_detail or ("探针失败：%s" % (r.get("detail") or s.probe_http))
        else:
            s.status = "degraded"
            s.status_detail = "探针 HTTP %s" % s.probe_http


def summary() -> dict[str, Any]:
    by_grade: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for s in SOURCES:
        by_grade[s.grade] = by_grade.get(s.grade, 0) + 1
        by_status[s.status] = by_status.get(s.status, 0) + 1
    return {"total": len(SOURCES), "by_grade": by_grade, "by_status": by_status,
            "live": [s.source_id for s in SOURCES if s.status == "live"],
            "blocked": [s.source_id for s in SOURCES if s.status == "blocked"]}


def registry_path() -> Path:
    return CACHE_DIR / "source_registry.json"


def persist() -> None:
    registry_path().parent.mkdir(parents=True, exist_ok=True)
    registry_path().write_text(json.dumps([s.as_dict() for s in SOURCES], ensure_ascii=False, indent=1),
                               encoding="utf-8")