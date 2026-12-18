# run_notes · ds_wb_lpi

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_wb_lpi/fetch_ds_wb_lpi.py --dry-run
python 数据获取模块/data_expansion/ds_wb_lpi/fetch_ds_wb_lpi.py --year 2022
```

## 运行结果（2026-12-17）
```
[总体 LPI] 186 国
[海关] 186 国
[基础设施] 186 国
[空] 国际货运
[物流能力] 186 国
[追踪] 186 国
[时效] 186 国
[封存] rows=1092 维度=6 dir_sha256=a5999a80ae240e08
```

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 1,092 ✅ |
| 6 个维度 × 182 国家（去重后） | ✅ |
| `(indicator_code, country_iso3, year)` 唯一 | ✅ |
| 原件 6 个 JSON 登记且哈希可复算 | ✅ |

## 坑
1. **世行 API 限流时返回 HTML 而不是 JSON**：第一版把 HTML 当 JSON 解析，6 个维度里 5 个被判失败。
   修法：读回后先看首字符是不是 `[`/`{`，不是就退避重试（最长 6 次）。
2. `LP.LPI.INTL.XQ` 这个代码无效（返回 `Invalid value`），**不是网络问题**——不要反复重试，直接记为缺口。
3. `countryiso3code` 有少量空值（如区域合计），需过滤，否则会写入空主键。
4. 分值 1–5，两位小数；不要与百分制混用。