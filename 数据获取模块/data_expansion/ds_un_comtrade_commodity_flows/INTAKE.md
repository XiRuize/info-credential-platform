# INTAKE · ds_un_comtrade_commodity_flows（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_un_comtrade_commodity_flows` |
| 路径 | `数据存储模块/raw/ds_un_comtrade_commodity_flows/`（32 个 JSON 原件） |
| 记录数 | **848**（2018–2025 年度 + 2024 月度 + 伙伴 + 供给国出口） |
| dir_sha256 | `2bb69d01e8392370…` |
| as_of | 2025 |
| license | UN Comtrade 公开数据，注明来源 |

## 2. 主键与字段
- 主键：`(reporter, hs6, flow, partner, period)`；`record_id = TRF_<hash>`
- 关键字段：`value_usd / net_wgt_kg / qty / qty_unit / unit_value_usd_t / flow / freq / partner`

## 3. 建议落库
- **建议层**：`07_market`（贸易流）或 `04_signal`（异常信号）。建议表名 `commodity_trade_flow`：
  `reporter, partner, hs6, flow, freq, period, value_usd, net_wgt_kg, unit_value_usd_t, record_id`
- 派生视图（建议 B 侧建，不要回写）：
  - `partner_share`：某商品某年按伙伴份额 + HHI；
  - `uv_vs_benchmark`：`unit_value_usd_t` 与 `commodity_price_monthly` 的比值 → 运保费+品质差；
  - `seasonality`：`freq='M'` 的月度值与三年同月均值比；
  - `anomaly_z`：`(value − rolling_median_12m) / rolling_std`。
- evidence：`excerpt` 取 `title`；`content_sha256` = 对应查询响应的 `raw_sha256`。

## 4. 样例（完整 5 条见 `samples.jsonl`）
| 报告国 | 商品 | 流向 | 伙伴 | 2024 价值 | 单位价值 |
|---|---|---|---|---|---|
| China | 原油 270900 | M | World | 6,504 亿美元 | 587.8 USD/t |
| China | 大豆 120190 | M | Brazil | — | — |
| Australia | 铁矿石 260111 | X | World | — | — |

## 5. 使用注意
1. **进口 CIF / 出口 FOB**：不要用进口额减出口额当贸易顺差，会把运保费算进去。
2. **铁矿 `netWgt=0`**：中国不报铁矿净重，单位价值无解，别用价值/0 或补 0。
3. **月度只有约 7 个月**：做季节性时先确认该月是否有数据，缺月不要插值成 0。
4. **伙伴 0 = World**：入库时 `partner_code=0` 必须保留，别被 `OR ""` 之类的判空逻辑吃掉。
5. 俄罗斯不报送、香港不报再出口：这两块缺口不要用其他国家的数推算。
6. 预览接口 1 请求 1 期间，扩表时保持 2.5 秒以上间隔，否则 429。