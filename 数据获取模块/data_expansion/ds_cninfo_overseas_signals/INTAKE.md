# ds_cninfo_overseas_signals · INTAKE（交接）

## 1. 一句话

A 股上市公司**出海动作**的公告信号：19 个具体动作关键词标题命中，4,549 条公告（2023-01-19 ~ 2026-12-18，961 家公司），是“出海意愿与战略”评分的**行为证据层**。

## 2. 字段与 join

同 `ds_cninfo_legal_risk`：`ann_id / sec_code / sec_name / org_id / title / pub_date / pub_ts / keywords / keyword_count / announcement_type / adjunct_url / source_pdf_url`；顶层 `record_id / dataset_id / source_url / captured_at / as_of / raw_ref / raw_sha256 / company_hint / confidence / is_estimate / notes`。

- join：`sec_code` → `ds_f10_org` / `ds_f10_region`；`ann_id` → `ds_cninfo_doc`（正文金额/国别）。
- 分析层分组（`build_enterprise_scores.py`）：
  - 产能：境外投资、境外子公司、海外子公司、海外工厂、境外项目、境外机构（3–4 分）
  - 资本：境外上市（3 分）、`ds_cninfo_doc.境外融资`
  - 市场：海外订单、海外业务、海外市场、国际业务、出口、外销、对外承包、国际工程、国际认证、跨境电商（1.5–3 分）
  - 泛信号：出海、全球化（1–2 分）

## 3. 使用提醒

1. **泛词几乎无效**：标题里出现“出海”的仅 14 条、“海外工厂”4 条；必须组合具体动作词，别只搜“出海”。
2. **重复披露**：同一事项多次进展公告（中铝国际 289 条），评分用 540 天半衰期衰减，事件计数不等于项目数。
3. **噪声**：“出口”可能指出口退税/出口管制；“境外上市”包含筹备/制度类公告。
4. 高命中的多为国际工程承包商（中铝国际/中成股份/中材国际）与医药/制造出海龙头（复星医药），符合直觉，但**未做人工抽样标注**，`confidence` 统一为“中”。

## 4. 自检

```
rows=4549 == manifest.rows ✅   原件 486/486 SHA-256 全对 ✅   dir_sha256 一致 ✅   空值 0 ✅
```
