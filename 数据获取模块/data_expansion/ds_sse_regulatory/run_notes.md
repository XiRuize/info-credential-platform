# ds_sse_regulatory · 运行记录

## 命令

```bash
python 数据获取模块/data_expansion/ds_sse_regulatory/fetch_ds_sse_regulatory.py
```

## 过程

1. 页面 `sse.com.cn/disclosure/credibility/supervision/measures/` 是 JS 异步表；从 `search_regulatoryInformation_2021.js` 找到参数：
   `sqlId=BS_KCB_GGLL_NEW`、`channelId=10007,10008,10009,10010`、`extWTFL/extTeacher/extZQDM` 筛选，接口 `query.sse.com.cn/commonSoaQuery.do`（需 `Referer: https://www.sse.com.cn/`）。
2. `pageHelp.pageSize=100` 可用，总 5,590 条 → 56 页；逐页保存 JSON，按 `docId` 去重。
3. 第一次运行脚本时 `API % page` 与 URL 里的 `%7C` 冲突报 `TypeError`，改为占位符替换；另一次 120s 前台超时（已抓 41 页但未写 records），重跑一次拿全 56 页。

## 结果

- rows=5,590，files=56，dir_sha256=`dd87eb6026b13c96493c0d4ab0c8c5d8671c59e8a9c7f14585540df11c4010f9`
- 日期 2013-06-28 ~ 2026-12-15；1,420 个证券代码；1 条无代码
- 监管类型：监管工作函 2,206 / 通报批评 1,085 / 监管警示 904 / 监管关注 771 / 公开谴责 497 / 公开认定 71 / 其他 56

## 坑

1. **`%` 冲突**：URL 内有 `%7C`（`|` 的编码），用 `%` 做字符串格式化会崩；用占位符替换。
2. **Referer 必需**：不带 `Referer: https://www.sse.com.cn/` 时 `commonSoaQuery` 可能返回空/异常。
3. **去重**：同一 `docId` 可能同时映射多个 channelId（措施/处分栏目重叠），按 `docId` 取一次。
4. **主体不是上市公司**：`subject_type` 含“中介机构及相关人员/董监高…”，不能都算公司自身被处罚；权重按 `measure_type` 分级，解读时结合 `subject_type`。

## 自检

rows=5590==manifest.rows ✅；56 个原件 SHA-256 全对 ✅；dir_sha256 一致 ✅；空值 0 ✅。
