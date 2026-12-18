# run_notes · ds_safe_cny_parity

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_safe_cny_parity/fetch_ds_safe_cny_parity.py --dry-run --start 2026-12-01
python 数据获取模块/data_expansion/ds_safe_cny_parity/fetch_ds_safe_cny_parity.py --start 2019-01-01
```

## 运行结果（2026-12-17）
```
[2026] 232 天, 币种 25 个
[解析] 记录 47086 条
[封存] rows=47086 期间=2019-01-02~2026-12-17 dir_sha256=1d0378e42c974fe8
```

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 47,086 ✅ |
| `(date, currency)` 唯一 | ✅ |
| 每年交易日数量合理 | 2019–2025 约 243 天/年；2026 为 232 天（到 12-17） ✅ |
| 原件 8 个按年 HTML 全部登记、哈希可复算 | ✅ |
| `raw_ref` 定位到「文件 + 日期 + 币种」 | ✅ |

## 坑
1. **表格表头是 `<th>` 不是 `<td>`**：第一版只解析 `<td>`，币种数组为空、记录 0 条。
2. 表头里夹着 `<!-- <s:property .../> -->` 注释，必须先 `re.sub(r"<!--.*?-->")` 再取文本，否则币种名取不干净。
3. 页面里有多张表（查询表单也在 `<table>` 里），必须按 `id="InfoTable"` 锁定目标表。
4. 报价是「每 100 外币」，**日元/韩元也是每 100**，直接当 1 单位会差 100 倍。
5. 一次请求一整年会返回约 4 万字符的页面，正常；不要用 `page[size]` 之类参数（那是别的接口）。