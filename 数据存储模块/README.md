# 数据存储模块

职责：存放全部原始落盘、缓存状态、分域数据库与导出快照，并承载 v4 分域多库的构建与自检。

## 目录

| 子目录 | 作用 |
|---|---|
| `database/` | v4 现行分域多库：`01_master` 工商主体、`02_odi` 境外投资、`03_patent` 知识产权、`04_signal` 公告/中标/招标、`05_intel` 推断、`06_evidence` 唯一证据源、`07_market` 市场/渠道、物化总库 `compass.sqlite3` |
| `database/sql/` | 七个域库的建表 SQL（schema 真源） |
| `database/build_manifest.json`、`verify.json` | 最近一次 v4 构建清单与一致/证据链自检报告 |
| `legacy_v3/` | v3 冻结库 `compass.sqlite3`、`schema.sql`、旧 `build_manifest.json`（v4 构建的 LEGACY 只读输入与旧页面快照来源） |
| `raw/` | 原始响应与规范记录落盘（`raw/<dataset_id>/records.jsonl`、`originals/` 等，运行生成，git 忽略） |
| `cache/` | 断点状态、并发锁、日志、探针与信源注册表缓存（运行生成） |
| `exports/` | v3 快照 `snapshot.json` 与每日运行摘要 `runs/<日期>.json`（运行生成） |
| `warehouse/` | `build.py` 分域建库 + 物化总库 + 证据链；`verify.py` 只读自检 |
| `attestation/` | 存证内核（C1–C4）：`normalize/` JCS/ULID/Envelope、`chain/` 哈希链/Merkle/锚点、`store/` 三分区 SQLite、`schemas/` 4 份 schema、`credential/` SD-JWT Node 凭证服务 |
| `文档/` | 分域多库设计与数据字典、v3 架构与口径、v3 运行说明、存证-A2确认闸门设计 |

> 存证内核依赖：`pip install -r 数据存储模块/attestation/requirements.txt`；Node 凭证服务在 `数据存储模块/attestation/credential/` 下另行 `npm ci && npm test`。

> 说明：`raw/`、`cache/`、`exports/`、`database/*.sqlite3*` 与 `legacy_v3/*.sqlite3*` 为本地大数据/运行产物，已在 `.gitignore` 中忽略，不入 git。

## 常用命令（仓库根目录）

```powershell
python -m 数据存储模块.warehouse.build      # 重建 7 个域库 + 物化总库 + 证据链 + manifest/verify
python -m 数据存储模块.warehouse.verify     # 只读自检：一致性检查 + 证据链逐条哈希
.\run_compass.cmd build
.\run_compass.cmd verify
```

## 文档索引

- `文档/数据仓库分域多库-设计与字典.md`：v4 现行数据字典
- `attestation/README.md`：存证内核（C1–C4）能力、与 `06_evidence` 的分工、离线验真示例
- `文档/存证-A2确认闸门设计.md`：历史分支 A2 设计稿（未实现代码）
- `文档/数据中枢-v3-架构与口径.md`：v3 历史架构与口径
- `文档/数据中枢v3-运行说明.md`：v3 数据中枢与旧 Web 终端运行说明