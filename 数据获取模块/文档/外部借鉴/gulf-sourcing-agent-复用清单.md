# gulf-sourcing-agent 复用清单与同步机制

> 来源仓库：`C:\Users\生升\Documents\deepseek-harness\default-workspace\gulf-sourcing-agent`
> 首次接入：2026-12-17（源仓库 HEAD `c57ddbe`，之后由每日探查任务持续追踪）
> 定位：外部平行项目与出海罗盘在「中东招标 / 合规筛查 / 贸易流向 / 渠道台账」上高度重合；本目录记录**直接复用**的部分、落盘位置与边界，不做整库拷贝。

## 1. 探查与追踪机制

| 组件 | 路径 | 说明 |
|---|---|---|
| 同步脚本 | `数据获取模块/scripts/gulf_sourcing_sync.py` | 扫描外部仓全部文件 sha256 + git HEAD/状态，与上次快照 diff；同步可复用数据与代码原文快照；写状态、历史与报告 |
| 状态快照 | `数据获取模块/external_sync/gulf_sourcing_agent/state.json` | 上次扫描的完整文件清单（path → size/mtime/sha256）与外部 SQLite 摘要 |
| 变更历史 | `数据获取模块/external_sync/gulf_sourcing_agent/history.jsonl` | 每次运行一行摘要（commit / diff 数量 / 同步行数） |
| 上游代码快照 | `数据获取模块/external_sync/gulf_sourcing_agent/code_ref/` | 9 个复用候选文件的原文副本，用于 diff；不自动覆盖已适配代码 |
| 合规源注册表 | `数据获取模块/external_sync/gulf_sourcing_agent/reference/gulf_sources_registry.json` | 外部 `rules/sources/registry.json` 副本（含 20 个源合规边界） |
| 自动报告 | `数据获取模块/文档/外部借鉴/gulf-sourcing-agent-同步报告.md` | 每次运行刷新：commit、变更文件、已同步表行数、下一步提示 |

运行方式：

```powershell
$py = "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
& $py scripts\gulf_sourcing_sync.py            # 探查 + 同步 raw + 写报告
& $py scripts\gulf_sourcing_sync.py --no-sync  # 只看 diff
```

已创建**本地定时任务**（每天 11:23）：触发后由智能体运行上述脚本，若有相关变更，复核 `数据获取模块/reuse/gulf_sourcing/`、重建 v4 并复跑 `verify` / 单测，最后汇报变化；无变化时短报「无变化」。

## 2. 已直接复用的代码

复制到 `数据获取模块/reuse/gulf_sourcing/`，只做包内导入适配（`sanctions.py` 的 `pipeline.resolve.entities` → `.entities`），未改核心逻辑：

| 模块 | 源文件 | 用途 |
|---|---|---|
| `entities.py` | `pipeline/resolve/entities.py` | 企业名称归一化 `normalize_name` + 确定性实体归并 `resolve`（信用代码/海关码优先，同名不同码记冲突） |
| `deadline.py` | `pipeline/tender/deadline.py` | 招标截标日解析与 open/closed/unknown 分类 |
| `sanctions.py` | `pipeline/verify/sanctions.py` | 按归一化名称精确筛查制裁名单；零命中 ≠ 合规通过 |
| `comtrade_fetch.py` | `data/sources/comtrade/fetch_trade.py` | UN Comtrade 抓取器（节流/缓存/429 退避），供后续增量更新使用 |

回归测试：`测试模块/test_gulf_reuse.py`（6 个用例：归一化、实体归并、截标解析、制裁筛查、同步 raw 清单、07 落表行数）。

## 3. 已接入 v4 的数据（6 个数据集，逐行证据）

数据落 `数据存储模块/raw/<dataset_id>/records.jsonl`（已被 `.gitignore` 忽略）；由 `数据存储模块/warehouse/build.py::load_gulf_reuse()` 写入 `07_market`，每条记录生成一条 06 证据（内容哈希幂等），登记为独立数据集并封存审计。

| dataset_id | 内容 | 行数 | 来源 |
|---|---|---:|---|
| `ds_un_sanctions` | UN 安理会综合制裁名单（名称+别名，归一键 `name_norm`） | 3,665 | UN 公开 XML，经外部仓 `sanctions_name` 表导出 |
| `ds_un_comtrade_sa` | UN Comtrade 沙特进口（HS 8504/8544/8536，2020–2024，世界/中国/欧盟五国） | 120 | UN Comtrade 公开 API，外部仓 `trade_flow` 表导出 |
| `ds_gulf_tender_estimate` | 中东招标·估算表（成本/预算/报价/毛利区间） | 220 | 内部 dataroom 扫描台账 xlsx |
| `ds_gulf_estimate_anchor` | 中东招标·估算基准与锚点 | 76 | 同上 |
| `ds_gulf_sovereign_channel` | 主权基金采购通道（PIF/NEOM 等） | 96 | 同上 |
| `ds_gulf_source_portal` | 中东招标信源门户台账（257 条，含可达性/阻断原因） | 257 | 同上 |

接入后 v4 口径：**数据集 24 → 30；证据 68,767 → 73,201（+4,434）；verify 27 → 33 项（新增 6 项证据引用检查，全 0 违规）；单测 126 → 132 全通过**。

### 仅存档、暂不入库的重合资产

落 `数据存储模块/raw/ds_gulf_dataroom/`（9 个文件，25.9 MB，本地 raw，不入 git）：

- `tender_notice.csv`（24,580 行）与外部 SQLite `tender_notice`（24,865 行）：与现有 `04_signal.tender`（24,171 行 / 24,104 个 distinct notice_no）高度重合；外部多出约 319 个 distinct `notice_no`。为避免双份证据重复计数与状态口径冲突，本轮先存档，差集并入 `04_signal.tender` 留待下一轮（需先去重并统一 `window_state`/`due_date` 口径）。
- `company_email.csv`（5,971 行）/ `chamber_email.csv`（57 行）：`01_master.company` 已有 6,187 家有邮箱，`07_market.chambers` 已有 57 条，本轮不重复导入；联系人数据只落本地 raw，不入 git、不转售。

## 4. 口径边界

- 制裁名单仅做名称归一后的**精确筛查线索**，未做实体消歧、未递归股权穿透，零命中不代表合规通过，输出不得写成「已通过制裁合规」。
- Comtrade 为**进口来源结构**（CIF 金额），不是中标结果，也不能单独证明替代可行；欧盟五国是子集，年度数据可能被修订。
- 中东招标估算/锚点/通道/门户均为**内部台账口径**，估算值不是官方预算，须保留 `confidence`/`anchor_basis` 字段。
- 源仓联系人 CSV 涉及个人信息，仅本地 `数据存储模块/raw/`（已忽略）保存，不进入 git。