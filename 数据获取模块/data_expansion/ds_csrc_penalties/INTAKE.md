# ds_csrc_penalties · INTAKE（交接）

## 1. 一句话

中国证监会官网“行政处罚”栏目的**全部历史处罚决定清单**（2,049 条，2001-01-10 ~ 2026-10-23），逐页 JSON 原件留存、按决定书文号/摘要可回溯；分析层按 `memo_head` 中的公司全称精确归属到 A 股公司（92 家命中）。

## 2. 字段

`csrc_id`（`manuscriptId`）· `title` · `url`（决定书正文页）· `pub_date` · `doc_no`（`〔年份〕号`）· `memo_head`（前 1,500 字，含当事人）· `channel_name` · `department` · `source` · `index_no`
顶层：`record_id`（`CSRC_`）· `dataset_id` · `source_url` · `raw_ref`（`originals/pNNN.json`）· `raw_sha256` · `confidence`（高）

## 3. 怎么用

- **企业合规/风险**：分析层 `build_enterprise_scores.py` 用正则从 `title + memo_head` 抽 `…股份有限公司/有限责任公司/有限公司`，与 `ds_f10_org.ORG_NAME` 精确匹配后计入 ODR：**5 分/条（540 天半衰期）**，输出 `csrc_penalties`、`csrc_latest_date`。
- **人工核查**：按 `url` 打开决定书正文（含罚没金额、违法事实），或按 `doc_no` 与公告交叉验证。
- **覆盖为 0 的含义**：命中 0 家≠无处罚（该栏目不含市场禁入/交易所措施；且部分处罚对象为个人、中介机构或非上市发行人）。

## 4. 已知缺口

1. 仅“行政处罚”栏目；不含市场禁入（c101927）、行政复议（c101929）以及交易所监管措施（见 `ds_sse_regulatory`）。
2. 未抽取罚没金额（需读 `url` 正文或 `contentHtml`，本轮未保存 `contentHtml`）。
3. 摘要缺失/格式旧的决定可能未带公司全称 → 归属会漏（92 家是“可确认”的下限）。
4. 2026 年只到 10 月 23 日（列表接口最新）。

## 5. 自检

```
rows=2049 == manifest.rows ✅   原件 103/103 SHA-256 ✅   dir_sha256 一致 ✅   空值 0 ✅
```
