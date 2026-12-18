# run_notes · ds_gleif_lei_ashare

## 环境

- Windows 10（10.0.26300）/ Git Bash / Python 3.12.12
- 依赖：**仅标准库**（urllib / sqlite3 / threading / queue / hashlib）
- 读：`数据存储模块/database/01_master.sqlite3`（只读，`company.credit_code`）
- 写：仅 `数据存储模块/raw/ds_gleif_lei_ashare/` 与 `数据获取模块/data_expansion/ds_gleif_lei_ashare/`

## 命令

```bash
# 小样（12 家）
python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --limit 12 --workers 4

# 全量（6,155 家；断点续跑：已存在的 originals/responses/<code>.json 会跳过）
python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --workers 8

# 不重新请求，用已有原件重建 records/manifest（已验证 sha256 可复算）
python 数据获取模块/data_expansion/ds_gleif_lei_ashare/fetch_ds_gleif_lei_ashare.py --no-download
```

## 运行结果

```
[输入] 待查 A 股主体 6155 家（master 库 credit_code 18 位）
[落盘] 已取得响应 5894 份
[匹配] 命中公司 1995/6155 = 32.4%，LEI 记录 2009 条
[封存] rows=2009 dir_sha256=c644a39a4828929d
```

- 请求数：首轮 6,143 次中 6,141 成功、2 家 429（各 3 次退避后仍失败）+ 补抓 2 次成功 = 约 6,151 次
- 并发：8 线程，单请求约 1.5 s，每请求 50 ms 间隔
- 墙钟：首轮 16:47 ~ 17:21（约 34 分钟）+ 17:27 补抓 2 家
- 下载量：约 8.35 MB（5,896 份小响应）
- 输出：`records.jsonl` 2,009 行 / 2.8 MB；`coverage.jsonl` 6,155 行；`_manifest.json`

## 自检

| 检查 | 结果 |
|---|---|
| `rows` 与 `records.jsonl` 行数一致 | 2,009 = 2,009 ✅ |
| 每份响应都有 sha256 且能复算 | 5,896 份全部登记；`--no-download` 重算 `dir_sha256` 不变 ✅ |
| `raw_ref` 可定位 | `originals/responses/91440300192185379H.json#data[lei=300300B0014H14403084]` 可在原件中检索到 ✅ |
| `company_hint.unified_social_credit_code` 与查询键一致 | 100% ✅ |
| 失败是否如实留痕 | 首轮 2 家 429 已记录并已补抓成功，最终 `no_response=0`；两家确无 LEI（`no_lei`）✅ |
| `captured_at` | 取该份响应文件 mtime（批次跨 34 分钟，不糊成一个时间）✅ |

## 复现要点 / 坑

1. **不要用 `filter[entity.legalAddress.country]=CN` 做全量**：107,326 条 × 530 KB/页，本机 11–17 KB/s，约 5.5 小时。
2. GLEIF 支持 `fields[lei-records]=…` 的 **JSON:API 稀疏字段集，但对嵌套路径不生效**（只会返回 `lei`），
   试过 `entity.legalName` / `entity.legalAddress.city` 等组合均被忽略，只能拿全量对象。别在这上面浪费时间。
3. 一个信用代码可能对应多个证券代码（A/B 股、多地上市），因此「查询行数 6,155 ≠ 唯一代码 5,896」，
   `coverage.jsonl` 按 `secucode` 一行，`records` 按 `lei` 一行，统计口径要分清。
4. `registeredAs` 是**精确**匹配（不是模糊），所以命中即 100% 可信；但也意味着信用代码里有任何字符差异（如老版 15 位）就查不到。
5. HTTP 429/5xx 需单独退避；4xx（除 429）直接放弃并记录，不要无脑重试。
6. 沙箱偶发把中文 stdout 误判为越权路径，重定向到文件再读即可。