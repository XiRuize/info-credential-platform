# INTAKE · ds_wb_commodity_prices（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_wb_commodity_prices` |
| 路径 | `数据存储模块/raw/ds_wb_commodity_prices/`（2 个 xlsx 原件） |
| 记录数 | **50,587**（71 个商品/等级 × 1960M01–2026M11） |
| dir_sha256 | `b56115e933658501…` |
| as_of | 2026M11 |
| license | World Bank，CC BY 4.0（需署名） |

## 2. 主键与字段
- 主键：`(fields.commodity, fields.period)`；`record_id = CM_<hash>`
- 字段：`commodity / unit / period / year / month / value / currency / price_basis`
- `commodity` 是**带等级的系列名**（如 `Crude oil, Brent`、`Coal, South African **`），join 前请 strip ` **`

## 3. 建议落库
- **建议层**：`07_market` 或新建 `commodity` 类表。建议表名 `commodity_price_monthly`：
  `series, unit, period, value, record_id`，主键 `(series, period)`；另建视图 `commodity_grade_spread`：
  `spread = price(等级A) − price(等级B)`
- evidence：`excerpt` 取 `title`；`content_sha256` = monthly xlsx 的 `raw_sha256`。

## 4. 样例（完整 6 条见 `samples.jsonl`）
| period | 系列 | 值 | 单位 |
|---|---|---|---|
| 2024M01 | Crude oil, Brent | 80.2 | $/bbl |
| 2024M01 | Crude oil, Dubai | 78.9 | $/bbl |
| 2024M01 | Wheat, US HRW / SRW | — | $/mt |
| 2024M01 | Iron ore, cfr spot | — | $/dmtu |

## 5. 使用注意（直接决定算得对不对）
1. **单位必须逐系列读**：`$/dmtu`（铁矿）、`$/bbl`（原油）、`$/mmbtu`（天然气）、`$/troy oz`（金银）不能混算。
2. **铁矿换吨价**：美元/吨 = `$/dmtu × 品位`（62% → ×62）。
3. **这里没有"到岸价"**：与 Comtrade 单位价值相比，差额是运保费+关税+品质升贴水，不要当成"数据错误"。
4. 只有名义美元价；做长周期真实价格需另接 real 系列。