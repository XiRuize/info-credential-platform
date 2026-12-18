# run_notes · ds_commodity_param_map

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库（读两个上游数据集做校验，不联网）。

## 前置依赖
必须先跑完：
```bash
python 数据获取模块/data_expansion/ds_wb_commodity_prices/fetch_ds_wb_commodity_prices.py
python 数据获取模块/data_expansion/ds_un_comtrade_commodity_flows/fetch_ds_un_comtrade_commodity_flows.py
```

## 命令
```bash
mkdir -p 数据存储模块/raw/ds_commodity_param_map/originals
python 数据获取模块/data_expansion/ds_commodity_param_map/build_ds_commodity_param_map.py
```

## 运行结果（2026-12-17 16:52 +08:00）
```
[校验] 缺失 series=[] 缺失 hs6=[]
[封存] rows=23 dir_sha256=6a023652b853f1ef
```

## 自检
| 检查 | 结果 |
|---|---|
| 12 个商品组 / 23 条系列映射 | ✅ |
| 每个 `pink_sheet_series` 在 Pink Sheet 中存在 | ✅（0 缺失） |
| 每个 `hs6` 在 Comtrade 商品域内 | ✅（0 缺失） |
| `is_manual=true` 已标注 | ✅ 23/23 |
| 原件（映射源 JSON）登记且哈希可复算 | ✅ |

## 坑
1. **Pink Sheet 系列名带 `**` 脚注**：`Coal, South African **`、`Potassium chloride **`。
   第一版校验直接报"缺失"，原因是拿带后缀的名字去比对。→ 建表时写纯名，校验时双向 strip。
2. **HS6 未必在流量数据里出现**：`100190`（小麦）在 Comtrade 返回中缺失（中国 2024 可能无该编码记录），
   但代码本身有效。→ 校验改为"在流量数据里 **或** 在商品域白名单里"，避免把"数据缺"误判成"编码错"。
3. 输出目录要先 `mkdir -p .../originals`，脚本不会自建（有意为之：避免静默写出半成品）。
4. 该表是**人工口径**，改动会改变下游所有换算结果——改一行就要重跑并记录在 `工作日志`。