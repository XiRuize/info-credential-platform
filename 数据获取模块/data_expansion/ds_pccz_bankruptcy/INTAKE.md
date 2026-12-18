# ds_pccz_bankruptcy · INTAKE（交接）

## 1. 一句话

全国企业破产重整案件信息网的 **A 股公司破产/重整公告检索结果**：6,193 家按证券简称逐一检索，命中 88 家 / 736 条公告，其中 **5 家 / 9 条** 可判定为发行主体自身（`likely_issuer=true`），其余为同名/关联/子公司/债权提及。

## 2. 它补的是什么

用户点名的 **全国企业破产重整案件信息网** 为最高人民法院官方源；此前只有巨潮公告标题里的“破产”关键词（口径为上市公司披露），本数据集是**法院侧一手公告**，能覆盖未在交易所公告的关联企业破产，以及 ST/退市公司的破产重整进程。

## 3. 文件与字段

```
数据存储模块/raw/ds_pccz_bankruptcy/
  records.jsonl      # 736 条命中公告（字段见下）
  coverage.jsonl     # 6,193 家检索台账（含 total=0 的负证据、likely_issuer_hits）
  originals/         # 121 个分页 HTML（命中公司各页）
  _manifest.json / _source.md
```

`fields`：`pccz_id` `sec_code` `sec_name` `query_keyword` `title` `case_no` `notice_type` `publish_date` `manager` `subject` `likely_issuer` `name_in_title`

顶层：`record_id`（`BK_` 前缀）`dataset_id` `source_url`（详情页）`captured_at` `as_of` `raw_ref` `raw_sha256` `company_hint` `confidence`（direct=高，其他=中）`notes`

## 4. 怎么用

- **只看自身风险**：`fields.likely_issuer == true`（5 家 9 条）。分析层 `build_enterprise_scores.py` 对 direct 命中 12 分/条（540 天半衰期）并计入 `severe_events`，写入 `severe_types` 的 `破产重整(官方)`。
- **关联风险**：`likely_issuer=false` 仅 0.5 分/条，并输出 `pccz_related_events` / `pccz_latest_date` 供人工复核（如中国银行、中信银行大量为“申请人/分行”误命中，不应计入）。
- **尽调清单**：对 `pccz_related_events>0` 的公司，按 `pccz_id` 打开详情页核对债务人是谁；对 `likely_issuer=true` 的公司直接进“重整/清算”专题。
- 覆盖率：6,193/6,193 已检索（`coverage.jsonl`），未命中即 `total=0`，可作为“截至 2026-12-18 标题未含该公司简称的破产公告”的负证据（不排除标题用全称/别称而漏检）。

## 5. 已知缺口

1. 简称检索的**同名歧义**：“新世界/农产品/华联商厦”等命中 30 条即触顶，绝大多数不是发行主体；
2. 未抓详情页正文（债权金额、管理人报告、重整计划），下一步可按 `pccz_id` 补抓；
3. 标题只写全称或含“*ST”前缀的公司可能漏检（未做全称二次检索）；
4. 每公司最多 3 页（≤30 条），公告很多的触顶；`coverage.jsonl` 中 `fetched==total` 可判断是否截断。

## 6. 自检

```
rows=736 == manifest.rows ✅   coverage 6,193 家全部 ok（errors=0）✅
原件 121/121 SHA-256 ✅   dir_sha256 一致 ✅   raw_ref 空值 0 ✅
```
