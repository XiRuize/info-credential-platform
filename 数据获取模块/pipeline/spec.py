# -*- coding: utf-8 -*-
"""统一源注册表：一个源 = 一份可调度、可断点、可追责的采集配置。

与 ``数据分析模块.core.registry``（L1–L4 信源分级，面向产品展示）的分工：
- ``registry`` 回答「这个信源信不信得过」；
- 本文件回答「这个源怎么采、落在哪个 dataset、增量键是什么、谁负责入库」。

两处都必须有同一个 ``source_id``，缺一不可；新增源时先在这里登记，再去 registry 补分级。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from 数据分析模块.core.config import PLATFORM_DIR

RAW = PLATFORM_DIR / "raw"
CACHE = PLATFORM_DIR / "cache"
STATE_DIR = CACHE / "state"
LOCK_DIR = CACHE / ".locks"
LOG_DIR = CACHE / "logs"


@dataclass(frozen=True)
class SourceSpec:
    source_id: str
    dataset_id: str
    name: str
    publisher: str
    kind: str                 # company / relation / revenue / announcement / market
    grade: str                # L1..L4，与 数据分析模块.core.registry 一致
    access: str               # api / bulk / manual / derived
    integration_mode: str     # api / bulk / manual / derived / legacy
    confidence: str
    endpoint: str
    parser: str               # 解析器名（parsers.PARSERS 的键）
    incremental_key: str      # 增量键：announcementId / secucode / registered_as
    freq: str = "daily"
    auto: bool = True         # run-day 是否默认跑
    legacy: str = ""          # 旧落盘路径（相对 数据存储模块/），仅 adopt 用
    params: dict = field(default_factory=dict)
    notes: str = ""


SOURCES: dict[str, SourceSpec] = {
    "cninfo_ann": SourceSpec(
        source_id="cninfo_ann",
        dataset_id="ds_cninfo_ann",
        name="巨潮资讯·公告全文检索（标题命中）",
        publisher="深圳证券交易所指定披露平台（巨潮资讯）",
        kind="announcement",
        grade="L1",
        access="api",
        integration_mode="api",
        confidence="高（交易所披露）",
        endpoint="http://www.cninfo.com.cn/new/fulltextSearch/full",
        parser="cninfo",
        incremental_key="announcementId",
        freq="daily",
        legacy="raw/cninfo",
        params={
            "keywords": [
                "境外投资", "对外投资", "设立子公司", "境外子公司", "境外上市", "境外机构",
                "中标", "重大合同", "出海", "跨境", "保税",
                "发明专利", "专利授权", "知识产权", "美国专利", "欧洲专利", "国际专利", "商标",
            ],
            "max_pages": 400,
        },
        notes="按关键词 × 日期窗口分页；announcementId 去重；旧落盘为 raw/cninfo/<keyword>.jsonl",
    ),
    "cninfo_doc": SourceSpec(
        source_id="cninfo_doc",
        dataset_id="ds_cninfo_doc",
        name="巨潮公告正文（PDF 抽取：金额 / 国别 / 对手方）",
        publisher="深圳证券交易所指定披露平台（巨潮资讯）",
        kind="announcement_doc",
        grade="L1",
        access="api",
        integration_mode="derived",
        confidence="高（披露原件正文抽取）",
        endpoint="http://static.cninfo.com.cn/",
        parser="cninfo_doc",
        incremental_key="announcementId",
        freq="daily",
        auto=False,     # 依赖 PyMuPDF，且首跑要回填历史公告；装好依赖后可改 True
        params={
            "categories": ["境外投资", "境外融资", "中标合同", "增资扩产"],
            "max_bytes": 20 * 1024 * 1024,
        },
        notes="消费 ds_cninfo_ann 的标题流，按类目下载 PDF 原件并抽正文；"
              "原文落 originals/，抽取文本落 texts/；一条公告一条记录（含条款级字段）",
    ),
    "f10_org": SourceSpec(
        source_id="f10_org",
        dataset_id="ds_f10_org",
        name="东方财富 F10·公司概况（工商级字段）",
        publisher="东方财富（转引上市公司年报/公告）",
        kind="company",
        grade="L3",
        access="api",
        integration_mode="api",
        confidence="中（转引年报）",
        endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
        parser="f10_org",
        incremental_key="secucode",
        freq="weekly",
        legacy="raw/f10_org.jsonl",
        params={"report": "RPT_F10_BASIC_ORGINFO"},
        notes="按证券代码逐家查询；已抓代码从 records.jsonl 读取，天然断点续跑",
    ),
    "f10_holders": SourceSpec(
        source_id="f10_holders",
        dataset_id="ds_f10_holders",
        name="东方财富 F10·十大股东（最新一期）",
        publisher="东方财富（转引上市公司定期报告）",
        kind="relation",
        grade="L3",
        access="api",
        integration_mode="api",
        confidence="中（转引定期报告）",
        endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
        parser="f10_holders",
        incremental_key="secucode",
        freq="weekly",
        legacy="raw/f10_holders.jsonl",
        params={"report": "RPT_F10_EH_HOLDERS"},
        notes="每主体只取 END_DATE 最新一期；股东代码可做实体关系边",
    ),
    "f10_region": SourceSpec(
        source_id="f10_region",
        dataset_id="ds_f10_region",
        name="东方财富 F10·主营构成（按地区，境外收入刻度）",
        publisher="东方财富（转引上市公司定期报告）",
        kind="revenue",
        grade="L3",
        access="api",
        integration_mode="api",
        confidence="中（转引定期报告）",
        endpoint="https://datacenter.eastmoney.com/securities/api/data/v1/get",
        parser="f10_region",
        incremental_key="secucode",
        freq="weekly",
        legacy="raw/f10_region.jsonl",
        params={"report": "RPT_F10_FN_MAINOP", "periods": 3},
        notes="MAINOP_TYPE=3 的分地区收入，取最近 3 个报告期",
    ),
    "gleif_lei": SourceSpec(
        source_id="gleif_lei",
        dataset_id="ds_gleif_lei_ashare",
        name="GLEIF 法人识别编码（LEI）· A 股定向匹配",
        publisher="GLEIF（全球法人识别编码基金会）",
        kind="company",
        grade="L1",
        access="api",
        integration_mode="bulk",
        confidence="高（官方登记库，CC0）",
        endpoint="https://api.gleif.org/api/v1/lei-records",
        parser="gleif_lei",
        incremental_key="registered_as",
        freq="monthly",
        auto=False,   # A 侧交付的 bulk 数据集，B 侧只接管入库，不做每日抓取
        legacy="raw/ds_gleif_lei_ashare/records.jsonl",
        params={"filter_field": "filter[entity.registeredAs]"},
        notes="数据扩展智能体 A 交付；B 侧接管 = 消费其 records.jsonl 并入库，不改其文件",
    ),
}

# ---- 2026-12-17 链路批次（A 交付，bulk 快照）：B 不抓取，只校验 + 入库 -------------
# status 由 intake.scan() 判定（integrated / changed / unregistered / invalid），
# 这些源 auto=False，run-day 不抓，但 run-day 开头会跑一次 intake 扫描并在摘要里报状态。
_INTAKE_CHAIN = [
    ("portwatch_ports", "ds_imf_portwatch_ports",
     "IMF PortWatch·全球港口主数据（2,071 港）", "IMF PortWatch", "高（官方，CC BY 4.0）",
     "https://portwatch.imf.org/"),
    ("portwatch_chokepoints", "ds_imf_portwatch_chokepoints",
     "IMF PortWatch·海上卡口日度通行（28 卡口）", "IMF PortWatch", "高（官方）",
     "https://portwatch.imf.org/"),
    ("sse_freight_index", "ds_sse_freight_index",
     "上海航运交易所·SCFI/CCFI 分航线运价（周度快照）", "上海航运交易所", "高（官方指数）",
     "https://www.sse.net.cn/"),
    ("chinamoney_funding_cost", "ds_chinamoney_funding_cost",
     "中国货币网·SHIBOR（8 期限）+ LPR（1Y/5Y）", "中国外汇交易中心", "高（官方）",
     "https://www.chinamoney.com.cn/"),
    ("safe_cny_parity", "ds_safe_cny_parity",
     "国家外汇管理局·人民币汇率中间价（25 币种，日频）", "国家外汇管理局", "高（官方）",
     "https://www.safe.gov.cn/safe/rmbhlzjj/index.html"),
    ("nyfed_usd_rates", "ds_nyfed_usd_rates",
     "纽约联储·SOFR / EFFR（美元无风险利率，日频）", "FRB New York", "高（官方）",
     "https://markets.newyorkfed.org/api/rates/"),
    ("wb_commodity_prices", "ds_wb_commodity_prices",
     "世界银行 Pink Sheet·大宗商品月度价格（71 商品/等级）", "World Bank", "高（CC BY 4.0）",
     "https://www.worldbank.org/en/research/commodity-markets"),
    ("commodity_param_map", "ds_commodity_param_map",
     "大宗商品口径映射表（HS6↔基准价↔单位换算↔等级对）", "compass A（人工整理）",
     "中（双源校验）", "analyst-curated"),
    ("un_comtrade_commodity_flows", "ds_un_comtrade_commodity_flows",
     "UN Comtrade·主要大宗商品贸易流（中国 + 伙伴）", "UN Comtrade", "高（公开 API）",
     "https://comtradeapi.un.org/"),
    ("wb_lpi", "ds_wb_lpi",
     "世界银行·物流绩效指数 LPI（2022，6 维度）", "World Bank", "高",
     "https://lpi.worldbank.org/"),
    ("policy_registry", "ds_policy_registry",
     "政策与合规条文库（关税/贸易救济/税收/会计）", "财政部/商务部/税务总局等",
     "高（部委官网原文）", "http://gss.mof.gov.cn/gzdt/zhengcefabu/"),
    ("policy_state_machine", "ds_policy_state_machine",
     "政策合规状态机（10 个品类）", "compass A（人工建模）", "中（依据可回溯）",
     "analyst-curated"),
]
for _sid, _did, _name, _pub, _conf, _url in _INTAKE_CHAIN:
    SOURCES[_sid] = SourceSpec(
        source_id=_sid, dataset_id=_did, name=_name, publisher=_pub, kind="chain",
        grade="L1", access="bulk", integration_mode="bulk", confidence=_conf,
        endpoint=_url, parser="external", incremental_key="snapshot", freq="snapshot",
        auto=False, params={"intake": True},
        notes="数据扩展智能体 A 交付（bulk 快照）；B 只消费不改文件；"
              "intake.scan() 校验 manifest↔磁盘↔06 登记一致性",
    )

# ---- 2026-12-18 公司风险/出海信号批次（A 交付，bulk 快照）：B 不抓取，只校验 + 入库 ----
# 与 _INTAKE_CHAIN 同一模式；grade 必须与 数据分析模块.core.registry 一致（pipeline verify 会核对）。
_INTAKE_SIGNAL = [
    ("cninfo_ip_signals", "ds_cninfo_ip_signals",
     "巨潮资讯·A股知识产权公告信号（标题检索，10 关键词）", "巨潮资讯（深交所指定披露平台）",
     "L1", "中（公告标题检索口径）",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord="),
    ("cninfo_legal_risk", "ds_cninfo_legal_risk",
     "巨潮资讯·A股司法与监管风险公告信号（标题检索，13 关键词）", "巨潮资讯（深交所指定披露平台）",
     "L1", "中（公告标题检索口径）",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord="),
    ("cninfo_overseas_signals", "ds_cninfo_overseas_signals",
     "巨潮资讯·A股出海动作公告信号（标题检索，19 关键词）", "巨潮资讯（深交所指定披露平台）",
     "L1", "中（公告标题检索口径）",
     "http://www.cninfo.com.cn/new/fulltextSearch?keyWord="),
    ("pccz_bankruptcy", "ds_pccz_bankruptcy",
     "全国企业破产重整案件信息网·A股破产/重整公告检索", "全国企业破产重整案件信息网（最高人民法院）",
     "L2", "高（法院一手公告）",
     "https://pccz.court.gov.cn/pcajxxw/pcgg/ggdh?lx=0"),
    ("rmfysszc_auction", "ds_rmfysszc_auction",
     "人民法院诉讼资产网·A股司法拍卖公告检索", "人民法院诉讼资产网（最高人民法院）",
     "L2", "中（法院公告标题检索口径）",
     "https://www.rmfysszc.gov.cn/"),
    ("csrc_penalties", "ds_csrc_penalties",
     "中国证监会·行政处罚决定书（官方列表）", "中国证券监督管理委员会",
     "L1", "高（证监会一手官方）",
     "http://www.csrc.gov.cn/csrc/c101928/common_list.shtml"),
    ("sse_regulatory", "ds_sse_regulatory",
     "上海证券交易所·监管信息公开（监管措施/纪律处分）", "上海证券交易所",
     "L1", "高（上交所一手官方）",
     "https://www.sse.com.cn/disclosure/credibility/supervision/measures/"),
]
for _sid, _did, _name, _pub, _grade, _conf, _url in _INTAKE_SIGNAL:
    SOURCES[_sid] = SourceSpec(
        source_id=_sid, dataset_id=_did, name=_name, publisher=_pub, kind="signal",
        grade=_grade, access="bulk", integration_mode="bulk", confidence=_conf,
        endpoint=_url, parser="external", incremental_key="snapshot", freq="snapshot",
        auto=False, params={"intake": True},
        notes="数据扩展智能体 A 交付（bulk 快照）；B 只消费不改文件；"
              "intake.scan() 校验 manifest↔磁盘↔06 登记一致性",
    )

# dataset 级别名：同一 dataset 允许多个 source（例如 cninfo 沪深/港股）
BY_DATASET: dict[str, list[SourceSpec]] = {}
for _s in SOURCES.values():
    BY_DATASET.setdefault(_s.dataset_id, []).append(_s)


def get(source_id: str) -> SourceSpec:
    if source_id not in SOURCES:
        raise KeyError(f"未注册的源：{source_id}（已注册：{', '.join(sorted(SOURCES))}）")
    return SOURCES[source_id]


def all_sources() -> list[SourceSpec]:
    return sorted(SOURCES.values(), key=lambda s: s.source_id)


def auto_sources() -> list[SourceSpec]:
    return [s for s in all_sources() if s.auto]


def dataset_dir(dataset_id: str) -> Path:
    return RAW / dataset_id


def records_path(dataset_id: str) -> Path:
    return dataset_dir(dataset_id) / "records.jsonl"


def manifest_path(dataset_id: str) -> Path:
    return dataset_dir(dataset_id) / "_manifest.json"


def state_path(source_id: str) -> Path:
    return STATE_DIR / f"{source_id}.json"


def lock_path(source_id: str) -> Path:
    return LOCK_DIR / f"{source_id}.lock"