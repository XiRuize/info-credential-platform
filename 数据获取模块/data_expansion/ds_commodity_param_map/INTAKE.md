# INTAKE · ds_commodity_param_map（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_commodity_param_map` |
| 路径 | `数据存储模块/raw/ds_commodity_param_map/` |
| 记录数 | **23**（12 个商品组 × 1~4 条基准系列） |
| dir_sha256 | `6a023652b853f1ef…` |
| 性质 | **人工口径表**（`is_manual=true`），非抓取数据；已对两个上游数据集做校验 |
| license | 自建；引用系列名属 World Bank（CC BY 4.0），HS 属 UN Comtrade |

## 2. 字段
`commodity_key / name_zh / name_en / hs6[] / pink_sheet_series / series_unit / quote_basis /
unit_conversion / grade_pairs[] / tradable_gaps / is_manual`

## 3. 建议落库
- **建议层**：作为**维表**放 `01_master` 的 `dim_` 系列，或 `07_market`。建议表名 `dim_commodity`：
  `commodity_key PK, name_zh, name_en, hs6_csv, quote_basis, unit_conversion, is_manual`
  ＋ `dim_commodity_series(commodity_key, pink_sheet_series, series_unit)`（一对多）
  ＋ `dim_commodity_grade_pair(commodity_key, grade_a, grade_b, meaning)`（便于算价差）
- **不要**给它生成 evidence 行：它是维表，不是证据。若要留痕，只留 `_manifest.dir_sha256`。
- 与另两个表的 join：`pink_sheet_series → commodity_price_monthly.series`、`hs6 → commodity_trade_flow.hs6`。

## 4. 样例
```
commodity_key=crude_oil  hs6=270900  series=Crude oil, Brent  unit=$/bbl
   quote_basis=FOB 产地基准（Brent=北海即期）
   conversion=1 公吨 ≈ 7.33 桶（6.9–7.9 随 API 浮动）
   grade_pairs=[Brent vs Dubai: 轻质低硫 vs 中质含硫]
```

## 5. 使用注意（会直接影响金额）
1. **换算系数是近似值**：用 7.33 桶/吨把 $/bbl 换成 $/t，与海关单位价值对比时会有 5% 级别的系统性偏差，
   结论必须写"约"，不能写成精确数。
2. **铜矿砂没有基准价**：`series` 为空，用精铜价近似会**高估**铜矿价值（矿含铜量通常 20–30%）。
3. **铁矿是 $/dmtu**：乘品位才是吨价，漏乘会把铁矿价格算成 1/62。
4. 本表人工维护；扩充商品或改换算系数必须同步更新 `run_notes.md` 与 `工作日志.md`，否则下游无法复现。