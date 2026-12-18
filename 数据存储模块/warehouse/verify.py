# -*- coding: utf-8 -*-
"""分域多库自检：证据链、外键孤儿、口径一致性、覆盖率。

「走得稳」的验收口径：任何一条结论都能回放到 06 库的证据行 + 原始 URL + 抓取时间。
本脚本只读，不修改任何库。

用法：
    python -m 数据存储模块.warehouse.verify [--json]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter

from 数据分析模块.core.evidence import EvidenceWriter
from 数据存储模块.warehouse.build import DBS, connect

CHECKS: list[tuple[str, str, str]] = [
    # (库, 说明, SQL) —— 期望全部为 0
    ("master", "股东指向不存在的主体",
     "SELECT COUNT(*) FROM company_shareholder s LEFT JOIN company c USING(company_id) WHERE c.company_id IS NULL"),
    ("master", "主要人员指向不存在的主体",
     "SELECT COUNT(*) FROM company_executive e LEFT JOIN company c USING(company_id) WHERE c.company_id IS NULL"),
    ("master", "分地区收入指向不存在的主体",
     "SELECT COUNT(*) FROM company_region_revenue r LEFT JOIN company c USING(company_id) WHERE c.company_id IS NULL"),
    ("master", "LEI 指向不存在的主体",
     "SELECT COUNT(*) FROM company_lei l LEFT JOIN company c USING(company_id) WHERE c.company_id IS NULL"),
    ("master", "LEI 登记号与主体信用代码不一致",
     "SELECT COUNT(*) FROM company_lei l JOIN company c USING(company_id) "
     "WHERE COALESCE(l.registered_as,'')<>'' AND COALESCE(c.credit_code,'')<>'' "
     "AND l.registered_as<>c.credit_code"),
    ("signal", "公告主体ID为空",
     "SELECT COUNT(*) FROM announcement WHERE company_id IS NULL OR company_id=''"),
    ("intel", "需求评分缺依据",
     "SELECT COUNT(*) FROM need_score WHERE basis IS NULL OR basis=''"),
    ("intel", "阶段码非法",
     "SELECT COUNT(*) FROM company_stage WHERE stage NOT IN ('S0','S1','S2','S3','S4')"),
    ("intel", "阶段名称为空",
     "SELECT COUNT(*) FROM company_stage WHERE COALESCE(name,'')=''"),
    ("intel", "需求评分主体不在阶段表",
     "SELECT COUNT(DISTINCT n.company_id) FROM need_score n LEFT JOIN company_stage s ON s.company_id=n.company_id WHERE s.company_id IS NULL"),
    ("intel", "产品线维度缺失（应为 6 条）",
     "SELECT CASE WHEN (SELECT COUNT(*) FROM product_line)=6 THEN 0 ELSE 1 END"),
    ("intel", "境外占比越界（>1）",
     "SELECT COUNT(*) FROM overseas_revenue WHERE overseas_ratio > 1.0001"),
    ("evidence", "证据引用了未登记数据集",
     "SELECT COUNT(*) FROM evidence e LEFT JOIN dataset d ON d.dataset_id=e.dataset_id WHERE d.dataset_id IS NULL"),
    ("evidence", "数据集 rows 与证据行数不一致",
     "SELECT COUNT(*) FROM dataset d WHERE d.rows <> (SELECT COUNT(*) FROM evidence e WHERE e.dataset_id=d.dataset_id)"),
    ("market", "分地区资金流缺证据引用",
     "SELECT COUNT(*) FROM region_flow_month WHERE COALESCE(evidence_id,'')=''"),
    ("market", "分地区资金流期间格式非法",
     "SELECT COUNT(*) FROM region_flow_month WHERE NOT (period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' "
     "OR period GLOB '[0-9][0-9][0-9][0-9]-CUM')"),
    ("signal", "公告正文指向不存在的公告",
     "SELECT COUNT(*) FROM announcement_doc d LEFT JOIN announcement a ON a.ann_id=d.ann_id "
     "WHERE a.ann_id IS NULL"),
    ("signal", "公告正文标记有文本但正文为空",
     "SELECT COUNT(*) FROM announcement_doc WHERE has_text=1 AND COALESCE(text_chars,0)<=0"),
    ("signal", "正文口径中标缺证据引用",
     "SELECT COUNT(*) FROM award WHERE basis='pdf' AND COALESCE(doc_evidence_id,'')=''"),
    ("warehouse", "需求矩阵存在无名称主体",
     "SELECT COUNT(*) FROM need_matrix WHERE COALESCE(name,'')=''"),
    ("market", "制裁名单缺证据引用",
     "SELECT COUNT(*) FROM sanctions_name WHERE COALESCE(evidence_id,'')=''"),
    ("market", "贸易流量缺证据引用",
     "SELECT COUNT(*) FROM trade_flow WHERE COALESCE(evidence_id,'')=''"),
    ("market", "招标估算表缺证据引用",
     "SELECT COUNT(*) FROM tender_estimate WHERE COALESCE(evidence_id,'')=''"),
    ("market", "估算锚点表缺证据引用",
     "SELECT COUNT(*) FROM estimate_anchor WHERE COALESCE(evidence_id,'')=''"),
    ("market", "主权通道表缺证据引用",
     "SELECT COUNT(*) FROM sovereign_channel WHERE COALESCE(evidence_id,'')=''"),
    ("market", "信源门户表缺证据引用",
     "SELECT COUNT(*) FROM source_portal WHERE COALESCE(evidence_id,'')=''"),
    # ---- 08 链路域（2026-12-17）----
    ("chain", "链路各表缺证据引用",
     "SELECT (SELECT COUNT(*) FROM port_master WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM chokepoint_daily WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM freight_index WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM funding_rate WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM usd_rate WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM fx_parity WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM commodity_price WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM commodity_trade_flow WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM lpi_score WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM policy_doc WHERE COALESCE(evidence_id,'')='')"
     " + (SELECT COUNT(*) FROM policy_state WHERE COALESCE(evidence_id,'')='')"),
    ("chain", "卡口日度日期格式非法",
     "SELECT COUNT(*) FROM chokepoint_daily WHERE date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"),
    ("chain", "汇率中间价非正或为空",
     "SELECT COUNT(*) FROM fx_parity WHERE cny_per_unit IS NULL OR cny_per_unit<=0"),
    ("chain", "商品价格期间格式非法",
     "SELECT COUNT(*) FROM commodity_price WHERE period NOT GLOB '[0-9][0-9][0-9][0-9]M[0-9][0-9]'"),
    ("chain", "政策状态码为空",
     "SELECT COUNT(*) FROM policy_state WHERE COALESCE(current_code,'')=''"),
    # ---- 04 信号库·公司风险/出海信号（2026-12-18）----
    ("signal", "公告信号缺证据引用",
     "SELECT COUNT(*) FROM ann_signal WHERE COALESCE(evidence_id,'')=''"),
    ("signal", "公告信号域非法",
     "SELECT COUNT(*) FROM ann_signal WHERE domain NOT IN ('ip','legal_risk','overseas')"),
    ("signal", "公告信号日期格式非法",
     "SELECT COUNT(*) FROM ann_signal WHERE pub_date IS NULL "
     "OR pub_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"),
    ("signal", "公告信号关键词非 JSON 数组",
     "SELECT COUNT(*) FROM ann_signal WHERE json_valid(keywords)=0 OR json_type(keywords)<>'array'"),
    ("signal", "破产公告缺证据引用",
     "SELECT COUNT(*) FROM bankruptcy_notice WHERE COALESCE(evidence_id,'')=''"),
    ("signal", "破产公告归属标记非 0/1",
     "SELECT COUNT(*) FROM bankruptcy_notice WHERE likely_issuer NOT IN (0,1)"),
    ("signal", "司法拍卖公告缺证据引用",
     "SELECT COUNT(*) FROM auction_notice WHERE COALESCE(evidence_id,'')=''"),
    ("signal", "法院公告日期格式非法",
     "SELECT (SELECT COUNT(*) FROM bankruptcy_notice WHERE publish_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')"
     " + (SELECT COUNT(*) FROM auction_notice WHERE publish_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')"),
    ("signal", "风险检索覆盖台账缺文件摘要或状态非法",
     "SELECT COUNT(*) FROM risk_screen_coverage WHERE COALESCE(file_sha256,'')='' "
     "OR status NOT IN ('ok','error')"),
    ("signal", "行政处罚决定书缺证据引用",
     "SELECT COUNT(*) FROM regulatory_penalty WHERE COALESCE(evidence_id,'')=''"),
    ("signal", "行政处罚日期格式非法",
     "SELECT COUNT(*) FROM regulatory_penalty WHERE pub_date IS NULL "
     "OR pub_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"),
    ("signal", "行政处罚归属标记与主体不一致",
     "SELECT COUNT(*) FROM regulatory_penalty WHERE match_field NOT IN ('title','memo','none') "
     "OR (company_id IS NULL) <> (match_field='none')"),
    ("signal", "交易所监管措施缺证据引用",
     "SELECT COUNT(*) FROM exchange_measure WHERE COALESCE(evidence_id,'')=''"),
    ("signal", "交易所监管措施日期格式非法",
     "SELECT COUNT(*) FROM exchange_measure WHERE pub_date IS NULL "
     "OR pub_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"),
    ("signal", "交易所监管措施类型为空",
     "SELECT COUNT(*) FROM exchange_measure WHERE COALESCE(measure_type,'')=''"),
]

COVERAGE = [
    ("master", "主体字段完备度（均值）", "SELECT ROUND(AVG(field_coverage),3) FROM company"),
    ("master", "主体数", "SELECT COUNT(*) FROM company"),
    ("master", "股东记录", "SELECT COUNT(*) FROM company_shareholder"),
    ("master", "分地区收入行", "SELECT COUNT(*) FROM company_region_revenue"),
    ("master", "LEI 记录", "SELECT COUNT(*) FROM company_lei"),
    ("master", "LEI 有效在用（ISSUED）",
     "SELECT COUNT(*) FROM company_lei WHERE registration_status='ISSUED'"),
    ("market", "分地区资金流行", "SELECT COUNT(*) FROM region_flow_month"),
    ("market", "分地区资金流地区数", "SELECT COUNT(DISTINCT region) FROM region_flow_month"),
    ("market", "UN 制裁名单名称行", "SELECT COUNT(*) FROM sanctions_name"),
    ("market", "UN Comtrade 沙特进口行", "SELECT COUNT(*) FROM trade_flow"),
    ("market", "中东招标估算行", "SELECT COUNT(*) FROM tender_estimate"),
    ("market", "中东主权采购通道行", "SELECT COUNT(*) FROM sovereign_channel"),
    ("signal", "公告正文（PDF 抽取）", "SELECT COUNT(*) FROM announcement_doc"),
    ("signal", "正文抽到金额", "SELECT COUNT(*) FROM announcement_doc WHERE COALESCE(amount_text,'')<>''"),
    ("signal", "正文抽到国别", "SELECT COUNT(*) FROM announcement_doc WHERE COALESCE(country,'')<>''"),
    ("signal", "公告", "SELECT COUNT(*) FROM announcement"),
    ("signal", "中标合同", "SELECT COUNT(*) FROM award"),
    ("signal", "招标台账", "SELECT COUNT(*) FROM tender"),
    ("odi", "境外投资事件", "SELECT COUNT(*) FROM odi_event"),
    ("odi", "国别敞口行", "SELECT COUNT(*) FROM country_exposure"),
    ("patent", "知识产权信号", "SELECT COUNT(*) FROM ip_signal"),
    ("intel", "有阶段主体", "SELECT COUNT(*) FROM company_stage"),
    ("intel", "统一事件", "SELECT COUNT(*) FROM signal_event"),
    ("master", "分地区占比>1 的行（披露重叠，仅提示）",
     "SELECT COUNT(*) FROM company_region_revenue WHERE ratio > 1.0001"),
    ("intel", "境外收入刻度主体", "SELECT COUNT(*) FROM overseas_revenue WHERE overseas_ratio > 0"),
    ("evidence", "证据行", "SELECT COUNT(*) FROM evidence"),
    ("evidence", "数据集", "SELECT COUNT(*) FROM dataset"),
    ("evidence", "审计事件", "SELECT COUNT(*) FROM audit_events"),
    ("intel", "未归并影子主体（港股/其他）", "SELECT COUNT(*) FROM company_stage WHERE company_id LIKE 'CN:NAME:%'"),
    ("intel", "产品线维度", "SELECT COUNT(*) FROM product_line"),
    # ---- 08 链路域 ----
    ("chain", "港口主数据", "SELECT COUNT(*) FROM port_master"),
    ("chain", "卡口日度行", "SELECT COUNT(*) FROM chokepoint_daily"),
    ("chain", "运价指数行", "SELECT COUNT(*) FROM freight_index"),
    ("chain", "资金成本行", "SELECT COUNT(*) FROM funding_rate"),
    ("chain", "美元无风险利率行", "SELECT COUNT(*) FROM usd_rate"),
    ("chain", "汇率中间价行", "SELECT COUNT(*) FROM fx_parity"),
    ("chain", "商品价格行", "SELECT COUNT(*) FROM commodity_price"),
    ("chain", "商品贸易流行", "SELECT COUNT(*) FROM commodity_trade_flow"),
    ("chain", "LPI 评分行", "SELECT COUNT(*) FROM lpi_score"),
    ("chain", "政策条文行", "SELECT COUNT(*) FROM policy_doc"),
    ("chain", "政策状态行", "SELECT COUNT(*) FROM policy_state"),
    # ---- 04 信号库·公司风险/出海信号 ----
    ("signal", "公告信号·知识产权", "SELECT COUNT(*) FROM ann_signal WHERE domain='ip'"),
    ("signal", "公告信号·司法监管", "SELECT COUNT(*) FROM ann_signal WHERE domain='legal_risk'"),
    ("signal", "公告信号·出海动作", "SELECT COUNT(*) FROM ann_signal WHERE domain='overseas'"),
    ("signal", "公告信号·归属 A 股主体", "SELECT COUNT(*) FROM ann_signal WHERE company_id IS NOT NULL"),
    ("signal", "公告信号·覆盖 A 股主体", "SELECT COUNT(DISTINCT company_id) FROM ann_signal WHERE company_id IS NOT NULL"),
    ("signal", "破产重整公告", "SELECT COUNT(*) FROM bankruptcy_notice"),
    ("signal", "破产公告·直指发行人", "SELECT COUNT(*) FROM bankruptcy_notice WHERE likely_issuer=1"),
    ("signal", "司法拍卖公告", "SELECT COUNT(*) FROM auction_notice"),
    ("signal", "司法拍卖·覆盖 A 股主体", "SELECT COUNT(DISTINCT company_id) FROM auction_notice"),
    ("signal", "风险检索覆盖台账行", "SELECT COUNT(*) FROM risk_screen_coverage"),
    ("signal", "司法拍卖检索超时（未取得结果）",
     "SELECT COUNT(*) FROM risk_screen_coverage WHERE dataset_id='ds_rmfysszc_auction' AND status='error'"),
    ("signal", "证监会行政处罚决定书", "SELECT COUNT(*) FROM regulatory_penalty"),
    ("signal", "证监会处罚·归属 A 股主体",
     "SELECT COUNT(*) FROM regulatory_penalty WHERE company_id IS NOT NULL"),
    ("signal", "证监会处罚·覆盖 A 股主体",
     "SELECT COUNT(DISTINCT company_id) FROM regulatory_penalty WHERE company_id IS NOT NULL"),
    ("signal", "上交所监管措施/纪律处分数", "SELECT COUNT(*) FROM exchange_measure"),
    ("signal", "上交所监管措施·归属 A 股主体",
     "SELECT COUNT(*) FROM exchange_measure WHERE company_id IS NOT NULL"),
    ("signal", "上交所监管措施·覆盖 A 股主体",
     "SELECT COUNT(DISTINCT company_id) FROM exchange_measure WHERE company_id IS NOT NULL"),
]


def run_report() -> dict:
    """跑全部检查并返回报告（不打印）。build 结束时会调用它来同步 ``verify.json``。"""
    report: dict = {"coverage": {}, "checks": [], "chain": {}, "ok": True}

    for key, label, sql in COVERAGE:
        con = connect(key)
        try:
            report["coverage"][label] = con.execute(sql).fetchone()[0]
        except sqlite3.Error as e:
            report["coverage"][label] = f"ERR {e}"
        con.close()

    for key, label, sql in CHECKS:
        con = connect(key)
        try:
            n = con.execute(sql).fetchone()[0]
        except sqlite3.Error as e:
            n = f"ERR {e}"
        con.close()
        ok = n == 0
        report["checks"].append({"db": key, "check": label, "violations": n, "ok": ok})
        if not ok:
            report["ok"] = False

    # 跨库引用完整性（主体主表在 01，引用分布在 02/03/04/05）
    xcon = sqlite3.connect(str(DBS["master"]))
    xcon.row_factory = sqlite3.Row
    for key in ("intel", "signal", "odi", "patent"):
        xcon.execute(f"ATTACH DATABASE ? AS {key}", (str(DBS[key]),))
    cross_checks = [
        ("master", "A股主体缺阶段行",
         "SELECT COUNT(*) FROM company c LEFT JOIN intel.company_stage s ON s.company_id=c.company_id WHERE s.company_id IS NULL"),
        ("intel", "阶段主体（非影子）不在公司主表",
         "SELECT COUNT(*) FROM intel.company_stage s LEFT JOIN company c ON c.company_id=s.company_id "
         "WHERE s.company_id NOT LIKE 'CN:NAME:%' AND c.company_id IS NULL"),
        ("signal", "公告主体（非影子）不在公司主表",
         "SELECT COUNT(*) FROM signal.announcement a LEFT JOIN company c ON c.company_id=a.company_id "
         "WHERE a.company_id NOT LIKE 'CN:NAME:%' AND c.company_id IS NULL"),
        ("signal", "中标主体（非影子）不在公司主表",
         "SELECT COUNT(*) FROM signal.award a LEFT JOIN company c ON c.company_id=a.company_id "
         "WHERE a.company_id NOT LIKE 'CN:NAME:%' AND c.company_id IS NULL"),
        ("odi", "境外投资主体（非影子）不在公司主表",
         "SELECT COUNT(*) FROM odi.odi_event o LEFT JOIN company c ON c.company_id=o.company_id "
         "WHERE o.company_id NOT LIKE 'CN:NAME:%' AND c.company_id IS NULL"),
        ("patent", "知识产权信号主体（非影子）不在公司主表",
         "SELECT COUNT(*) FROM patent.ip_signal p LEFT JOIN company c ON c.company_id=p.company_id "
         "WHERE p.company_id NOT LIKE 'CN:NAME:%' AND c.company_id IS NULL"),
        ("master", "LEI 主体缺阶段行",
         "SELECT COUNT(*) FROM company_lei l LEFT JOIN intel.company_stage s "
         "ON s.company_id=l.company_id WHERE s.company_id IS NULL"),
        ("signal", "公告信号主体不在公司主表",
         "SELECT COUNT(*) FROM signal.ann_signal s LEFT JOIN company c ON c.company_id=s.company_id "
         "WHERE COALESCE(s.company_id,'')<>'' AND c.company_id IS NULL"),
        ("signal", "破产公告主体不在公司主表",
         "SELECT COUNT(*) FROM signal.bankruptcy_notice b LEFT JOIN company c ON c.company_id=b.company_id "
         "WHERE COALESCE(b.company_id,'')<>'' AND c.company_id IS NULL"),
        ("signal", "司法拍卖公告主体不在公司主表",
         "SELECT COUNT(*) FROM signal.auction_notice u LEFT JOIN company c ON c.company_id=u.company_id "
         "WHERE COALESCE(u.company_id,'')<>'' AND c.company_id IS NULL"),
        ("signal", "风险检索覆盖主体不在公司主表",
         "SELECT COUNT(*) FROM signal.risk_screen_coverage r LEFT JOIN company c ON c.company_id=r.company_id "
         "WHERE COALESCE(r.company_id,'')<>'' AND c.company_id IS NULL"),
        ("signal", "行政处罚主体不在公司主表",
         "SELECT COUNT(*) FROM signal.regulatory_penalty p LEFT JOIN company c ON c.company_id=p.company_id "
         "WHERE COALESCE(p.company_id,'')<>'' AND c.company_id IS NULL"),
        ("signal", "交易所监管措施主体不在公司主表",
         "SELECT COUNT(*) FROM signal.exchange_measure m LEFT JOIN company c ON c.company_id=m.company_id "
         "WHERE COALESCE(m.company_id,'')<>'' AND c.company_id IS NULL"),
    ]
    for key, label, sql in cross_checks:
        try:
            n = xcon.execute(sql).fetchone()[0]
        except sqlite3.Error as e:  # noqa: BLE001
            n = f"ERR {e}"
        ok = n == 0
        report["checks"].append({"db": key, "check": label, "violations": n, "ok": ok})
        if not ok:
            report["ok"] = False
    xcon.close()

    evcon = connect("evidence")
    chain = EvidenceWriter(evcon).verify_chain()
    evcon.close()
    report["chain"] = chain
    if not chain.get("chain_ok", chain.get("ok", False)):
        report["ok"] = False
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:  # 输出统一 UTF-8，便于重定向成文件与 CI 读取
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    report = run_report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("== 覆盖 ==")
        for k, v in report["coverage"].items():
            print(f"  {k:24s} {v}")
        print("== 一致性 ==")
        for c in report["checks"]:
            print(f"  {'OK ' if c['ok'] else 'BAD'} [{c['db']}] {c['check']}: {c['violations']}")
        print("== 证据链 ==")
        print(" ", json.dumps(report["chain"], ensure_ascii=False)[:400])
        print("== 结论 ==", "通过" if report["ok"] else "有未通过项")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())