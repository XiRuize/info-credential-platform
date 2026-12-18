# 数据获取模块

职责：从公开信源抓取原始响应 → 解析为规范记录 → 落盘到 `数据存储模块/raw/`，是「采集可重跑、入库可重建、证据可回放」的第一段。

## 目录

| 子目录 | 作用 |
|---|---|
| `collect/` | 逐源采集器：巨潮公告全文检索、东财 F10 公司概况 / 十大股东 / 分地区收入 |
| `ingest/` | 各源解析入库与证据封存：公告、联系人、招标、多边采购、富豪、渠道、招聘缺口等 |
| `pipeline/` | 采集编排层（v4 正式入口）：源注册表、适配器、HTTP 客户端、落盘仓库、断点状态/并发锁、运行摘要 |
| `reuse/gulf_sourcing/` | 从 gulf-sourcing-agent 复用并适配的实体归一 / 截标日 / 制裁筛查 / Comtrade 抓取 |
| `data_expansion/` | 数据扩展智能体交付的三个数据集抓取脚本（GLEIF LEI、SAFE 分地区收付款/结售汇）及交付说明 |
| `external_sync/gulf_sourcing_agent/` | 外部仓同步状态、历史与参考代码（只读留档） |
| `scripts/` | `daily_update.ps1` 每日增量一键脚本、`gulf_sourcing_sync.py` 外部仓同步脚本 |
| `文档/` | 采集运行手册、信源分级/清单、数据扩展台账、外部借鉴报告、信源工程笔记 |

## 常用命令（仓库根目录）

```powershell
python -m 数据获取模块.pipeline list                 # 已注册源与最近状态
python -m 数据获取模块.pipeline fetch --source cninfo_ann --dry-run
python -m 数据获取模块.pipeline run-day --build --verify
.\数据获取模块\scripts\daily_update.ps1 -NoBuild
.\run_compass.cmd pipe list
```

## 文档索引

- `文档/采集体系-运行手册.md`：现行采集体系运行手册
- `文档/信源分级-L1至L4与采集合规.md`、`文档/信源清单.md`、`文档/信源清单-v1.md`
- `文档/数据扩展/工作日志.md`、`文档/数据扩展/数据源台账.md`
- `文档/外部借鉴/gulf-sourcing-agent-复用清单.md`、`文档/外部借鉴/gulf-sourcing-agent-同步报告.md`
- `文档/信源工程笔记-A股与商会邮箱通道实测.md`