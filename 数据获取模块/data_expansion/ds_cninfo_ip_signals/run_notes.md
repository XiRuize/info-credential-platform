# ds_cninfo_ip_signals · 运行记录

## 命令

```bash
python 数据获取模块/data_expansion/ds_cninfo_ip_signals/fetch_ds_cninfo_ip_signals.py --test
python 数据获取模块/data_expansion/ds_cninfo_ip_signals/fetch_ds_cninfo_ip_signals.py
```

## 过程

- 与 `ds_cninfo_legal_risk` 共用 `数据获取模块/data_expansion/cninfo_signal_lib.py`（同一抓取/落盘/去重/封存逻辑）。
- 先探测关键词总量（`probe_cninfo_counts.py`），确定 10 个关键词与窗口：商标/实用新型/外观设计/软件著作权/著作权/知识产权/国际专利/境外专利 取 2023-01-01 起；专利、发明专利息 2025-01-01 起并设页数上限。
- 官方源探测：商标局 `wcjs.sbj.cnipa.gov.cn` 403；“商标数据开放查询及下载/商标公告”跳转 `sso.cnipa.gov.cn` 需登录；专利 `pss-system` 412、`epub.cnipa.gov.cn` 连接被重置 → 改用公告披露口径。

## 结果

- rows=2,040，files=315，records 2.5 MB，originals 2.3 MB
- 日期 2023-01-09 ~ 2026-12-17；覆盖 435 家 A 股
- dir_sha256 `9b20acc592360dc7084c893de76530978cea55dc6f2494346e90f2c9c0408dff`
- 仅 `专利` 截断（120/168 页），其余全量；`国际专利` 10 条、`境外专利` 2 条（接口 totalpages=0 但返回 1 页，已正确落盘）。

## 提醒

- 标题里出现“专利”不等于专利授权，可能是“专利纠纷/无效宣告/终止”；分析层只做加权弱信号（`IP_W`），不声称是授权数量。
- 命名里含“商标”的公告常是许可/续展/关联交易（如新疆天业商标使用许可），不是新申请。

## 自检

rows=2040 == manifest.rows ✅；原件 315/315 SHA-256 全对 ✅；dir_sha256 ✅；空值 0 ✅。
