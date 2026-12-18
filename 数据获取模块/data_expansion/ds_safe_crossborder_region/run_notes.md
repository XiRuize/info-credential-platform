# run_notes · ds_safe_crossborder_region

## 环境

- Windows 10（10.0.26300），Git Bash 调用 `python`
- Python 3.12.12（MSC v.1944 64-bit）
- 依赖：**仅标准库**（urllib / zipfile / xml.etree / hashlib / json / argparse）
- 仓库根目录执行，输出严格限定在 `数据存储模块/raw/ds_safe_crossborder_region/` 与 `数据获取模块/data_expansion/ds_safe_crossborder_region/`

## 命令

```bash
# 1) 干跑（只下载 2026 一个文件，打印样例，不落盘）
python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py --dry-run --limit 1

# 2) 正式全量（7 年，下载 + 解析 + 写 records.jsonl + _manifest.json）
python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py

# 3) 不重新下载，用已有原件重算（校验可复现）
python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py --no-download
```

## 运行结果（首次全量 2026-12-16 16:44，最终复算 17:23 +08:00；两者记录数与原件哈希一致）

```
[发现] 附件 8 个，其中分地区年度表 7 个：[2026, 2025, 2024, 2023, 2022, 2021, 2020]
[解析] 2026 年 e5118633 记录 +9504  (累计 9504)
[解析] 2025 年 aeaedcca 记录 +10368 (累计 19872)
[解析] 2024 年 86dffbcd 记录 +10368 (累计 30240)
[解析] 2023 年 c79b3b62 记录 +10368 (累计 40608)
[解析] 2022 年 a14ab2a8 记录 +10368 (累计 50976)
[解析] 2021 年 6ddb2289 记录 +10368 (累计 61344)
[解析] 2020 年 0c2f4120 记录 +10368 (累计 71712)
[结果] 记录 71712 行，地区 36 个，期间 2020-01 ~ 2026-11
[封存] rows=71712  dir_sha256=a515cfb52de05fae
```

- 请求：11 次（dry-run 2 + 全量 9），全部 200，0 重试
- 下载量：约 1.71 MB（= 1,796,362 B：7 个分地区 xlsx 1,348,180 B + 时间序列 .xls 430,592 B + 页面 17,590 B）
- 墙钟：全量一次 < 1 分钟
- 输出：`records.jsonl` 71,712 行 / 66.6 MB；`_manifest.json` rows=71712

## 自检（交付前跑过）

| 检查 | 结果 |
|---|---|
| `rows` 与 `records.jsonl` 实际行数一致 | 71,712 = 71,712 ✅ |
| 每年记录数是否符合 12 月 × 36 地区 × 24 项目 | 2020–2025 各 10,368（=12×36×24）✅；2026 为 9,504（=11×36×24）✅ |
| 三段 section 是否齐全 | 收入/支出/收支差额 各 23,904 行 ✅ |
| 地区数 | 36（31 省 + 5 单列市）✅ |
| `source_url` 非空率 | 100% ✅ |
| `raw_ref` 可定位（文件+工作表+行号） | 例：`originals/2026_region.xlsx#1月!A6` → 可在原件中直接翻到 ✅ |
| sha256 可复算 | `--no-download` 重算后 `dir_sha256` 不变 ✅ |

## 复现要点 / 坑

1. 工作表名在 2020/2021 文件里混用全角/半角括号（`（按美元)`），解析用正则 `(\d{4})年(\d{1,2})月` 兜住，勿硬编码表名。
2. 表头行不是固定第 1 行（本文件是第 3 行），必须扫描 `A 列 == "项目"` 定位。
3. 项目层级靠**缩进空格数**（含全角空格 `\u3000`）判断，需先归一全角空格再算缩进。
4. 尾注行以 `注：` 开头，遇到即停，否则会把注释当项目行。
5. 单列市与所属省不相交，下游汇总务必先看清楚。
6. 该站点响应稳定但速度受出口带宽影响（本机约 230 KB/s），全量 7 个文件仍在 1 分钟内。