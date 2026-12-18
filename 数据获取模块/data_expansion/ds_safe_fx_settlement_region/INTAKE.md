# INTAKE · ds_safe_fx_settlement_region（给采集工程智能体 B）

## 1. 基本与落盘

| 项 | 值 |
|---|---|
| dataset_id | `ds_safe_fx_settlement_region` |
| 名称 | 国家外汇管理局·银行结售汇（分地区，月度与当年累计） |
| 发布方 | 国家外汇管理局 |
| 原始路径 | `数据存储模块/raw/ds_safe_fx_settlement_region/` |
| 代码路径 | `数据获取模块/data_expansion/ds_safe_fx_settlement_region/` |
| 记录数 | **79,056** 行（`records.jsonl`，77.2 MB） |
| 原件 | 9 个文件，合计 1.43 MB（7 个年度分地区 xlsx + 1 个时间序列 xlsx + 1 个页面留档） |
| dir_sha256 | `daae8a0fa39452f4…`（完整值见 `_manifest.json`） |
| captured_at | 2026-12-16T17:23:53+08:00 |
| as_of | 2026-CUM（2026-12-15 发布；覆盖 2020-01 ~ 2026-11 + 各年累计） |
| confidence | 高（一手官方分地区统计表） |
| license/TOS | 政府公开统计数据，注明来源可引用；无个人信息 |

## 2. 字段与主键

在 `ds_safe_crossborder_region` 的字段基础上多两个：

- `fields.is_cumulative`：`true` 表示当年累计表（`period=YYYY-CUM`、`month=null`）；
- `section`：`结汇 | 售汇 | 差额`（2020/2021 年源表只发布 结汇/售汇，无 差额）。

- **主键**：`record_id = FX_<sha256(dataset_id|period|region|item_path) 前20>`，去重键 `(period, region, item_path)`。
- `item_path` 共 27 条（9 项 × 3 段）；`(一）银行自身`/`(二）银行代客` 为无编号小段，按一级处理。
- 行数结构：2022–2025 各 12,636 = 13 表 × 36 地区 × 27 项；2020/2021 各 8,424（缺差额段）；2026 为 11,664（11 月 + 累计）。

## 3. 与 company（6,193 家）的 join

- 同 `ds_safe_crossborder_region`：**无企业标识，不能直接 join**；只能按 `region ↔ company.province` 做区域对齐。
- 建议用法（比涉外收付款更贴产品线）：
  - `结汇 > (二）银行代客 > 1.1货物贸易` ÷ `售汇 > (二）银行代客 > 1.1货物贸易` ≈ 该省贸易项下的**结汇/售汇偏向**，
    可用于「外汇避险产品线」的区域定价与客户筛选权重；
  - `差额`（= 结汇 − 售汇）为官方口径，直接用，不要重算；
  - `(一）银行自身` 是银行自营，**做客户需求时必须剔除**。
- 未验证事项：省级「货物贸易结售汇 / 货物贸易涉外收付款」的比值是否稳定（可用于校验口径一致性），留给 B 侧或 C 侧做。

## 4. 建议落库

- **建议层**：`05_intel`，新表 `region_fx_settlement`（`period, region, section, item_path, value, unit, is_cumulative, record_id`）；
  与 `region_crossborder_flow` 并列为两条区域锚线（结算 vs 兑换）。
- **evidence 映射**：`excerpt` 取 `title`（含期间/地区/段落/项目/值）；`content_sha256` = `raw_sha256`（原始 xlsx 哈希）；
  `source_url` 用记录内 xlsx URL；`reliability` = `confidence`。
- 若只做年度锚点，请在 B 侧聚合，勿回写。

## 5. 样例（完整 5 条见 `samples.jsonl`）

| period | region | item_path | value(亿美元) | raw_ref |
|---|---|---|---|---|
| 2026-11 | 浙江 | 结汇 > 1.经常项目 > 1.1货物贸易 | 317.912700 | 2026_region.xlsx#2026年11月（按美元）!A9 |
| 2026-11 | 浙江 | 售汇 > 1.经常项目 > 1.1货物贸易 | 78.070600 | 2026_region.xlsx#2026年11月（按美元）!A19 |
| 2026-11 | 浙江 | 差额 > 1.经常项目 > 1.1货物贸易 | 239.842100 | 2026_region.xlsx#2026年11月（按美元）!A29 |
| 2026-CUM | 上海 | 结汇 > 2.资本与金融项目 > 其中:  直接投资 | 99.158800 | 2026_region.xlsx#2026年累计（按美元）!A13 |

## 6. 已知限制 / 合规 / 误读警告

1. **累计表不可与月度表相加**：`is_cumulative=true` 是 1 月至该月的累计值。
2. **2020/2021 没有「差额」段**，对应 8,424 行；若需三段齐备，请自行 `结汇 − 售汇` 并标注 `derived=true`，
   不要与本数据集的官方差额混用。
3. 地区口径同上：按办理业务的银行所在地归集，不是企业注册地；单列市与所属省不相交。
4. 银行自身 vs 银行代客必须区分，混用会显著高估客户侧需求。
5. `originals/timeseries.xlsx`（国家口径时序）仅留档未解析。
6. 合规：政府公开数据、无个人信息、无登录态。