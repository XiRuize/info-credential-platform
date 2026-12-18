# ds_csrc_penalties · 运行记录

## 命令

```bash
python 数据获取模块/data_expansion/ds_csrc_penalties/fetch_ds_csrc_penalties.py
```

## 过程

1. 列表页 `csrc.gov.cn/csrc/c101928/common_list.shtml` 仅 10KB，正文由 `common_list.js` 的 `/searchList/<channelid>` 异步加载；从页面链接拿到 channelid=`28de6b87eda140cb93de4dd10d11867d`，试请求返回 JSON（`data.total=2049`，`data.results[]` 含 `title/url/publishedTimeStr/memo/contentHtml/domainMetaList`）。
2. 接口 `_pageSize=50` 仍只返回 20 条（上限 20），共 103 页；逐页原样保存 JSON，记录按 `manuscriptId` 去重。
3. 首轮 `memo` 只截 400 字（按全称匹配仅 175 家，且“部分匹配”可能误伤）；改为保存 1,500 字后重跑一次，分析层用“正则抽公司全称 + 与 `ORG_NAME` 精确相等”，命中 **92 家**（220 条→精确口径 92 家，宁可少不误判）。
4. 汇总：2,049 条，103 个分页原件。

## 结果

- rows=2,049，files=103，dir_sha256=`406499ee3477a0b9e21d22a9b782958deae9e5d2ac01ba1902034ce0e4239969`
- 日期 2001-01-10 ~ 2026-10-23；`doc_no` 可提取 558 条

## 坑

1. **标题无主体**：2000+ 条标题都是“行政处罚决定书”，`doc_no` 只在 `memo` 开头，必须保存足够长的 `memo`（≥1,500 字）才能覆盖后段出现的公司名。
2. **分页大小不由参数决定**：`_pageSize=50` 实际返回 20 条，若按 50 算总页数会漏抓。
3. **`doc_no` 缺失 1,491 条**：多为人事类/旧格式摘要，不强行补全（避免按序号猜）。

## 自检

rows=2049==manifest.rows ✅；103 个原件 SHA-256 全对 ✅；dir_sha256 一致 ✅；空值 0 ✅。
