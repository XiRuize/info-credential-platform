# run_notes · ds_chinamoney_funding_cost

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
# 小样（只拉 12 月）
python research/data_expansion/ds_chinamoney_funding_cost/fetch_ds_chinamoney_funding_cost.py --dry-run --start 2026-12-01

# 全量（2020 起）
python research/data_expansion/ds_chinamoney_funding_cost/fetch_ds_chinamoney_funding_cost.py --start 2020-01-01
```

## 运行结果（2026-12-17 15:48 +08:00）
```
[SHIBOR] 2020 年 ... 2026 年 238 条日记录（累计 13872 行）
[LPR] 24 条（累计 13896 行）
[封存] rows=13896 期间=2020-01-02~2026-12-17 dir_sha256=6a4981811d06274f
```
- 请求 8 次（SHIBOR 7 年 + LPR 1 次），全部 200，0 重试；墙钟约 20 秒
- 下载 0.29 MB（JSON 很紧凑）

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 13,896 = 13,896 ✅ |
| `(series, tenor, date)` 唯一 | ✅ |
| SHIBOR 每年约 240 个交易日 × 8 期限 | 2024 年 246×8、2025 年 248×8 ✅ |
| LPR 覆盖 | 仅 24 条（近 12 个月 × 2 期限）⚠️ 接口限制，已写入 known_gaps |
| 原件 8 个 JSON 全部登记、哈希可复算 | ✅ |

## 坑
1. **LPR 接口只回近 1 年**：`startDate=2020-01-01` 也返回 2025-12-18 起的 12 个月。要历史 LPR 必须换源（央行每月公告）。
2. SHIBOR 接口每年返回 `records[]`，每条形如 `{"ON":"1.2560","1W":"1.2890",...,"showDateCN":"2026-12-16"}`；
   日期字段是 `showDateCN`，不是 `date`——LPR 接口用的是 `showDateCN`/`date`，两者要都兜。
3. 空值是 `""` 或 `"--"`，不是 `null`，直接 `float()` 会炸。
4. 年度切片的边界（12-31）跨年时可能少一天，`--end` 用到当天即可。