# ds_cninfo_legal_risk · INTAKE（交接）

## 1. 一句话

A 股上市公司的**司法与监管风险公告事件流**：以巨潮资讯标题检索命中 `诉讼/仲裁/失信/被执行人/限制消费/破产/冻结/司法拍卖/行政处罚/立案/警示函/违规/逾期` 13 类关键词，共 8,544 条公告（2023-01-20 ~ 2026-12-18），每条可按 `raw_ref` 回溯到原始分页响应。

## 2. 它补的是什么

| 官方源 | 状态 | 本数据集的关系 |
|---|---|---|
| 中国裁判文书网 | SPA + 令牌，不可取 | 用 `诉讼/仲裁` 公告做 A 股口径替代 |
| 中国执行信息公开网 | API 412 + 验证码 | 用 `被执行人/失信/限制消费/冻结/司法拍卖` 公告替代 |
| 信用中国 | 412/403 | 用 `行政处罚/立案/警示函/违规` 公告替代 |
| 人民法院公告网 | 列表接口默认参数返回 0 | 未使用 |

> 不能替代非上市企业；不能替代判决书原文；金额需读 PDF。详见 `数据获取模块/文档/数据扩展/官方源接入探测记录-信用司法知识产权.md`。

## 3. 字段（records.jsonl 每条 `fields`）

`ann_id`（公告 ID）· `sec_code`（6 位）· `sec_name` · `org_id` · `title`（已去 `<em>`）· `pub_date`（YYYY-MM-DD）· `pub_ts`（毫秒）· `keywords`（命中关键词数组）· `keyword_count` · `announcement_type` · `adjunct_url` / `source_pdf_url`

顶层：`record_id`（`CN_`+sha256 前 20）· `dataset_id` · `source_url` · `captured_at` · `as_of`（=pub_date）· `raw_ref` · `raw_sha256` · `company_hint` · `title` · `fields` · `confidence`（中）· `is_estimate`（false）· `notes`

## 4. 怎么用

- 直接按 `sec_code` 聚合到公司，或 join `ds_f10_org`/`ds_f10_region`/`ds_gleif_lei_ashare`；`ann_id` 可 join `ds_cninfo_doc` 取已抽好的金额/国别。
- 分析层示例（已实现）：`数据分析模块/分析产物/企业出海识别/build_enterprise_scores.py` —— 540 天半衰期、境外指向 ×1.5、关联方 ×0.35、进展公告 ×0.40；只有直接 severe 计入失信类扣分。
- 重跑：接口无鉴权；要扩大窗口/页数，改 `fetch_ds_cninfo_legal_risk.py` 的 `KEYWORDS`（关键词, 起始日, 最大页数）。

## 5. 已知缺口与提醒

1. **截断**：诉讼/仲裁/行政处罚/逾期/破产/冻结/司法拍卖 7 个关键词受页数上限截断（`_manifest.json → keyword_stats[].truncated` 为 true），早期数据不全；`诉讼` 仅 2025 年起、`仲裁` 2024 年起。
2. **归属**：大量公告是控股子公司/控股股东/客户事项（如中化国际 7 条为控股子公司破产重整进展），主体归属需读正文；分析层已按标题降权，但**不能当精确归因**。
3. **重复**：同案进展公告会多次出现，计数≠案件数。
4. **覆盖**：8,544 条中 7,371 条匹配到 6,193 家主体，1,173 条 `sec_code` 不在主体表（发债/基金/无代码），下游 join 时注意。
5. **`confidence` 统一为“中”**：标题命中是弱证据，不能当事实结论。

## 6. 自检

```
rows=8544 == manifest.rows ✅   原件 915/915 SHA-256 全对 ✅   dir_sha256 复算一致 ✅
source_url / raw_ref 空值 0 ✅   代码包：fetch_ds_cninfo_legal_risk.py + run_notes.md + INTAKE.md ✅
```
