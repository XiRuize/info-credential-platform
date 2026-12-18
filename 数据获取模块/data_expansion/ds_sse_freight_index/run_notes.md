# run_notes · ds_sse_freight_index

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_sse_freight_index/fetch_ds_sse_freight_index.py --dry-run
python 数据获取模块/data_expansion/ds_sse_freight_index/fetch_ds_sse_freight_index.py            # 重建
python 数据获取模块/data_expansion/ds_sse_freight_index/fetch_ds_sse_freight_index.py --append   # 每周跑，累积历史
```

## 运行结果（2026-12-17 16:2x +08:00）
```
[SCFI] 上期=2026-12-04 本期=2026-12-11 解析 1 行
[CCFI] 上期=2026-12-04 本期=2026-12-11 解析 13 行
[封存] rows=28 时点=['2026-12-04', '2026-12-11'] dir_sha256=a687dc3a9b85e4f9
```
- 请求 2 次，全部 200；墙钟 < 2 秒；下载 0.06 MB

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 28 = 28 ✅ |
| `(index_type, route, period)` 唯一 | ✅ |
| CCFI 13 项齐全（12 分航线 + 综合） | ✅ |
| SCFI 仅综合指数（分航线源为空） | ✅ 已如实记录 |
| 航线键统一为英文/COMPREHENSIVE INDEX | ✅ |

## 坑（含一次自我纠正）
1. **编码：正确顺序是 utf-8 → gb18030 回退**。第一版我按 `gbk` 解码，得到"字对但少几个字"，又看到私有区字符（U+E046），
   误判为「站点用 PUA 字体混淆」。实测两个页面都是 **UTF-8**，PUA 是 GBK 误解码的产物。
   → 教训：**先试 utf-8 严格解码，报错再回退**；不要一上来用 GBK `errors="ignore"`，它会安静地吃掉错误。
2. **SCFI 分航线整行空白**：`len(nums) < 2` 直接跳过是**正确的**（源确实没数据），不要填 0 凑行数。
3. **航线键**：括号里的英文名是最稳的键（中文名会随页面改版变）；综合指数没有英文名，统一映射成 `COMPREHENSIVE INDEX`。
4. **`--append` 幂等**：record_id = hash(index_type|route|period)，每周重跑不重复；但**改键规则后必须先不带 `--append` 重建**，
   否则同一期会出现新旧两套键。
5. 页面用 `re.search` 只取第一张 `<table>`；目前每页只有 1 张表，如以后加表需改 `findall`。