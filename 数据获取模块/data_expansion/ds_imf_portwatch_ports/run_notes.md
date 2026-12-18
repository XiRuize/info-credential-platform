# run_notes · ds_imf_portwatch_ports

## 环境
Windows 10 / Git Bash / Python 3.12.12；**仅标准库**（urllib / json / hashlib / argparse）。

## 命令
```bash
python research/data_expansion/ds_imf_portwatch_ports/fetch_ds_imf_portwatch_ports.py --dry-run --limit 3
python research/data_expansion/ds_imf_portwatch_ports/fetch_ds_imf_portwatch_ports.py
```

## 运行结果（2026-12-17 16:02 +08:00）
```
[页] #1 offset=0    取到 1000 条（累计 1000）
[页] #2 offset=1000 取到 1000 条（累计 2000）
[页] #3 offset=2000 取到   71 条（累计 2071）
[封存] rows=2071 中国港口=117 有LOCODE=1480 dir_sha256=2552bdd28dcbdca1
```
- 请求 3 次，全部 200，0 重试；墙钟 < 10 秒；下载 1.27 MB

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 2,071 = 2,071 ✅ |
| 原件 3 页全部登记且哈希可复算 | ✅ |
| `raw_ref` 可定位到页内 `features[portid=...]` | ✅ |
| `portid` 唯一 | 2,071 个唯一值 ✅ |
| `source_url` 非空率 | 100% ✅ |

## 坑
1. ArcGIS 默认 `returnGeometry=true` 会带坐标几何体，体积翻倍且无用——必须 `returnGeometry=false`，坐标已在 `lat/lon` 属性里。
2. 分页必须带 `orderByFields=ObjectId`，否则 offset 翻页会漏/重。
3. 该服务还有其他图层（`Daily_Ports_Data` 600 万行、`Daily_Chokepoints_Data` 8 万行），别误连。
4. 中国港口只有 117 个，小于国内"规模以上港口"口径（约 200+），原因是 PortWatch 只收有 AIS 显著活动的港口。