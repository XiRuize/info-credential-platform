# -*- coding: utf-8 -*-
"""ds_cninfo_legal_risk —— A 股上市公司司法与监管风险公告信号（巨潮资讯标题检索）

补的缺口：裁判文书网 / 执行信息公开网 / 信用中国 无法直接取数时的**企业级司法风险替代信号**。
口径：公告标题命中（isfulltext=false），按公告发布时间倒序，逐页原样存档；同一公告多关键词命中合并。
覆盖：沪深北 A 股披露主体（公告披露口径），2023-01-01 ~ 2026-12-18（诉讼/仲裁/冻结/司法拍卖为近 1-2 年）。
用法：
  python 数据获取模块/data_expansion/ds_cninfo_legal_risk/fetch_ds_cninfo_legal_risk.py --test
  python 数据获取模块/data_expansion/ds_cninfo_legal_risk/fetch_ds_cninfo_legal_risk.py
"""
from __future__ import annotations
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cninfo_signal_lib as lib  # noqa: E402

DATASET_ID = "ds_cninfo_legal_risk"

# (关键词, 起始日, 最大页数) —— 每页 10 条；超过上限会截断并在 keyword_stats 标记 truncated
KEYWORDS = [
    ("诉讼", "2025-01-01", 160),
    ("仲裁", "2024-01-01", 110),
    ("失信", "2023-01-01", 30),
    ("被执行人", "2023-01-01", 20),
    ("限制消费", "2023-01-01", 10),
    ("行政处罚", "2024-01-01", 90),
    ("立案", "2024-01-01", 80),
    ("警示函", "2024-01-01", 90),
    ("违规", "2023-01-01", 50),
    ("逾期", "2024-01-01", 90),
    ("破产", "2024-01-01", 70),
    ("冻结", "2025-01-01", 90),
    ("司法拍卖", "2025-01-01", 90),
]


def main() -> int:
    test = "--test" in sys.argv
    kws = [(k, s, min(cap, 2)) for k, s, cap in KEYWORDS[:2]] if test else KEYWORDS
    print("[采集] %s 关键词 %d 个" % (DATASET_ID, len(kws)), flush=True)
    res = lib.run_dataset(DATASET_ID, kws, out_root=os.path.join(lib.ROOT, "_test_raw") if test else None)
    if test:
        return 0
    lib.write_manifest(
        DATASET_ID,
        "A股上市公司司法与监管风险公告信号（%d 个关键词标题检索）" % len(KEYWORDS),
        "巨潮资讯网（CNINFO，深交所指定信息披露平台）",
        "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=",
        res,
        fields=["ann_id", "sec_code", "sec_name", "org_id", "title", "pub_date", "pub_ts",
                "keywords", "keyword_count", "announcement_type", "adjunct_url", "source_pdf_url"],
        join_keys={"sec_code": "6 位证券代码，可 join ds_f10_org/ds_f10_region/ds_gleif_lei_ashare",
                   "ann_id": "巨潮公告 ID，可 join ds_cninfo_doc.ann_id"},
        known_gaps=[
            "标题口径：仅公告标题命中，不保证正文逐条核对；判决结果/金额需读 PDF 原文（见 ds_cninfo_doc）",
            "仅覆盖 A 股披露主体，非上市企业无数据（官方裁判文书/执行/信用源被验证码与 WAF 阻断）",
            "诉讼/仲裁/冻结/司法拍卖为近 1-2 年窗口并设页数上限，早期年份不完整（详见 keyword_stats.truncated）",
            "公告可能包含子公司/控股股东诉讼，主体归属需读正文判断",
        ],
        notes="代理信号：以法定披露平台的公告标题构建企业级司法/监管风险事件流；与官方源（裁判文书网、执行信息网、信用中国）的差异见 INTAKE.md",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
