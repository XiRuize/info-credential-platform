# run_notes · ds_un_comtrade_commodity_flows

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_un_comtrade_commodity_flows/fetch_ds_un_comtrade_commodity_flows.py --dry-run
python 数据获取模块/data_expansion/ds_un_comtrade_commodity_flows/fetch_ds_un_comtrade_commodity_flows.py
```

## 运行结果（2026-12-17 16:47 +08:00）
```
[china_annual_2018..2025] 各 23~24 行
[china_monthly_2024xx]    21~24 行（部分月份 0 行）
[china_partners_2024/2025] 147 行（两期合计）
[supplier_36/76/682/360]   各 10~24 行；supplier_643 为 0 行（俄罗斯不报送）
[封存] rows=848 期间=2018~2025 dir_sha256=2bb69d01e8392370
```
- 请求 32 次（每次 1 个期间），全部 200；失败 0；墙钟约 3 分钟（每次间隔 2.5 秒）

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 848 = 848 ✅ |
| `(reporter, hs6, flow, partner, period)` 唯一 | ✅ |
| `raw_ref` 指向具体响应文件与其中条目 | ✅ |
| 原件 32 个 JSON 全部登记、哈希可复算 | ✅ |
| 单位价值可算 | 24 条中国 2024 年"商品×流向"中 21 条可算；铁矿 2 条、铝出口 1 条因 `netWgt=0` 不可算（源侧缺失） |

## 坑（按踩到的顺序）
1. **预览接口每次只允许 1 个 period**：一次传 `period=2018,2019,…` 直接 400 `Maximum number of periods for preview is 1`。
2. **年度与月度是两个路径**：`/C/A/HS` 与 `/C/M/HS`；用年度路径传 `202501` 会 400。
3. **限流 429**：间隔不够会 `Rate limit is exceeded. Try again in 2 seconds`，本脚本用 6 次退避 + 2.5 秒间隔。
4. **`0` 是有效伙伴代码（World）**：`str(row.get("partnerCode") or "")` 会把 0 变成空串，
   导致全部"世界合计"记录的 partner 为空——**这是本次最隐蔽的 bug**，已改为显式判 `None`。
5. 预览接口返回的 `reporterDesc / cmdDesc / partnerDesc` 都是 `null`，描述必须本地映射（REPORTERS / HS_DESC / PARTNERS）。
6. 香港再出口（344, RX/RM）返回 0 行 → 转口链在本源拿不到，已记入 known_gaps。
7. 俄罗斯（643）作为报告国不报送，返回 0 行属正常，不是失败。