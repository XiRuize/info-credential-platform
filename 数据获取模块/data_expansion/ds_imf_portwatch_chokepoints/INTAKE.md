# INTAKE · ds_imf_portwatch_chokepoints（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_imf_portwatch_chokepoints` |
| 路径 | `platform/raw/ds_imf_portwatch_chokepoints/`（41 页原件） |
| 记录数 | **81,312**（records 91.24 MB） |
| dir_sha256 | `74e43ca94c37c75a…` |
| as_of | 2026-12-13（数据发布滞后，非抓取日） |
| license | IMF PortWatch，CC BY 4.0 口径 |

## 2. 主键与字段
- 主键：`(fields.chokepoint_id, fields.date)`；`record_id = CHK_<hash>`
- 数值列：`n_container / n_dry_bulk / n_general_cargo / n_roro / n_tanker / n_cargo / n_total`（艘次）
  与 `capacity_container / capacity_dry_bulk / capacity_general_cargo / capacity_roro / capacity_tanker / capacity_cargo / capacity`（载重吨）

## 3. 建议落库
- **建议层**：`04_signal`（航线/中断信号）或新建 `logistics` 类表。建议表名 `sea_chokepoint_daily`：
  `chokepoint_id, chokepoint_name, date, n_total, n_container, n_tanker, capacity, record_id`
  （其余船型列可按需保留，全量 17 列会让表很宽）
- 派生指标（建议 B 侧建视图，不要回写原始表）：
  - `z = (n_total - rolling_mean_90d) / rolling_std_90d` → 韧性异常；
  - `container_share = n_container / n_total` → 货类结构变化（如红海绕行时集装箱占比下降）。
- evidence：`excerpt` 取 `title`；`content_sha256` = 所属页文件 `raw_sha256`。

## 4. 样例（完整 5 条见 `samples.jsonl`）
| chokepoint | date | n_total | n_container | capacity(吨) |
|---|---|---|---|---|
| 见 samples.jsonl（取最新一天 5 个卡口） | 2026-12-13 | — | — | — |

## 5. 使用注意
1. **别把卡口当港口**：苏伊士/巴拿马是通道，不能与港口吞吐同表排名。
2. 艘次与吨位两套口径不要混算；算"通过货量"用 capacity。
3. 2019 年起序列有疫情、长赐号、红海绕行三个结构断点，算基线必须分段。
4. 体积大：若只服务近 3 年分析，建议入库时按 `date >= '2024-01-01'` 裁剪，并在 `notes` 里保留裁剪口径。