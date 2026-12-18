# ds_cninfo_ip_signals · INTAKE（交接）

## 1. 一句话

A 股上市公司**知识产权公告信号**：巨潮资讯标题命中 `商标/专利/发明专利/实用新型/外观设计/软件著作权/著作权/国际专利/境外专利/知识产权` 10 类关键词，共 2,040 条（2023-01-09 ~ 2026-12-17，435 家公司）。

## 2. 它补的是什么

商标局/专利局/版权中心的企业级登记明细均被 SSO 或验证码阻断（403/412/易盾）。本数据集用**公告披露口径**提供企业级 IP 信号，用于出海意愿评分中的“IP 国际化”与信用评分中的“技术能力”；**不是**登记全量。

## 3. 字段与 join

与 `ds_cninfo_legal_risk` 完全同构：`ann_id / sec_code / sec_name / org_id / title / pub_date / pub_ts / keywords / keyword_count / announcement_type / adjunct_url / source_pdf_url`，顶层 `record_id / dataset_id / source_url / captured_at / as_of / raw_ref / raw_sha256 / company_hint / confidence / is_estimate / notes`。

- join：`sec_code` → `ds_f10_org`；`ann_id` → `ds_cninfo_doc` / 另两个 cninfo 信号集。
- 分析层权重（`build_enterprise_scores.py → IP_W`）：国际专利/境外专利 4.0，商标/发明专利 1.5，专利/软件著作权/知识产权 1.0，实用新型 0.8，著作权 0.8，外观设计 0.5；540 天半衰期。

## 4. 已知缺口

1. **不是登记全量**：缺注册号、类别、法律状态、权利人变更；商标/专利的申请量与授权量不能从本表统计。
2. **噪声**：“专利/商标”公告可能是纠纷、许可、终止、无效宣告；分析层只作弱信号。
3. **国际/境外专利极少**（10 + 2 条），`PCT/马德里` 在标题里几乎不出现（探测 1 条 / 0 条），不能做国际化技术布局的完整测度。
4. 仅 `专利` 一个关键词截断（120/168 页）。

## 5. 自检

```
rows=2040 == manifest.rows ✅   原件 315/315 SHA-256 全对 ✅   dir_sha256 一致 ✅   空值 0 ✅
```
