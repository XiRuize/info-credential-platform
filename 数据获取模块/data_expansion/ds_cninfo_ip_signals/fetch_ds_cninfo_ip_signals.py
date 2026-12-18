# -*- coding: utf-8 -*-
"""ds_cninfo_ip_signals —— A 股上市公司知识产权公告信号（巨潮资讯标题检索）

补的缺口：商标局/专利局企业级明细需 SSO 登录，无法直接取数；本数据集用**上市公司公告披露**的
商标、专利、软件著作权、境外专利等事件作企业级 IP 信号（用于出海意愿/技术壁垒评分）。
口径：公告标题命中（isfulltext=false），逐页原样存档，同一公告多关键词命中合并。
"""
from __future__ import annotations
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cninfo_signal_lib as lib  # noqa: E402

DATASET_ID = "ds_cninfo_ip_signals"

KEYWORDS = [
    ("商标", "2023-01-01", 30),
    ("专利", "2025-01-01", 120),
    ("发明专利", "2025-01-01", 110),
    ("实用新型", "2023-01-01", 25),
    ("外观设计", "2023-01-01", 5),
    ("软件著作权", "2023-01-01", 20),
    ("著作权", "2023-01-01", 20),
    ("国际专利", "2023-01-01", 5),
    ("境外专利", "2023-01-01", 5),
    ("知识产权", "2023-01-01", 15),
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
        "A股上市公司知识产权公告信号（商标/专利/著作权，%d 个关键词）" % len(KEYWORDS),
        "巨潮资讯网（CNINFO，深交所指定信息披露平台）",
        "http://www.cninfo.com.cn/new/fulltextSearch?keyWord=",
        res,
        fields=["ann_id", "sec_code", "sec_name", "org_id", "title", "pub_date", "pub_ts",
                "keywords", "keyword_count", "announcement_type", "adjunct_url", "source_pdf_url"],
        join_keys={"sec_code": "6 位证券代码", "ann_id": "巨潮公告 ID"},
        known_gaps=[
            "标题口径：只反映“公告里提到”的知识产权事件（取得/授权/许可/诉讼），不是商标局/专利局的登记全量",
            "商标与专利明细（注册号、类别、法律状态）需商标局 SSO / 专利检索系统，本次被 403/412 阻断",
            "专利/发明专利限 2025 年起并设页数上限；国际专利/境外专利命中极少，只能作弱信号",
        ],
        notes="与 ds_cninfo_legal_risk 同一采集口径，可按 ann_id 去重合并；IP 国际化（境外专利/国际专利/商标）用于出海评分",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
