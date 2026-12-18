# ds_rmfysszc_auction · INTAKE（交接）

## 1. 一句话

**人民法院诉讼资产网**按 6,193 家 A 股证券简称检索的司法拍卖公告：成功检索 5,233 家，命中 990 家 / 7,928 条（2012-02-29 ~ 2026-12-18），每条带发布法院、日期、详情链接与资产关键词标记。

## 2. 字段与文件

```
数据存储模块/raw/ds_rmfysszc_auction/
  records.jsonl    # 7,928 条公告
  coverage.jsonl   # 6,193 家检索台账（status: ok / error，共 960 error）
  originals/       # 990 个原始 JSON 响应
  _manifest.json / _source.md
```

`fields`：`sec_code` `sec_name` `query_keyword` `auction_title` `publish_unit` `publish_date` `detail_url` `asset_keywords`
顶层：`record_id`（`PM_`）`source_url`（=detail_url）`raw_ref` `raw_sha256` `company_hint` `confidence`（中）

## 3. 怎么用

- **辅助信号**：分析层仅给低权重——`股权/股票` 0.6 分/条、其他资产 0.1 分/条（540 天半衰期），不进 severe；
  输出 `auction_events`、`auction_equity_events`、`auction_latest_date`。
- **人工尽调**：`asset_keywords` 含 `股票/股权` 的公司 → 查看 `auction_title` 判断是**股东持股被拍**还是**公司资产被处置**；
  前者是股东层面风险，后者才直接对应公司偿债能力。
- **负证据**：`coverage.jsonl` 中 `status=ok & hits=0` 表示检索成功但无命中（可用作“截至采集日未见司法拍卖公告”）；`status=error` 的 960 家不可当负证据。

## 4. 已知缺口

1. **960 家（15.5%）检索超时**未取得结果，集中在批量并发时被站点挂起，次日低并发可重试；
2. 只取第 1 页（21 条/公司），`pages_total>1` 表示有截断；
3. 未抓详情页正文（评估价/起拍价/成交价/竞买人）；
4. 简称歧义（“西大门/七一二/长白山/众泰汽车”）带来大量低相关命中，必须结合 `auction_title` 二次判断。

## 5. 自检

```
rows=7928 == manifest.rows ✅   原件 990/990 SHA-256 一致 ✅   dir_sha256 一致 ✅   raw_ref 空值 0 ✅
coverage 6,193 行：ok 5,233 / error 960（已在 status 标明）
```
