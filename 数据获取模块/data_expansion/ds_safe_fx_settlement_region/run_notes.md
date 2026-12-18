# run_notes · ds_safe_fx_settlement_region

## 环境

- Windows 10（10.0.26300）/ Git Bash / Python 3.12.12
- 依赖：**仅标准库**
- 输出限定在 `数据存储模块/raw/ds_safe_fx_settlement_region/` 与 `数据获取模块/data_expansion/ds_safe_fx_settlement_region/`

## 命令

```bash
python 数据获取模块/data_expansion/ds_safe_fx_settlement_region/fetch_ds_safe_fx_settlement_region.py --dry-run --limit 1
python 数据获取模块/data_expansion/ds_safe_fx_settlement_region/fetch_ds_safe_fx_settlement_region.py
python 数据获取模块/data_expansion/ds_safe_fx_settlement_region/fetch_ds_safe_fx_settlement_region.py --no-download
```

## 运行结果（首次全量 2026-12-16 16:45，最终复算 17:23 +08:00；两者记录数与原件哈希一致）

```
[发现] 附件 8 个，分地区年度表 7 个：[2026, 2025, 2024, 2023, 2022, 2021, 2020]
[解析] 2026 年 +11664 (累计 11664)
[解析] 2025 年 +12636 (累计 24300)
[解析] 2024 年 +12636 (累计 36936)
[解析] 2023 年 +12636 (累计 49572)
[解析] 2022 年 +12636 (累计 62208)
[解析] 2021 年 +8424  (累计 70632)
[解析] 2020 年 +8424  (累计 79056)
[结果] 记录 79056 行，地区 36 个，期间 2020-01 ~ 2026-CUM
[封存] rows=79056 dir_sha256=daae8a0fa39452f4
```

- 请求：11 次（dry-run 2 + 全量 9），全部 200，0 重试
- 下载量：约 1.43 MB（= 1,482,568 B：7 个分地区 xlsx 1,217,143 B + 时间序列 xlsx 265,425 B）
- 墙钟：全量一次 < 1 分钟
- 输出：`records.jsonl` 79,056 行 / 77.2 MB

## 自检

| 检查 | 结果 |
|---|---|
| `rows` 与行数一致 | 79,056 = 79,056 ✅ |
| 每年 section 结构 | 2020/2021 仅 `结汇/售汇`（源文件无「差额」段）；2022 起含 `结汇/售汇/差额` ✅ |
| 每年记录数 | 2022–2025 各 12,636 = 13 表 × 36 地区 × 27 项；2020/2021 各 8,424；2026 为 11,664 ✅ |
| 累计表标识 | `is_cumulative=true` 共 6,156 行（2020/2021 各 648 = 1×36×18，2022–2026 各 972 = 1×36×27）✅ |
| 地区数 | 36 ✅ |
| `source_url` / `raw_ref` 非空率 | 100% ✅ |
| sha256 可复算 | 一致 ✅ |

## 复现要点 / 坑

1. **2020/2021 行数偏少不是 bug**：源文件只发布结汇、售汇两段，没有「三、差额」。若下游要求三段齐备，需在 2020/2021 自行相减，并标注 `derived=true`。
2. 工作表名带年份，必须用 `(\d{4})年(\d{1,2})月` 抽取，`累计` 表单列处理（`period=YYYY-CUM`）。
3. 表头行在 `A列 == "项目"` 处，且 B 列是空占位、地区从 C 列开始——按"非空表头列"取地区，不要按固定列偏移。
4. 缩进层级用空格数推断，需先做全角空格归一；`其中:  直接投资` 用的是半角冒号 + 双空格，属正常子项。
5. 「差额」段与「结汇−售汇」在源表里已给出，不要重复计算覆盖。