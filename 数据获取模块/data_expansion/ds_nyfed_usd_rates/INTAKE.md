# INTAKE · ds_nyfed_usd_rates（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_nyfed_usd_rates` |
| 路径 | `数据存储模块/raw/ds_nyfed_usd_rates/`（2 个 JSON） |
| 记录数 | **3,983**（SOFR 1,986 / EFFR 1,997） |
| dir_sha256 | `054ab822871f58fd…` |
| as_of | 2026-12-15 |
| license | 美联储公开数据，注明来源 |

## 2. 主键与字段
- 主键：`(fields.series, fields.date)`
- 关键字段：`rate_pct`、`p1/p25/p75/p99`、`volume_bn_usd`

## 3. 建议落库
- **建议层**：`05_intel` 或与 SHIBOR 同表。建议表名 `usd_funding_rate`：
  `series, date, rate_pct, p25, p75, volume_bn_usd, record_id`，主键 `(series, date)`
- 派生（视图）：`cny_usd_gap = SHIBOR(1M) − SOFR`，并标 `approx=true`（期限不匹配）。
- evidence：`excerpt` 取 `title`；`content_sha256` = 对应 JSON 的 `raw_sha256`。

## 4. 样例（4 条见 `samples.jsonl`）
| series | date | rate_pct |
|---|---|---|
| SOFR | 2026-12-15 | 4.20 |
| EFFR | 2026-12-15 | 4.14 |

## 5. 使用注意
1. **SOFR 与 EFFR 不可混用**：前者有担保、后者无担保，差 5–10bp 是常态。
2. 只有隔夜：算 3M/6M 融资成本必须显式说明"以隔夜近似"，或另接 Term SOFR。
3. 与 SHIBOR 做利差时，**期限必须对齐或标注近似**，否则会得出"中国资金成本比美国低 X%"这种错结论。