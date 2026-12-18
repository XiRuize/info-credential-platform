# INTAKE · ds_sse_freight_index（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_sse_freight_index` |
| 路径 | `数据存储模块/raw/ds_sse_freight_index/`（2 个 HTML 原件） |
| 记录数 | **28**（CCFI 13 项 × 2 期 + SCFI 综合 × 2 期） |
| dir_sha256 | `a687dc3a9b85e4f9…` |
| as_of | 2026-12-11 |
| license | 交易所公开指数，注明出处；版权归上海航运交易所 |

## 2. 主键与字段
- 主键：`(fields.index_type, fields.route, fields.period)`
- `point_type`：`cur` 本期 / `prev` 上期（同一期两条值不同，`period` 不同）
- `route` 为英文规范键：`EUROPE SERVICE`、`W/C AMERICA SERVICE`、`COMPREHENSIVE INDEX` …

## 3. 建议落库
- **建议层**：`07_market` 或 `04_signal`。建议表名 `freight_index`：
  `index_type, route, period, value, unit, section, weight_pct, change, point_type, record_id`，
  主键 `(index_type, route, period, point_type)`
- **强烈建议挂周更调度**（`--append`），否则本表永远是 2 个时点。
- evidence：`excerpt` 取 `title`（"CCFI EUROPE SERVICE 2026-12-11 = 1891.75"）；`content_sha256` = 对应 HTML 的 `raw_sha256`。

## 4. 样例（完整 4 条见 `samples.jsonl`）
| index_type | route | period | value |
|---|---|---|---|
| SCFI | COMPREHENSIVE INDEX | 2026-12-11 | 3715.63 |
| CCFI | COMPREHENSIVE INDEX | 2026-12-11 | 1917.29 |
| CCFI | EUROPE SERVICE | 2026-12-11 | 1891.75 |
| CCFI | W/C AMERICA SERVICE | 2026-12-11 | 1661.35 |

## 5. 使用注意（直接影响结论对错）
1. **不要把 CCFI 当美元运价**：它是 1998=1000 的指数点；单箱美元成本要用 SCFI 分航线（本数据集为空）或付费源。
2. **SCFI 分航线查不到值**：写 `WHERE index_type='SCFI' AND route='EUROPE SERVICE'` 会得到 0 行，不是 bug。
3. **历史只有 2 期**：累积到 ≥12 期前，任何"运价趋势/弹性"结论都不成立。
4. 与 PortWatch 无外键，需人工建「航线 → 起运港/目的港/卡口」映射（例：`EUROPE SERVICE → 上海/宁波 → 苏伊士 → 鹿特丹/汉堡`）。