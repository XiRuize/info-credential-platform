# run_notes · ds_policy_registry

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库。

## 命令
```bash
python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py --dry-run --max-pages 1 --detail-limit 0
python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py            # 全量（含 25 条详情页）
python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py --max-pages 1 --detail-limit 5
```

## 运行结果（2026-12-17 17:2x +08:00）
```
[mof_tariff] 抓到 10 条 / 页 × 3 页
[mofcom_remedy] 抓到 36 条
[chinatax] 抓到 24 条（第 2 页失败）
[mof_accounting] 抓到 33 条
[封存] rows=123 分类={'关税': 30, '贸易救济': 36, '税收': 24, '会计准则': 33}
```
- 请求：7 次列表 + 25 次详情 = 32 次，全部 200（1 次 404 见下）
- 墙钟约 1 分钟

## 自检
| 检查 | 结果 |
|---|---|
| rows 与行数一致 | 123 = 123 ✅ |
| 原件全部登记、哈希可复算 | 6/6 ✅ |
| `raw_ref` 可定位到 `originals/<源>_pN.html#link[i]` | ✅ |
| `pub_date` 解析率 | 关税/税收/会计较高；贸易救济为 0（站点 URL 不含日期） |

## 坑
1. **贸易救济站点的 URL 不含日期**（`/myjjdc/art/2026/art_xxx.html` 只有年份），
   `pub_date` 全为空——**没有用文件名猜月份**，如实留空。
2. **税务总局第 2 页 URL 拼接错误**：`index.html/index_1.html` 应为 `index_1.html`，导致一次 404。
   已在 `source_status` 记录失败，未重试（避免无意义重复）。
3. 部委页面编码混杂：`utf-8` 解不出来要回退 `gb18030`（财政部老页面）。
4. 列表页里混有「网站地图」「京ICP」等噪声，用关键词+长度双过滤。
5. 详情页提 `doc_no` 的正则对「商务部公告2026年第62号」有效，对「税委会公告2026年第X号」需兼容全角括号。