# 企业出海识别（分析产物）

本目录是“企业出海意愿与战略 / 出海纠纷 / 海外信用”的算法层交付。

## 文件

| 文件 | 说明 |
|---|---|
| `build_enterprise_scores.py` | 可重跑脚本（纯标准库）：读 8 个已落盘数据集 → 生成 `out/` |
| `企业出海识别-方法与结果.md` | **主报告**：指标定义、权重、结果、校验、局限 |
| `out/企业出海评分_全量.csv` | 6,193 家 × 62 字段主表（UTF-8-BOM，Excel 可直接打开） |
| `out/出海意愿TOP50.csv` | 按 OEI 排序 |
| `out/出海纠纷风险TOP50.csv` | 按 ODR 排序 |
| `out/海外信用TOP50.csv` | 按 OCC 排序 |
| `out/分类汇总.csv` | 战略/风险等级/信用分层/置信度分布 |
| `out/校验结果.json` | 收敛效度 AUC、分位数、计数、战略均值、制裁命中 |

## 依赖的输入数据（均在 `数据存储模块/raw/`）

`ds_f10_org`、`ds_f10_region`、`ds_cninfo_doc`、`ds_gleif_lei_ashare`、`ds_un_sanctions`，
`ds_cninfo_legal_risk`、`ds_cninfo_ip_signals`、`ds_cninfo_overseas_signals`，
以及官方专项平台 `ds_pccz_bankruptcy`（破产重整）、`ds_rmfysszc_auction`（司法拍卖）、
`ds_csrc_penalties`（证监会行政处罚）、`ds_sse_regulatory`（上交所监管措施）。

## 核心字段（主表）

- `oei` / `oei_behavior` / `oei_revenue` / `oei_deal` / `oei_lei` / `oei_ip` / `oei_scale`
- `strategy`（6 类）+ `strategy_flags`（多标签）
- `odr` / `odr_level` / `legal_events` / `severe_events` / `overseas_linked_legal_events` / `severe_types`
- `pccz_direct_events` / `pccz_related_events` / `pccz_types` / `pccz_latest_date`（官方破产重整）
- `auction_events` / `auction_equity_events` / `auction_latest_date`（官方司法拍卖，仅股权类计分）
- `csrc_penalties` / `csrc_latest_date`（证监会行政处罚，按摘要公司全称归属）
- `sse_measures` / `sse_latest_date` / `sse_measure_types`（上交所监管措施/纪律处分）
- `occ` / `occ_tier` / `overseas_ratio` / `overseas_income_yuan` / `lei_status` / `sanctions_hit`
- `confidence` / `missing`

## 运行

```bash
python 数据分析模块/分析产物/企业出海识别/build_enterprise_scores.py
```
（依赖的数据已落盘，无需联网；若要刷新公告信号，先跑 `数据获取模块/data_expansion/ds_cninfo_*/fetch_*.py`。）
