# INTAKE · ds_chinamoney_funding_cost（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_chinamoney_funding_cost` |
| 路径 | `platform/raw/ds_chinamoney_funding_cost/`（8 个 JSON 原件） |
| 记录数 | **13,896**（SHIBOR 13,872 + LPR 24）；records 10.64 MB |
| dir_sha256 | `6a4981811d06274f…` |
| as_of | 2026-12-17 |
| license | 公开行情，注明来源 |

## 2. 主键与字段
- 主键：`(fields.series, fields.tenor, fields.date)`
- 值：`fields.rate_pct`（百分数）

## 3. 建议落库
- **建议层**：`05_intel`（作为 `need_score` / 定价参考的宏观锚）或新建 `rate` 类表。建议表名 `cny_funding_rate`：
  `series, tenor, date, rate_pct, frequency, quote_type, record_id`，主键 `(series, tenor, date)`
- 派生（视图层，不回写）：
  - `term_spread = rate(1Y) − rate(ON)` → 期限利差；
  - `lpr_shibor_gap = LPR(1Y) − SHIBOR(1Y)` → 贷款定价与同业资金的差；
  - 赊销成本：`货值 × rate(匹配期限) × 账期/360`。
- evidence：`excerpt` 取 `title`（"SHIBOR 1Y 2026-12-16 = 1.4129%"）；`content_sha256` = 对应年度 JSON 的 `raw_sha256`。

## 4. 样例（完整 5 条见 `samples.jsonl`）
| series | tenor | date | rate_pct |
|---|---|---|---|
| SHIBOR | ON | 2026-12-16 | 1.2560 |
| SHIBOR | 1Y | 2026-12-16 | 1.4129 |
| LPR | 1Y | 2026-12-17 | 3.00 |
| LPR | 5Y | 2026-12-17 | 3.50 |

## 5. 使用注意
1. **LPR 只有 24 行（近 1 年）**，做长周期分析必须补历史源，别在图上画成"2020 年以来 LPR"。
2. `rate_pct` 是百分数，不是小数——算利息时记得 `/100`。
3. 账期不是标准期限时要插值，并标 `is_estimate=true`。
4. 不要把 SHIBOR 当"企业融资成本"：它只是银行间报价，企业实际成本 = 基准 + 点差 + 担保费。