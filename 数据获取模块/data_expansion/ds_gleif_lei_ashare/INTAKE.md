# INTAKE · ds_gleif_lei_ashare（给采集工程智能体 B）

## 1. 基本与落盘

| 项 | 值 |
|---|---|
| dataset_id | `ds_gleif_lei_ashare` |
| 名称 | GLEIF 法人识别编码（LEI）· A 股 6,155 家定向匹配 |
| 发布方 | GLEIF（Golden Copy 2026-12-16） |
| 原始路径 | `数据存储模块/raw/ds_gleif_lei_ashare/`（`originals/responses/*.json` 共 5,896 份） |
| 代码路径 | `数据获取模块/data_expansion/ds_gleif_lei_ashare/` |
| 记录数 | **2,009** 行（`records.jsonl`，2.8 MB）+ `coverage.jsonl` 6,155 行 |
| 原件 | 5,896 份响应，约 8.35 MB（875 万字节） |
| dir_sha256 | `c644a39a4828929d…`（完整值见 `_manifest.json`） |
| captured_at | 逐条取响应落盘时间（2026-12-16 16:46 ~ 17:21 +08:00） |
| as_of | 逐条取 `registration_last_update`（该 LEI 登记状态截至日） |
| confidence | 高 |
| license/TOS | **CC0 1.0**（公共领域），可商用、可再分发；建议保留 GLEIF 署名 |

## 2. 字段与主键

`records.jsonl`：

```json
{
  "record_id": "LEI_<sha256(dataset_id|credit_code|lei) 前20>",
  "dataset_id": "ds_gleif_lei_ashare",
  "source_url": "…lei-records?filter[entity.registeredAs]=91440300192185379H&page[size]=5",
  "captured_at": "2026-12-16T16:46:51+08:00",
  "as_of": "2022-03-01",                    // registration_last_update
  "raw_ref": "originals/responses/91440300192185379H.json#data[lei=300300B0014H14403084]",
  "raw_sha256": "4cd2babd…",
  "company_hint": {"name": "平安银行股份有限公司", "secucode": "000001.SZ",
                   "unified_social_credit_code": "91440300192185379H"},
  "title": "平安银行股份有限公司（000001.SZ）LEI=300300B0014H14403084 状态=ACTIVE",
  "fields": {"lei": "...", "legal_name_zh": "...", "legal_name_en": "...", "registered_as": "...",
             "jurisdiction": "CN", "legal_form_id": "ECAK", "entity_category": "GENERAL",
             "entity_status": "ACTIVE", "entity_created": "2013-12-07",
             "registration_status": "ISSUED", "registration_initial": "...", "registration_last_update": "...",
             "legal_city": "SHENZHEN", "legal_region": "CN-GD", "legal_country": "CN",
             "hq_city": "SHENZHEN", "hq_country": "CN", "managing_lou": "655600IJ8LS3CCDA4421",
             "province": "广东", "industry_l1": "金融"},
  "confidence": "高", "is_estimate": false,
  "notes": "GLEIF Golden Copy；中国注册机构 RA000092；registeredAs 即统一社会信用代码"
}
```

- **主键**：`record_id`（`lei` 全局唯一，可另建唯一索引）；一个公司可能有多条 LEI（重复登记/历史迁移），故 `(credit_code, lei)` 唯一。
- **覆盖台账** `coverage.jsonl`：一行一个 `secucode`，`status ∈ {matched, no_lei, no_response}`、`hits`、`captured_at`。
  **`no_lei` 是负证据，建议入库**（用于回答「这家公司有没有 LEI」），不要丢弃。

## 3. 与 company（6,193 家）的 join

- **最优 join**：`records.fields.registered_as = company.credit_code`，**精确、无模糊匹配**。
  - 实测：6,155 个查询行对应 **5,896 唯一信用代码**（259 个代码下挂多个证券代码，A/B 股同一法人），
    命中 **1,995 行 / 1,955 唯一代码** ⇒ 以公司计 **命中率 32.4%**。
  - 建议在 `company` 上新增三列：`has_lei`(0/1)、`lei_issued`(0/1，是否有 `registration_status=ISSUED`)、`lei_first_created`(date)。
    实测只有 **143 家** 有 `ISSUED`，1,812 家仅有过期 LEI。
- **不要**按公司名 join：存在 `名称(集团)`/`股份`/英文名差异，按名称匹配会引入误判。

## 4. 建议落库

- **建议层**：`01_master`
  - 主表：`company` 增列 `has_lei`、`lei_issued`、`lei`（多 LEI 时取 `ISSUED` 优先、其次最新 `last_update`）；
  - 明细：新表 `company_lei`（`company_id, lei, registered_as, legal_form_id, entity_status, registration_status,
    entity_created, legal_city, legal_country, hq_country, last_update, record_id`），主键 `(company_id, lei)`；
  - 每条 LEI 生成 1 条 `evidence`；`no_lei` 可生成 1 条「查无登记」的 evidence（`excerpt` 用 `coverage` 行）。
- **evidence 映射**：`excerpt` 取 `title`（公司名 + secucode + LEI + 状态）；`content_sha256` = `raw_sha256`（该份响应哈希）；
  `source_url` 用查询 URL；`reliability` = `confidence`；`captured_at` / `as_of` 用记录值。
- **04_signal** 若要用作「跨境活跃度」信号，请用 `lei_issued=1`，**不要**用 `has_lei`（见下）。

## 5. 样例（完整 6 条见 `samples.jsonl`）

| secucode | 公司 | LEI 状态 | 成立日 | 总部 |
|---|---|---|---|---|
| 000001.SZ | 平安银行股份有限公司 | ACTIVE / **ISSUED** | 2013-12-07 | CN |
| 001391.SZ | 中国国际货运航空股份有限公司 | ACTIVE / **ISSUED** | 2003-11-14 | CN |
| 000411.SZ | 浙江英特集团股份有限公司 | ACTIVE / LAPSED | 1995-12-13 | CN |
| 000035.SZ | 中国天楹股份有限公司 | ACTIVE / LAPSED | 1984-12-30 | CN |
| 601995.SH | 中国国际金融股份有限公司 | ACTIVE / **ISSUED** | 1995-07-30 | **HK** |
| 000001.SZ | 平安银行股份有限公司（重复登记） | NULL / DUPLICATE | — | CN |

## 6. 已知限制 / 合规 / 误读警告

1. **最大误读**：把「有 LEI」当成「跨境业务活跃」。实测 2,009 条记录里 **1,849 条是 `LAPSED`**（申领后未按年续展），
   只有 143 家是 `ISSUED`。正确用法：`ISSUED` = 强信号；`LAPSED` = 弱信号（曾经有动作）；`no_lei` = 负证据。
2. **拿不到境外子公司**：本数据集没有抓 `direct-parent` / `direct-children` 关系。若 C 侧要「A 股公司的境外主体图谱」，
   需 B 侧按命中 LEI 再发一轮关系请求（约 2,000 次，可控）。
3. `entity_status = NULL` 的 17 条是**重复登记（DUPLICATE）**，入库时按「有 ISSUED 则保留 ISSUED」去重，不要当异常丢。
4. `legal_city` 中英混杂（`SHENZHEN`/`深圳市`）、`legal_region` 是 `CN-GD` 这种 ISO 编码，做地域统计前需归一。
5. 首轮有 2 家（`688515.SH`、`688539.SH`）因 HTTP 429 限流失败，已补抓成功，最终 `no_response = 0`；这两家确无 LEI，在 `coverage.jsonl` 里是 `no_lei`。
   若日后复跑遇到 429，请降到 `--workers 2` 并拉开间隔，不要提高并发。
6. 合规：CC0，可商用；仍建议在页面/报告中注明「数据来源：GLEIF，截至 2026-12-16」。