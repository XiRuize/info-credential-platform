# INTAKE · ds_safe_cny_parity（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_safe_cny_parity` |
| 路径 | `数据存储模块/raw/ds_safe_cny_parity/`（8 个按年 HTML） |
| 记录数 | **47,086**（25 币种 × 1,883 交易日） |
| dir_sha256 | `1d0378e42c974fe8…` |
| as_of | 2026-12-17 |
| license | 政府公开数据，注明来源 |

## 2. 主键与字段
- 主键：`(fields.date, fields.currency)`；`record_id = FX_<hash>`
- 关键字段：`quote_per_100`（原文，每 100 外币兑人民币）、`cny_per_unit`（= quote/100）

## 3. 建议落库
- **建议层**：`05_intel`（宏观锚）或新建 `market` 类表。建议表名 `fx_central_parity`：
  `date, currency_cn, currency_iso, quote_per_100, cny_per_unit, record_id`，主键 `(date, currency_iso)`。
- **必须做币种映射**：`美元→USD, 欧元→EUR, 日元→JPY, 港元→HKD, 英镑→GBP, 澳元→AUD, 新西兰元→NZD,
  新加坡元→SGD, 瑞士法郎→CHF, 加元→CAD, 林吉特→MYR, 卢布→RUB, 兰特→ZAR, 韩元→KRW, 迪拉姆→AED,
  里亚尔→SAR, 福林→HUF, 兹罗提→PLN, 丹麦克朗→DKK, 瑞典克朗→SEK, 挪威克朗→NOK, 里拉→TRY,
  比索→MXN, 泰铢→THB, 澳门元→MOP`（以实际 25 个为准）。
- evidence：`excerpt` 取 `title`；`content_sha256` = 对应年度 HTML 的 `raw_sha256`。

## 4. 样例（4 条见 `samples.jsonl`，2026-12-17）
| 币种 | quote_per_100 | cny_per_unit |
|---|---|---|
| 美元 | 670.87 | 6.7087 |
| 欧元 | 716.70 | 7.1670 |
| 日元 | 4.1427 | 0.041427 |
| 英镑 | 857.33 | 8.5733 |

## 5. 使用注意
1. **量级**：日元/韩元是每 100 单位报价，`cny_per_unit` 已换算，直接用这个字段。
2. **中间价 ≠ 成交价**：做成本模型时用中间价会低估 0.3–1% 的购汇成本。
3. 非交易日无记录：按日对齐时不要用 0 填充，用前值结转并标注。
4. 与 `ds_chinamoney_funding_cost`（SHIBOR/LPR）按 `date` 对齐，可算本外币利差。