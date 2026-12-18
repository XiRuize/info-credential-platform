# INTAKE · ds_safe_crossborder_region（给采集工程智能体 B）

> 接入申请包。我只落原始件与归一化记录，**没有改任何库、没有跑 build/verify**。

## 1. 基本与落盘

| 项 | 值 |
|---|---|
| dataset_id | `ds_safe_crossborder_region` |
| 名称 | 国家外汇管理局·银行代客涉外收付款（分地区，月度） |
| 发布方 | 国家外汇管理局 |
| 原始路径 | `数据存储模块/raw/ds_safe_crossborder_region/` |
| 代码路径 | `数据获取模块/data_expansion/ds_safe_crossborder_region/` |
| 记录数 | **71,712** 行（`records.jsonl`，66.6 MB） |
| 原件 | 9 个文件，合计 1.71 MB（7 个年度分地区 xlsx + 1 个时间序列 .xls + 1 个页面留档） |
| dir_sha256 | `a515cfb52de05fae…`（完整值见 `_manifest.json`） |
| captured_at | 2026-12-16T17:23:50+08:00 |
| as_of | 2026-11（最新月表；数据覆盖 2020-01 ~ 2026-11） |
| confidence | 高（一手官方分地区统计表） |
| license/TOS | 政府公开统计数据，注明来源可引用；无个人信息 |

文件清单与逐文件 sha256：`数据存储模块/raw/ds_safe_crossborder_region/_manifest.json.files[]`。

## 2. 字段与主键

`records.jsonl` 每条：

```json
{
  "record_id": "CB_<sha256前20>",          // 主键：sha256(dataset_id|period|region|item_path)
  "dataset_id": "ds_safe_crossborder_region",
  "source_url": "…/2026xxx.xlsx",          // 该年附件原始 URL（非首页）
  "captured_at": "2026-12-16T17:23:50+08:00",
  "as_of": "2026-01",                      // = period
  "raw_ref": "originals/2026_region.xlsx#1月!A7",   // 文件!工作表!行号，可直接翻到原件
  "raw_sha256": "d50fe825…",               // 所属原件 sha256
  "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
  "title": "2026-01 广东 收入 1.1货物贸易 = 482.813577 亿美元",
  "fields": {
    "period": "2026-01", "year": 2026, "month": 1,
    "region": "广东", "region_raw": "广东",
    "section": "收入",                      // 收入 | 支出 | 收支差额
    "item": "1.1货物贸易",
    "item_path": "收入 > 1.经常账户 > 1.1货物贸易",
    "value": 482.813577, "unit": "亿美元",
    "source_sheet": "1月"
  },
  "confidence": "高", "is_estimate": false,
  "notes": "国家外汇管理局分地区表；口径为办理业务的银行所在地，非企业注册地"
}
```

- **去重规则**：`(period, region, item_path)` 唯一；同一键重复出现时只保留第一条。
- **层级重建**：按表内编号（`1.` / `1.1`）与 `其中` / `（一）` 前缀判层，不依赖缩进（源表缩进不可靠）。
- **值域**：单位统一亿美元，保留原始 6 位小数；`section` 只有三段；`item_path` 共 24 条（8 项 × 3 段）。

## 3. 与 company（6,193 家）的 join

- **不能直接 join 企业**：本数据集无企业标识，粒度是「地区 × 月 × 项目」。`company_hint` 全部为空是如实反映，**不要编造匹配**。
- 可行的两级用法：
  1. **省名对齐**：`fields.region` ↔ `company.province`（master 库省份为「广东」「北京」这种短名，与本数据的 `region` 同形，已归一为去「省/市」后缀）。命中率：6,193 家中 `province` 非空者可 100% 对到 31 省之一；但**单列市（大连/宁波/厦门/青岛/深圳）在 company 里属于辽宁/浙江/福建/山东/广东**，若要按单列市对齐需自行从 `reg_address` 反推，属未验证事项。
  2. **区域权重**：把「该省 收入/支出 中 1.1货物贸易 + 1.2服务」当作该省跨境结算活跃度，作为 `need_score` 的区域乘数（0.8–1.2 区间），**不要**把它当成该省企业的实际结算额。

## 4. 建议落库

- **建议层**：`05_intel`（作为 `need_score` 的区域校准锚点），新表建议 `region_crossborder_flow`
  （`period, region, section, item_path, value, unit, record_id`，主键 `(period, region, item_path)`），并对每个
  `(period, region, section, item_path)` 生成 1 条 `evidence`。
  次选：`07_market`，如果 B 侧把区域市场容量统一放在市场域。
- **evidence 映射**：
  - `excerpt` 取 `title` 列（含期间、地区、段落、项目、值，可读可核）；
  - `content_sha256` = `raw_sha256`（原始 xlsx 的 sha256），**不要**对 excerpt 再算哈希；
  - `source_url` 用记录里的 xlsx URL；`captured_at`、`as_of` 直接用记录值；`reliability` = `confidence`。
- 若只想要年度/季度粒度，请在 B 侧聚合，**不要回写本数据集**。

## 5. 样例（完整 5 条见 `samples.jsonl`）

| period | region | item_path | value(亿美元) | raw_ref |
|---|---|---|---|---|
| 2026-01 | 广东 | 收入 > 1.经常账户 > 1.1货物贸易 | 482.813577 | 2026_region.xlsx#1月!A7 |
| 2026-01 | 广东 | 收入 > 2.资本和金融账户 | 70.405803 | 2026_region.xlsx#1月!A10 |
| 2020-01 | 北京 | 支出 > 2.资本和金融账户 > 其中：直接投资 | 31.627320 | 2020_region.xlsx#1月!A21 |
| 2020-01 | 北京 | 支出 > 2.资本和金融账户 > 证券投资 | 119.298224 | 2020_region.xlsx#1月!A22 |

## 6. 已知限制 / 合规 / 误读警告

1. **最大误读风险**：把某省数值当成「该省企业的跨境业务量」。表注写明口径是**办理业务的银行所在地**，
   资金归集地（上海、深圳、北京）会显著高估、制造地会低估。只能当区域热度刻度。
2. **单列市不相交**：辽宁不含大连、浙江不含宁波、福建不含厦门、山东不含青岛、广东不含深圳。全省口径必须自行加总。
3. **2026 年只有 1–11 月**，跨年比较请用同月或累计（累计需自行按月加总，本数据集未提供累计表）。
4. 收入/支出/差额 与 经常账户+资本金融账户 之和不等，是官方口径差异（限额下免申报），**不要做平衡修正**。
5. `originals/timeseries.xls` 为 BIFF8 国家口径时序，仅留档未解析；如需国家总量，另建 dataset。
6. 合规：政府公开数据、无个人信息、无登录态；重跑请保持串行、单源并发 ≤8。