# ds_sse_regulatory · INTAKE（交接）

## 1. 一句话

**上海证券交易所监管信息公开**（监管措施与纪律处分）全量：**5,590 条**（2013-06-28 ~ 2026-12-15），覆盖 1,420 个证券代码；每条带公司简称、证券代码、监管类型、涉及对象、日期与决定书直链。

## 2. 字段

`doc_id` · `title` · `stock_code`（6 位）· `company_short` · `measure_type`（监管工作函/通报批评/公开谴责/监管警示/监管关注/公开认定…）· `subject_type`（涉及对象，如“上市公司/董监高/中介机构及相关人员”）· `pub_date` · `doc_url`（决定书 PDF/DOC 直链）· `channel_id` · `penalty_org` · `doc_no` · `year_month`

顶层：`record_id`（`SSE_`）· `dataset_id` · `source_url` · `raw_ref` · `raw_sha256` · `company_hint` · `confidence`（高）

## 3. 怎么用

- **直接 join**：`fields.stock_code` → `ds_f10_org` / 评分主表 `sec_code`（1,420 家公司有记录）。
- **分析层权重**（已实现）：公开谴责 6.0、公开认定 5.0、通报批评 4.0、监管警示 2.5、监管关注 2.0、监管工作函 1.0，540 天半衰期，计入 ODR；输出 `sse_measures`、`sse_latest_date`、`sse_measure_types`。
- **监管关注度**：监管工作函数量最大（占 39%），多为股价波动/年报问询类，权重最低；公开谴责/公开认定才是重信号。
- **中介机构**：部分记录主体是会计师事务所等中介，按客户公司 `stock_code` 挂到公司上，须看 `subject_type` 区分。

## 4. 已知缺口

1. **仅上交所**。深交所（`www.szse.cn` 的 measure 页返回 6 字节）与北交所（JS 挑战）未打通。
2. 未抓问询函（监管问询栏目独立）与纪律处分决定书正文（只有 `doc_url` 直链）。
3. 没有“整改完成/撤销”状态字段；历史措施不代表当前未结。

## 5. 自检

```
rows=5590 == manifest.rows ✅   原件 56/56 SHA-256 ✅   dir_sha256 一致 ✅   空值 0 ✅
```
