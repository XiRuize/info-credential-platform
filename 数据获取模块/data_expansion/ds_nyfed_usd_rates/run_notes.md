# run_notes · ds_nyfed_usd_rates

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_nyfed_usd_rates/fetch_ds_nyfed_usd_rates.py --dry-run --start 2026-12-01
python 数据获取模块/data_expansion/ds_nyfed_usd_rates/fetch_ds_nyfed_usd_rates.py --start 2019-01-01
```

## 运行结果（2026-12-17）
```
[SOFR] 1986 天
[EFFR] 1997 天
[封存] rows=3983 期间=2019-01-02~2026-12-15 dir_sha256=054ab822871f58fd
```

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 3,983 ✅ |
| `(series, date)` 唯一 | ✅ |
| 期间覆盖 2019 起 | ✅（约 250 天/年） |
| 原件 2 个 JSON 登记且哈希可复算 | ✅ |

## 坑
1. 端点是 `/search.json?...&type=rate`，**少了 `type=rate` 会返回包含多个类型的混合结果**。
2. `refRates` 里 SOFR 与 EFFR 字段不同：EFFR 有 `targetRateFrom/To`，SOFR 没有——取字段要用 `.get()`。
3. 日期字段叫 `effectiveDate`（生效日），不是 `date`。
4. 周末与假日无记录，属正常，不要补零。