# run_notes · ds_wb_commodity_prices

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库（urllib / zipfile / xml.etree）。

## 命令
```bash
python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py --dry-run --since 2024
python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py        # 全量 1960 起
python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py --since 2015
```

## 运行结果（2026-12-17 16:29 +08:00）
```
[发现] https://thedocs.worldbank.org/en/doc/74e8be41...-0050012026/related/CMO-Historical-Data-Monthly.xlsx
[解析] 商品列 71 个，记录 50587 行
[封存] rows=50587 商品=71 期间=1960M01~2026M11 dir_sha256=b56115e933658501
```
- 请求 3 次，全部 200；耗时约 10 秒；下载 0.94 MB

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 50,587 = 50,587 ✅ |
| 商品系列数 | 71（含多等级） ✅ |
| 期间 | 1960M01 ~ 2026M11 ✅（当月未结束，故到上月） |
| 原件 2 个 xlsx 登记且哈希可复算 | ✅ |
| `raw_ref` 指向具体单元格（如 `Monthly Prices!B775`） | ✅ 逐条可翻回原件 |

## 坑
1. **文件 URL 每年变**：doc id（`74e8be41…-0050012026`）随年度更新，硬编码必失效 → 必须从 CMO 页面动态抓。
   我第一次试的 2025 版 id 已经能下但只到 2024M12，换成页面当前链接才拿到 2026M11。
2. 表头在**第 5、6 行**（商品名、单位），数据从第 7 行起；`A7=1960M01` 这种格式要 `re.fullmatch(r"(\d{4})M(\d{2})")` 解析。
3. 空单元格是 `…`（省略号），不是空串，需显式过滤，否则 `float()` 报错。
4. 部分系列名带 `**` 脚注后缀，跨表 join 前要 `replace(" **","")`。
5. 单位列是 `($/mt)` 这种带括号形式，下游做数值换算前要剥括号。