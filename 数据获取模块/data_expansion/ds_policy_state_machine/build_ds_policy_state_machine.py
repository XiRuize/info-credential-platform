# -*- coding: utf-8 -*-
"""
ds_policy_state_machine —— 政策合规状态机（每个品类一条：当前状态/触发条件/下一状态/窗口期/合规动作/突变信号/交接包）

性质：**人工建模**（`is_manual=true`），但每条状态都尽量挂到 `ds_policy_registry` 的真实公告作为依据；
      没有依据的（如配额年度总量）一律写"待核"，不编数字。

状态阶梯（统一口径，便于跨品类比较）：
  S0 常规      无特别措施，按法定税率与常规监管
  S1 监控      出现调查/征求意见/预警，但尚未落地限制
  S2 限制      配额、许可证、加征关税、法检、数量限制已生效
  S3 禁止/暂停 禁止进口、暂停受理、临时禁令

用法：
  python 数据获取模块/data_expansion/ds_policy_state_machine/build_ds_policy_state_machine.py
"""
from __future__ import annotations

import hashlib, json, os, sys
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_policy_state_machine"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
REG_FILE = os.path.join(ROOT, "数据存储模块", "raw", "ds_policy_registry", "records.jsonl")
CST = timezone(timedelta(hours=8))

LADDER = [
    {"code": "S0", "label": "常规", "desc": "无障碍，按法定税率与常规监管进出"},
    {"code": "S1", "label": "监控", "desc": "已立案调查/征求意见/发布预警，措施未落地"},
    {"code": "S2", "label": "限制", "desc": "配额、许可证、加征关税、法定检验或数量限制生效"},
    {"code": "S3", "label": "禁止/暂停", "desc": "禁止进口或暂停受理，贸易实质中断"},
]

POLICIES = [
    {
        "key": "crude_import", "name": "原油进口", "hs6": ["270900"], "commodity": ["crude_oil"],
        "regulator": "商务部（配额）/ 国务院关税税则委员会（税率）/ 海关总署（监管）",
        "current": {"code": "S0", "since": "2026-01-01",
                    "note": "最惠国税率 0，无进口数量限制；实际约束来自非国营贸易进口允许量与炼厂资质",
                    "basis": "《进出口税则（2026）》"},
        "triggers": [
            {"from": "S0", "to": "S1", "condition": "国际油价异常波动或国内炼能过剩引发调控讨论", "lag": "1–3 个月"},
            {"from": "S1", "to": "S2", "condition": "发布进口允许量收紧/新增资质门槛", "lag": "公告后 30 日内生效"},
            {"from": "S2", "to": "S0", "condition": "配额放宽或取消阶段性管控", "lag": "次年 1 月 1 日"},
        ],
        "next": {"code": "S1", "label": "监控", "condition": "若出现成品油出口配额收紧的连带讨论"},
        "window": {"effective_rule": "关税方案按自然年发布，次年 1 月 1 日执行",
                   "review_cycle": "年度（关税调整方案）+ 不定期（配额允许量）",
                   "transition": "公告日至生效日通常 2–4 周，需在此期间锁价锁汇"},
        "actions": [
            {"when": "T-30 天", "action": "核对新年度进口允许量与企业资质", "owner": "关务/贸易", "output": "允许量台账"},
            {"when": "T-7 天", "action": "锁定船期与汇率，确认税则号列与暂定税率", "owner": "资金/关务", "output": "成本确认单"},
            {"when": "T+0", "action": "按新税率申报，留存税则依据与公告文号", "owner": "关务", "output": "报关单+证据包"},
        ],
        "signals": [
            {"signal": "税则委员会发布年度关税调整方案", "source": "财政部关税司·政策发布", "threshold": "涉及 27 章且税率变动", "action": "重算到岸成本并触发价格条款复核"},
            {"signal": "成品油出口配额公告", "source": "商务部", "threshold": "配额同比下调", "action": "下调炼厂开工假设，评估原油进口节奏"},
        ],
        "handoff": {"to": "B（采集工程）/ C（分析）", "package": ["税率与税则号列", "允许量", "到岸成本重算结果"],
                    "fields": ["policy_key", "state_code", "effective_date", "hs6", "doc_no"]},
        "evidence": [{"title": "国务院关税税则委员会关于2026年关税调整方案的公告", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251229_3980625.htm", "date": "2025-12-29"},
                     {"title": "《中华人民共和国进出口税则（2026）》", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251231_3981044.htm", "date": "2025-12-31"}],
    },
    {
        "key": "refined_export", "name": "成品油出口", "hs6": ["271012", "271019"], "commodity": [],
        "regulator": "商务部（出口配额）/ 税务总局（退税）/ 海关总署",
        "current": {"code": "S2", "since": "2026-01-01",
                    "note": "实行出口配额管理，配额内可退税；配额规模按年度下达（具体数量待核）",
                    "basis": "商务部年度出口配额公告（待补链接）"},
        "triggers": [
            {"from": "S2", "to": "S1", "condition": "国内成品油库存高企、出口窗口打开", "lag": "1–2 个月"},
            {"from": "S1", "to": "S0", "condition": "取消配额管理（历史未发生）", "lag": "—"},
            {"from": "S2", "to": "S3", "condition": "重大活动期间区域性暂停出口", "lag": "即时"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "配额管理延续，变量是配额数量与退税率"},
        "window": {"effective_rule": "配额按年度/批次下达，用完即止",
                   "review_cycle": "年度 + 季度批次",
                   "transition": "配额下达后 1 个月内需完成报关，否则额度可能失效"},
        "actions": [
            {"when": "配额下达时", "action": "登记配额编号与可用量，锁定出口合同", "owner": "贸易", "output": "配额台账"},
            {"when": "报关前", "action": "核对退税率（成品油多为 13% 或零退税，按当期文库）", "owner": "税务", "output": "退税测算表"},
        ],
        "signals": [
            {"signal": "商务部新增/削减成品油出口配额", "source": "商务部", "threshold": "同比变动 >10%", "action": "重算出口经济性，调整炼厂排产"},
        ],
        "handoff": {"to": "B/C", "package": ["配额台账", "退税率", "出口盈亏测算"],
                    "fields": ["policy_key", "state_code", "quota_no", "rebate_rate"]},
        "evidence": [{"title": "国务院关税税则委员会关于2026年关税调整方案的公告（含出口关税安排）", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251229_3980625.htm", "date": "2025-12-29"}],
    },
    {
        "key": "coal_import", "name": "动力煤进口", "hs6": ["270112"], "commodity": ["coal"],
        "regulator": "发改委 / 海关总署 / 国务院关税税则委员会",
        "current": {"code": "S0", "since": "2026-01-01",
                    "note": "进口关税最惠国 0；历史上通过通关检验节奏与年度总量进行调节，当前无公开限制性公告",
                    "basis": "《进出口税则（2026）》；进口煤管控为阶段性行政措施（待核）"},
        "triggers": [
            {"from": "S0", "to": "S1", "condition": "国内煤价跌破长协下限或库存高企", "lag": "1 个月"},
            {"from": "S1", "to": "S2", "condition": "恢复进口煤通关限制/延长检验", "lag": "即时（口岸执行）"},
        ],
        "next": {"code": "S1", "label": "监控", "condition": "煤价与库存是主要触发变量"},
        "window": {"effective_rule": "无固定窗口，属相机决策", "review_cycle": "月度观察", "transition": "口岸执行快，可能无公告先执行"},
        "actions": [
            {"when": "每月", "action": "跟踪口岸通关时长与检验比例", "owner": "关务", "output": "口岸执行观察表"},
            {"when": "签约前", "action": "在合同中加入通关受阻的免责与改港条款", "owner": "法务", "output": "合同条款"},
        ],
        "signals": [
            {"signal": "口岸通关时长异常拉长", "source": "行业反馈/海关公告", "threshold": "平均通关 >7 天", "action": "预警：可能进入 S2"},
        ],
        "handoff": {"to": "B/C", "package": ["口岸执行观察", "库存与煤价"], "fields": ["policy_key", "state_code", "port", "observed_at"]},
        "evidence": [{"title": "《中华人民共和国进出口税则（2026）》", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251231_3981044.htm", "date": "2025-12-31"}],
    },
    {
        "key": "soybean_import", "name": "大豆进口（含贸易摩擦关税）", "hs6": ["120190"], "commodity": ["soybeans"],
        "regulator": "国务院关税税则委员会 / 商务部 / 海关总署",
        "current": {"code": "S2", "since": "2026-11-09",
                    "note": "对原产于美国的部分商品加征关税措施处于调整状态；具体加征清单与税率以最新公告为准（本表不写死税率）",
                    "basis": "国务院关税税则委员会关于调整对原产于美国的进口商品加征关税措施的公告（2026-11-09）"},
        "triggers": [
            {"from": "S2", "to": "S1", "condition": "双方磋商取得进展、发布排除/豁免清单", "lag": "公告即生效"},
            {"from": "S1", "to": "S0", "condition": "取消全部加征", "lag": "公告指定日期"},
            {"from": "S2", "to": "S3", "condition": "极端情形下暂停进口（历史未发生）", "lag": "—"},
        ],
        "next": {"code": "S1", "label": "监控", "condition": "关注排除清单与采购承诺的执行公告"},
        "window": {"effective_rule": "加征/排除均以公告指定日期生效，常设过渡期",
                   "review_cycle": "不定期（随双边磋商）",
                   "transition": "公告日至生效日可能只有数日，需提前锁定替代货源"},
        "actions": [
            {"when": "每日", "action": "监控税则委员会公告与排除清单", "owner": "合规", "output": "关税变动日志"},
            {"when": "签约前", "action": "按原产地分流（巴西/美国/阿根廷）测算到岸成本", "owner": "贸易", "output": "原产地成本对比"},
            {"when": "政策变动时", "action": "重算压榨利润并调整采购船期", "owner": "分析", "output": "压榨利润敏感性"},
        ],
        "signals": [
            {"signal": "税则委员会对美加征关税公告（新增/调整/停止）", "source": "财政部关税司", "threshold": "涉及 12 章农产品", "action": "立即重算美豆到岸价与替代来源价差"},
            {"signal": "排除清单（USTR/中方）发布", "source": "双方公告", "threshold": "覆盖大豆", "action": "恢复美豆采购窗口"},
        ],
        "handoff": {"to": "B/C", "package": ["加征清单与税率", "原产地成本对比", "压榨利润敏感性"],
                    "fields": ["policy_key", "state_code", "origin_country", "tariff_rate", "effective_date"]},
        "evidence": [{"title": "关于调整对原产于美国的进口商品加征关税措施的公告", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202611/t20261109_4004260.htm", "date": "2026-11-09"},
                     {"title": "关于调整对原产于加拿大的部分进口商品加征关税措施的公告", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202602/t20260227_3984176.htm", "date": "2026-02-27"}],
    },
    {
        "key": "grain_trq", "name": "玉米/小麦关税配额（TRQ）", "hs6": ["100590", "100190"], "commodity": ["maize", "wheat"],
        "regulator": "发改委 / 商务部（配额分配）/ 国务院关税税则委员会",
        "current": {"code": "S2", "since": "2001-12-11",
                    "note": "长期实行关税配额：配额内低税率、配额外高税率（具体税率以税则为准）；配额按年度分配",
                    "basis": "入世承诺 + 年度配额公告（每年发布，链接待补）"},
        "triggers": [
            {"from": "S2", "to": "S1", "condition": "配额申领不足或超额申领", "lag": "季度"},
            {"from": "S2", "to": "S0", "condition": "取消配额（历史未发生）", "lag": "—"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "配额制度长期稳定，变量是配额量与发放节奏"},
        "window": {"effective_rule": "配额按自然年有效，年底清零", "review_cycle": "年度",
                   "transition": "配额用尽当日进口经济性阶跃式恶化（配额外税率）"},
        "actions": [
            {"when": "年初", "action": "申领配额并登记可用量", "owner": "贸易", "output": "配额台账"},
            {"when": "配额使用 80% 时", "action": "测算配额外成本，评估替代品（高粱/大麦）", "owner": "分析", "output": "替代方案"},
        ],
        "signals": [
            {"signal": "年度配额公告/配额再分配公告", "source": "发改委、商务部", "threshold": "配额量同比变动", "action": "重排全年采购节奏"},
        ],
        "handoff": {"to": "B/C", "package": ["配额台账", "配额外成本", "替代品价差"], "fields": ["policy_key", "state_code", "quota_amount", "used_pct"]},
        "evidence": [{"title": "《中华人民共和国进出口税则（2026）》（配额内外税率）", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251231_3981044.htm", "date": "2025-12-31"}],
    },
    {
        "key": "urea_export", "name": "尿素出口", "hs6": ["310210"], "commodity": ["urea"],
        "regulator": "海关总署（法检）/ 发改委 / 商务部",
        "current": {"code": "S1", "since": "2026-01-01",
                    "note": "出口实行法定检验并受阶段性管控影响；当前无全年禁令，按公告窗口执行（具体状态待核）",
                    "basis": "海关总署阶段性公告（链接待补）"},
        "triggers": [
            {"from": "S1", "to": "S2", "condition": "国内价格快速上涨、春耕保供压力", "lag": "1–4 周"},
            {"from": "S2", "to": "S1", "condition": "国内价格回落、保供压力缓解", "lag": "1–2 个月"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "春耕/秋播前后的保供窗口是主要触发点"},
        "window": {"effective_rule": "按公告窗口执行，可能仅覆盖特定月份", "review_cycle": "季度",
                   "transition": "窗口开启前一至两周市场就会反映"},
        "actions": [
            {"when": "季度初", "action": "核对当期出口法检与管控公告", "owner": "关务", "output": "出口可行性判断"},
            {"when": "窗口关闭风险上升", "action": "提前报关或转内销", "owner": "贸易", "output": "切换方案"},
        ],
        "signals": [
            {"signal": "海关总署/发改委出口管控公告", "source": "海关总署、发改委", "threshold": "涉及 31 章化肥", "action": "立即暂停新签出口合同"},
            {"signal": "国内尿素价格月涨幅", "source": "行业价格", "threshold": "月涨 >10%", "action": "预警可能进入 S2"},
        ],
        "handoff": {"to": "B/C", "package": ["出口窗口日历", "内销/出口价差"], "fields": ["policy_key", "state_code", "window_start", "window_end"]},
        "evidence": [{"title": "《进出口税则（2026）》（3102 章税率）", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251231_3981044.htm", "date": "2025-12-31"}],
    },
    {
        "key": "dual_use_export", "name": "两用物项出口管制", "hs6": [], "commodity": [],
        "regulator": "商务部（出口管制局）/ 海关总署",
        "current": {"code": "S2", "since": "2024-12-01",
                    "note": "两用物项出口需申请许可，清单动态调整；具体物项与最终用户审查以当期清单为准",
                    "basis": "《两用物项出口管制条例》及清单（链接待补）"},
        "triggers": [
            {"from": "S2", "to": "S3", "condition": "特定物项被列入禁止出口", "lag": "公告即生效"},
            {"from": "S2", "to": "S1", "condition": "许可流程简化/清单缩减", "lag": "公告即生效"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "清单只增不减的惯性较强"},
        "window": {"effective_rule": "许可逐单审批，有效期与数量绑定", "review_cycle": "不定期（清单调整）",
                   "transition": "清单调整常在公告当日或次日生效，几乎无缓冲"},
        "actions": [
            {"when": "出货前 30 天", "action": "物项归类与清单比对，判断是否需许可", "owner": "合规", "output": "归类意见"},
            {"when": "取得许可后", "action": "登记许可证号、最终用户与最终用途", "owner": "合规", "output": "许可台账"},
            {"when": "清单调整时", "action": "全量复查在手订单与库存", "owner": "合规", "output": "风险清单"},
        ],
        "signals": [
            {"signal": "商务部/海关总署出口管制公告", "source": "商务部", "threshold": "新增物项或收紧最终用户审查", "action": "冻结相关订单，启动许可申请"},
        ],
        "handoff": {"to": "B/C", "package": ["物项归类", "许可台账", "最终用户清单"],
                    "fields": ["policy_key", "state_code", "item_code", "license_no", "end_user"]},
        "evidence": [{"title": "商务部公告2026年第33号（对外贸易国家安全调查，示例性同类程序）", "url": "http://trb.mofcom.gov.cn/mybldc/art/2026/art_40aee10bbbef4c1a88e81e63b9a421bf.html", "date": ""}],
    },
    {
        "key": "export_tax_rebate", "name": "出口退税", "hs6": [], "commodity": [],
        "regulator": "财政部 / 国家税务总局",
        "current": {"code": "S0", "since": "2026-02-09",
                    "note": "退税率按商品分档（0/9/13% 等），以退税文库为准；跨境电商出口退运另有优惠安排",
                    "basis": "跨境电商出口退运商品税收优惠政策公告（2026-02-09）"},
        "triggers": [
            {"from": "S0", "to": "S1", "condition": "退税率下调征求意见", "lag": "1–2 个月"},
            {"from": "S1", "to": "S2", "condition": "正式下调或取消退税", "lag": "公告指定日期"},
        ],
        "next": {"code": "S0", "label": "常规", "condition": "结构性减税方向下，高耗能品类更易被下调"},
        "window": {"effective_rule": "以出口报关日适用的退税率为准（不是收汇日）", "review_cycle": "不定期",
                   "transition": "公告日至执行日常留给已签合同 1–3 个月缓冲"},
        "actions": [
            {"when": "每月", "action": "比对退税率文库与在手订单 HS 编码", "owner": "税务", "output": "退税影响清单"},
            {"when": "退税率调整", "action": "对已签未出运合同测算盈亏并决定是否履约", "owner": "财务", "output": "履约决策"},
        ],
        "signals": [
            {"signal": "财政部/税务总局退税率调整公告", "source": "财政部、税务总局", "threshold": "涉及本企业 HS 前 4 位", "action": "触发合同复审"},
        ],
        "handoff": {"to": "B/C", "package": ["退税率文库", "在手订单影响"], "fields": ["policy_key", "state_code", "hs6", "rebate_rate", "effective_date"]},
        "evidence": [{"title": "关于跨境电子商务出口退运商品税收优惠政策的公告", "url": "http://gss.mof.gov.cn/gzdt/zhengcefabu/202602/t20260209_3983561.htm", "date": "2026-02-09"}],
    },
    {
        "key": "trade_remedy", "name": "贸易救济（反倾销/反补贴/保障措施）", "hs6": [], "commodity": [],
        "regulator": "商务部（贸易救济调查局）/ 国务院关税税则委员会",
        "current": {"code": "S1", "since": "2026-01-01",
                    "note": "多起案件处于调查或措施延续状态（乙叉降冰片烯、对位芳纶长丝立案；聚苯硫醚期终复审；牛肉保障措施执行中）",
                    "basis": "商务部公告 2026 年第 56/57/62 号等"},
        "triggers": [
            {"from": "S0", "to": "S1", "condition": "国内产业申请立案", "lag": "立案公告即进入调查期"},
            {"from": "S1", "to": "S2", "condition": "初裁/终裁认定损害并加征反倾销税", "lag": "立案后 6–12 个月"},
            {"from": "S2", "to": "S0", "condition": "期终复审决定终止措施", "lag": "措施期满前 6 个月启动复审"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "立案案件通常在 6–12 个月内出初裁"},
        "window": {"effective_rule": "反倾销措施一般 5 年，期满前复审；保障措施一般 4 年（可延长）",
                   "review_cycle": "5 年（反倾销）/ 4 年（保障措施）",
                   "transition": "立案到初裁期间是'抢出口'窗口；初裁后追溯征收风险高"},
        "actions": [
            {"when": "立案公告日", "action": "登记案件编号、涉案 HS、问卷截止日", "owner": "合规", "output": "案件台账"},
            {"when": "立案后 20–30 天", "action": "决定是否应诉/申请登记为利害关系方", "owner": "法务", "output": "应诉决策"},
            {"when": "初裁公布", "action": "重算含税成本，评估转口或在第三国加工", "owner": "贸易", "output": "供应链切换方案"},
        ],
        "signals": [
            {"signal": "商务部立案公告/问卷发放", "source": "商务部贸易救济局", "threshold": "涉案 HS 命中本企业编码", "action": "立即启动应诉与客户沟通"},
            {"signal": "期终复审公告", "source": "商务部", "threshold": "措施到期前 6 个月", "action": "评估措施取消后的价格战风险"},
        ],
        "handoff": {"to": "B/C", "package": ["案件台账", "涉案 HS 清单", "应诉时间表"],
                    "fields": ["policy_key", "state_code", "case_no", "hs6", "questionnaire_due"]},
        "evidence": [{"title": "商务部公告2026年第56号（乙叉降冰片烯反倾销立案）", "url": "http://trb.mofcom.gov.cn/myjjdc/art/2026/art_946fe34ebb45498fbce90690af16a908.html", "date": ""},
                     {"title": "商务部公告2026年第57号（对位芳纶长丝反倾销立案）", "url": "http://trb.mofcom.gov.cn/myjjdc/art/2026/art_5f87dbe4bd58453ab4a9d1a78def53de.html", "date": ""},
                     {"title": "商务部公告2026年第62号（聚苯硫醚反倾销期终复审）", "url": "http://trb.mofcom.gov.cn/myjjdc/art/2026/art_64eeb9fe1fb948c0a3c4e326421eea08.html", "date": ""},
                     {"title": "2026年度牛肉保障措施执行提示信息（十一）", "url": "http://trb.mofcom.gov.cn/myjjdc/art/2026/art_3f2f1aa2be664d78b8dee4fe43de8627.html", "date": ""}],
    },
    {
        "key": "carbon_border", "name": "欧盟碳边境调节机制（CBAM）", "hs6": [], "commodity": ["refined_copper", "aluminium"],
        "regulator": "欧盟委员会（外部）/ 商务部（应对）",
        "current": {"code": "S1", "since": "2026-01-01",
                    "note": "过渡期申报义务已适用；正式征收阶段与范围扩展仍在推进，商务部已就扩大适用范围公开征求意见",
                    "basis": "商务部公告2026年第66号（就 CBAM 及扩大适用范围提案征求意见）"},
        "triggers": [
            {"from": "S1", "to": "S2", "condition": "正式征收期开始，进口商需购买 CBAM 凭证", "lag": "欧盟立法时间表"},
            {"from": "S2", "to": "S1", "condition": "豁免/过渡安排", "lag": "—"},
        ],
        "next": {"code": "S2", "label": "限制", "condition": "正式征收后，出口欧盟的钢铝/化肥等需承担碳成本"},
        "window": {"effective_rule": "过渡期只申报不付费；正式期按年度清缴", "review_cycle": "年度",
                   "transition": "过渡期末尾是数据准备的关键窗口"},
        "actions": [
            {"when": "每季度", "action": "按 CBAM 口径核算产品隐含碳排放", "owner": "合规/生产", "output": "碳足迹台账"},
            {"when": "正式期前 6 个月", "action": "选择申报人（进口商/间接代表）并建立数据链", "owner": "合规", "output": "申报方案"},
        ],
        "signals": [
            {"signal": "欧盟 CBAM 实施条例/范围扩展提案", "source": "欧盟官方公报", "threshold": "新增产品类别", "action": "评估出口欧盟成本上升幅度"},
        ],
        "handoff": {"to": "B/C", "package": ["碳足迹台账", "欧盟客户清单"], "fields": ["policy_key", "state_code", "product", "embedded_emission"]},
        "evidence": [{"title": "商务部公告2026年第66号（就欧盟 CBAM 及扩大适用范围征求意见）", "url": "http://trb.mofcom.gov.cn/gzdt/art/2026/art_aa8559495d66460fa25508807dbf1104.html", "date": ""}],
    },
]


def main() -> int:
    captured = datetime.now(CST).isoformat(timespec="seconds")
    reg_urls = set()
    if os.path.exists(REG_FILE):
        for line in open(REG_FILE, encoding="utf-8"):
            reg_urls.add(json.loads(line)["source_url"])

    records, missing = [], []
    for p in POLICIES:
        for ev in p["evidence"]:
            if ev["url"] not in reg_urls:
                missing.append((p["key"], ev["title"][:30]))
        rid = "PSM_" + hashlib.sha256(("|".join([DATASET_ID, p["key"]])).encode()).hexdigest()[:20]
        records.append({
            "record_id": rid, "dataset_id": DATASET_ID,
            "source_url": (p["evidence"][0]["url"] if p["evidence"] else ""),
            "captured_at": captured, "as_of": captured[:10],
            "raw_ref": "build_ds_policy_state_machine.py#POLICIES[key=%s]" % p["key"],
            "raw_sha256": hashlib.sha256(json.dumps(p, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s：当前 %s（%s）" % (p["name"], p["current"]["code"], p["current"]["note"][:40]),
            "fields": {
                "policy_key": p["key"], "name": p["name"], "regulator": p["regulator"],
                "scope_hs6": p["hs6"], "scope_commodity": p["commodity"],
                "state_ladder": LADDER,
                "current_state": p["current"],
                "triggers": p["triggers"],
                "next_state": p["next"],
                "window": p["window"],
                "compliance_actions": p["actions"],
                "mutation_signals": p["signals"],
                "handoff": p["handoff"],
                "evidence": p["evidence"],
                "is_manual": True,
            },
            "confidence": "中",
            "is_estimate": False,
            "notes": "人工建模的状态机；状态依据为官方公告（见 evidence），无依据处标'待核'，不编数字",
        })

    os.makedirs(RAW_DIR, exist_ok=True)
    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    body = json.dumps({"ladder": LADDER, "policies": POLICIES}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    os.makedirs(os.path.join(RAW_DIR, "originals"), exist_ok=True)
    with open(os.path.join(RAW_DIR, "originals", "state_machine_source.json"), "wb") as fh:
        fh.write(body)
    files = [{"path": "originals/state_machine_source.json", "bytes": len(body),
              "sha256": hashlib.sha256(body).hexdigest()}]
    dir_sha = hashlib.sha256(files[0]["sha256"].encode()).hexdigest()

    states = {}
    for r in records:
        c = r["fields"]["current_state"]["code"]
        states[c] = states.get(c, 0) + 1
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "政策合规状态机（10 个品类：状态/触发/下一状态/窗口/动作/突变信号/交接包）",
        "publisher": "compass 数据扩展智能体 A（人工建模 + 官方公告佐证）",
        "kind": "other",
        "source_url": "analyst-curated；依据见各记录 evidence[].url",
        "urls": [],
        "retrieved_at": captured,
        "as_of": captured[:10],
        "captured_by": "agent:data-expansion",
        "license_or_tos": "自建模型；引用公告属政府公开信息",
        "confidence": "中（状态判定为人工，依据可回溯；无依据项已标'待核'）",
        "fields": ["policy_key", "name", "current_state", "triggers", "next_state", "window",
                   "compliance_actions", "mutation_signals", "handoff", "evidence"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"registry": "evidence[].url → ds_policy_registry.source_url",
                      "commodity": "scope_hs6 → ds_un_comtrade_commodity_flows.hs6",
                      "product_line": "按 regulator/scope 映射到六条银行产品线"},
        "known_gaps": [
            "状态判定是人工的，不是机器判定的；仅作合规工作流输入",
            "部分关键依据（配额公告、两用物项清单、海关监管条件）未接入，已标'待核'",
            "未包含地方性差异（自贸区、综保区、口岸特殊政策）",
            "政策效力状态（失效/废止）需人工核对",
        ],
        "notes": "当前状态分布 %s；证据未入库 %s" % (states, missing or "无"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[校验] 证据未入库=%s" % (missing or "无"))
    print("[封存] rows=%d 状态分布=%s" % (len(records), states))
    return 0


if __name__ == "__main__":
    sys.exit(main())