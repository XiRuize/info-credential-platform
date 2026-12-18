# gulf-sourcing-agent 同步探查报告

- 探查时间：2026-12-17T12:37:47+08:00
- 外部仓库：`C:\Users\生升\Documents\deepseek-harness\default-workspace\gulf-sourcing-agent`
- Git：`c57ddbec88` 2026-12-17 12:37 c57ddbe feat(P1 数据): 剔除 ST/退市风险公司（清理 23 家）+ cninfo 公告扩充至 7,830 条（工作区无未提交改动）
- 文件追踪：312 个文件 / 106.7 MB；SQLite：78.0 MB

## 本次变化

- 新增 312 / 修改 0 / 删除 0；外部 SQLite 有变化
- 与花旗杯相关的变更（前 40 条）：
  - added: README.md
  - added: data/dataroom/chamber_email.csv
  - added: data/dataroom/company_email.csv
  - added: data/dataroom/estimate_anchor.csv
  - added: data/dataroom/manifest.json
  - added: data/dataroom/source_portal.csv
  - added: data/dataroom/sovereign_channel.csv
  - added: data/dataroom/tender_estimate.csv
  - added: data/dataroom/tender_notice.csv
  - added: data/gulf_sourcing.sqlite3
  - added: data/schema/001_core_tables.sql
  - added: data/schema/002_core_tables.sqlite.sql
  - added: data/schema/003_dataroom.sqlite.sql
  - added: data/schema/004_entities.sqlite.sql
  - added: data/schema/005_entity_graph_v2.sqlite.sql
  - added: data/schema/006_cninfo.sqlite.sql
  - added: data/schema/007_listed_contacts.sqlite.sql
  - added: data/schema/008_sanctions.sqlite.sql
  - added: data/schema/009_trade_flow.sqlite.sql
  - added: data/schema/010_cninfo_announcements.sqlite.sql
  - added: data/schema/011_listed_profile.sqlite.sql
  - added: data/schema/README.md
  - added: data/sources/README.md
  - added: data/sources/aeo/verify_company.py
  - added: data/sources/cninfo/__init__.py
  - added: data/sources/cninfo/adapter.py
  - added: data/sources/cninfo/announcement_adapter.py
  - added: data/sources/comtrade/__init__.py
  - added: data/sources/comtrade/adapter.py
  - added: data/sources/comtrade/cn-exports-to-sa-2020-2024.csv
  - added: data/sources/comtrade/fetch_trade.py
  - added: data/sources/comtrade/sa-imports-2020-2024.csv
  - added: data/sources/dataroom/convert_xlsx.py
  - added: data/sources/directory/seed_8504_final.csv
  - added: data/sources/directory/seed_8504_transformer.csv
  - added: data/sources/directory/seed_8544_cable.csv
  - added: data/sources/directory/seed_8544_final.csv
  - added: data/sources/importyeti/ingest_bl.py
  - added: data/sources/record_refusals.py
  - added: data/sources/saber/ingest_query.py
  - ……其余 53 条见 state/历史记录

## 已同步落盘（自动，可重复执行）

| 落盘位置 | 内容 | 行数/文件 |
|---|---|---|
| `数据存储模块\raw\ds_gulf_dataroom` | 中东 dataroom CSV（tender_notice/company_email/chamber_email 等） | 8 个文件 |
| `数据存储模块/raw/ds_un_sanctions/records.jsonl` | UN 安理会综合制裁名单（对外公开 XML，外部仓适配器解析后入 sanctions_name） | 3665 行 |
| `数据存储模块/raw/ds_un_comtrade_sa/records.jsonl` | UN Comtrade 沙特进口（HS 8504/8544/8536，2020-2024） | 120 行 |
| `数据存储模块/raw/ds_gulf_tender_estimate/records.jsonl` | 中东招标台账·估算表（内部 dataroom，来源 xlsx 见各行 source_file） | 220 行 |
| `数据存储模块/raw/ds_gulf_estimate_anchor/records.jsonl` | 中东招标台账·估算基准与锚点（内部 dataroom） | 76 行 |
| `数据存储模块/raw/ds_gulf_sovereign_channel/records.jsonl` | 中东主权基金采购通道（内部 dataroom） | 96 行 |
| `数据存储模块/raw/ds_gulf_source_portal/records.jsonl` | 中东招标信源门户台账（内部 dataroom） | 257 行 |
| `数据获取模块/external_sync/gulf_sourcing_agent/code_ref/` | 上游可复用代码/规则原文快照（供 diff 与人工复核） | 9 个文件 |

## 接入约定

- 数据表由 `数据存储模块/warehouse/build.py::load_gulf_reuse()` 读 `数据存储模块/raw/<dataset>/records.jsonl` 写入 `07_market` 并生成 06 证据行；`ds_un_sanctions` / `ds_un_comtrade_sa` / `ds_gulf_tender_estimate` / `ds_gulf_estimate_anchor` / `ds_gulf_sovereign_channel` / `ds_gulf_source_portal` 已登记。
- `ds_gulf_dataroom`（含 tender_notice 24k+ 与联系人 CSV）仅本地 raw 存档：tender_notice 与既有 `sovereign_tenders` 大面积重合，待做差集后再决定是否增量并入 `04_signal.tender`。
- 上游 `pipeline/` 代码改动只进入 `code_ref/` 并在本报告标出，不自动覆盖已适配的 `数据获取模块/reuse/gulf_sourcing/`；需运行相关单测后再人工采用。
- 联系方式 CSV 只落 `数据存储模块/raw/`（已被 .gitignore 忽略），不入 git、不转售。

## 下一步

- 若 `data/dataroom/tender_notice.csv` 或外部 `gulf_sourcing.sqlite3` 出现新行，复查 `ds_gulf_tender_delta` 差集与新增数据源。
- 若 `pipeline/` 匹配/制裁/到期模块有更新，复核 `数据获取模块/reuse/gulf_sourcing/` 并补测试。
