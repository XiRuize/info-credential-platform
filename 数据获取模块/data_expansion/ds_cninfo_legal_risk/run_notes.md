# ds_cninfo_legal_risk · 运行记录

## 命令

```bash
python 数据获取模块/data_expansion/ds_cninfo_legal_risk/fetch_ds_cninfo_legal_risk.py --test   # 前 2 个关键词各 2 页
python 数据获取模块/data_expansion/ds_cninfo_legal_risk/fetch_ds_cninfo_legal_risk.py
```

## 过程

1. 先探测六个官方源（`probe_credit*.py`）：gsxt 521、信用中国 412/403、执行信息网 API 412、商标局 SSO、版权中心易盾、社会组织平台 SPA → 均不可批量取数（详见 `数据获取模块/文档/数据扩展/官方源接入探测记录-信用司法知识产权.md`）。
2. 改用巨潮公告标题检索作为 A 股口径替代；先跑 19 个候选关键词的总量探测（`probe_cninfo_counts.py`），再定 13 个关键词与页数上限。
3. 共享采集库 `数据获取模块/data_expansion/cninfo_signal_lib.py`：
   - 每个关键词逐页 GET，原始 JSON 原样写入 `originals/kw_<sha1前10>/pNNN.json`；
   - 同一 `announcementId` 跨关键词合并；
   - 刷新标题去 `<em>` 高亮标签；`announcementTime`（毫秒）转 `pub_date`（UTC+8）；
   - `dir_sha256` = 排序后所有分页文件 sha256 拼接再 sha256。
4. 实际结果：13 个关键词、915 页、8,544 条去重公告、7,371 条能匹配到 6,193 家主体（其余 1,173 条 `sec_code` 不在 A 股主体表，如发债/基金/无代码公告）。

## 结果

- rows=8,544，files=915，records 10.5 MB，originals 7.2 MB
- 日期 2023-01-20 ~ 2026-12-18
- dir_sha256 `2b9d769eb90ea87e0f404a5cef4f4f8d12e407307daf94641b019ef69391d12e`
- 截断关键词（7 个）：诉讼 160/629、仲裁 110/281、行政处罚 90/93、逾期 90/152、破产 70/71、冻结 90/219、司法拍卖 90/160；其余全量。

## 踩坑

1. **一次性测试脚本的 ROOT 少一层**：共享库放在 `data_expansion/` 下（比单数据集脚本浅一层），`dirname` 取 4 次跑到 `Desktop`，后台任务 `PermissionError: WinError 5`。改为 3 次后正常。
2. **`totalpages=0` 但仍有记录**：命中 ≤10 条时接口返回 `totalpages=0`，但 `announcements` 有数据；`page<=total_pages` 会直接跳过。库里的写法是 page=1 时先取数再读取 totalpages，因此仍能拿到第一页（如 境外专利 命中 2 条、总页 0）。
3. **`is_total` 语义坑（分析层）**：`破产` 700 条里大量是“控股子公司/控股股东被申请破产”，并非上市公司自身；`诉讼/仲裁/冻结` 也有大量“进展公告”。若不区分归属与进展，风险分会把关联方事项和重复披露算成自身风险。分析层按标题归属词 ×0.35、进展词 ×0.40 降权，并且只有**直接**的失信/被执行/限消/破产才计为 severe。

## 自检

- `rows == manifest.rows` ✅；915 个原件 SHA-256 全量复算 0 不符 ✅；`dir_sha256` 复算一致 ✅；`source_url`/`raw_ref` 空值 0 ✅。
