# run_notes · ds_imf_portwatch_chokepoints

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python research/data_expansion/ds_imf_portwatch_chokepoints/fetch_ds_imf_portwatch_chokepoints.py --dry-run --limit 2
python research/data_expansion/ds_imf_portwatch_chokepoints/fetch_ds_imf_portwatch_chokepoints.py
```

## 运行结果（2026-12-17 16:03 +08:00）
```
[页] #40 offset=78000 累计 80000
[页] #41 offset=80000 累计 81312
[封存] rows=81312 卡口=28 期间=2019-01-01~2026-12-13 dir_sha256=74e43ca94c37c75a
```
- 请求 41 次（2,000 条/页），全部 200，0 重试；墙钟约 2 分钟；下载 31.87 MB

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 81,312 = 81,312 ✅ |
| `(chokepoint_id, date)` 唯一 | ✅（record_id 由二者哈希） |
| 28 个卡口 × 日度覆盖 2019-01-01~2026-12-13 | ✅ |
| 原件 41 页全部登记、哈希可复算 | ✅ |
| `raw_ref` 定位到页文件内具体 features 项 | ✅ |

## 坑
1. 每页上限 2,000（超过会 400），不是 1,000——但为了稳定建议不超过 2,000。
2. `capacity` 与 `n_*` 是两套口径：capacity 是载重吨，n 是艘次；做趋势用哪个要事先定，不能混。
3. 数据到 2026-12-13 就结束（PortWatch 有 1–4 天滞后），`as_of` 取的是最大日期而不是抓取日。
4. 该图层记录大（91 MB / 8 万行），如果 B 侧只需要近 3 年，建议加 `where=date>='2024-01-01'` 过滤，能省一半体积。