# INTAKE · ds_wb_lpi（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_wb_lpi` |
| 路径 | `数据存储模块/raw/ds_wb_lpi/`（6 个维度 JSON） |
| 记录数 | **1,092**（6 维度 × 182 国家/地区） |
| dir_sha256 | `a5999a80ae240e08…` |
| as_of | 2022 |
| license | World Bank，CC BY 4.0 |

## 2. 主键与字段
- 主键：`(fields.indicator_code, fields.country_iso3, fields.year)`
- 字段：`score`（1–5）、`indicator`（中文维度名）、`country`（英文国名）

## 3. 建议落库
- **建议层**：`07_market`（国别市场画像）或 `05_intel`。建议表名 `country_logistics_score`：
  `country_iso3, year, indicator_code, score, record_id`，主键 `(country_iso3, year, indicator_code)`；
  另建宽表视图 `country_lpi_wide`（每国一行、6 列）。
- 与港口表 join：`country_iso3 = ds_imf_portwatch_ports.iso3`。
- evidence：`excerpt` 取 `title`；`content_sha256` = 对应维度 JSON 的 `raw_sha256`。

## 4. 样例（6 条见 `samples.jsonl`）
| 国家 | 维度 | 2022 分值 |
|---|---|---|
| CHN | 总体 | 3.70 |
| SGP | 总体 | 4.30 |
| DEU | 总体 | 4.10 |

## 5. 使用注意
1. **只有 2022 一期**：做"物流改善趋势"必须等 2024/2026 版发布，不能拿单期当趋势。
2. 缺「国际货运」维度：需要该维度时另行找源，不要用其他维度替代。
3. LPI 是主观指数（问卷+货代评估），只能做国别横向比较，**不能当物流成本**（成本要看运费与关税）。
4. 与港口/卡口结合时注意：LPI 是国家层面，港口是节点层面，粒度不同。