# -*- coding: utf-8 -*-
"""ds_cninfo_overseas_signals —— A 股上市公司出海动作公告信号（巨潮资讯标题检索）

用途：识别企业出海意愿与战略的**行为证据**（境外投资、境外子公司/机构、境外上市、出口、国际业务、
海外子公司/业务/市场、境外项目、海外订单/工厂、国际认证、跨境电商、国际工程等）。
口径：公告标题命中（isfulltext=false），逐页原样存档；同一公告多关键词命中合并并保留 keyword_count。
"""
from __future__ import annotations
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cninfo_signal_lib as lib  # noqa: E402

DATASET_ID = "ds_cninfo_overseas_signals"

KEYWORDS = [
    ("境外投资", "2025-01-01", 110),
    ("境外子公司", "2025-01-01", 90),
    ("境外上市", "2025-01-01", 90),
    ("境外机构", "2023-01-01", 10),
    ("出口", "2025-01-01", 70),
    ("国际业务", "2025-01-01", 70),
    ("海外子公司", "2025-01-01", 100),
    ("海外业务", "2025-01-01", 60),
    ("海外市场", "2025-01-01", 50),
    ("境外项目", "2023-01-01", 10),
    ("海外订单", "2023-01-01", 5),
    ("海外工厂", "2023-01-01", 5),
    ("国际认证", "2023-01-01", 5),
    ("外销", "2023-01-01", 5),
    ("出海", "2023-01-01", 5),
    ("跨境电商", "2023-01-01", 5),
    ("全球化", "2023-01-01", 5),
    ("对外承包", "2023-01-01", 5),
    ("国际工程", "2025-01-01", 90),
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
        "A股上市公司出海动作公告信号（%d 个关键词标题检索）" % len(KEYWORDS),
        "巨潮资讯网（CNINFO，深交所指定信息披露平台）",
        "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=",
        res,
        fields=["ann_id", "sec_code", "sec_name", "org_id", "title", "pub_date", "pub_ts",
                "keywords", "keyword_count", "announcement_type", "adjunct_url", "source_pdf_url"],
        join_keys={"sec_code": "6 位证券代码", "ann_id": "巨潮公告 ID，可 join ds_cninfo_doc.ann_id"},
        known_gaps=[
            "标题口径：只覆盖公告标题出现关键词的行为，正文里的海外收入/出口占比需靠 ds_f10_region 与 ds_cninfo_doc",
            "关键词有噪声（如“出口”可能指出口退税/出口管制/出口方），分析层按 signal_type 分级并使用",
            "大关键词设页数上限并限近 1-2 年（详见 keyword_stats.truncated）；“出海/海外工厂/海外订单”本身命中极少",
        ],
        notes="行为证据层：与 ds_f10_region（境外收入刻度）、ds_gleif_lei_ashare（境外识别）、ds_cninfo_doc（金额/国别抽取）共同构成出海评分",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
