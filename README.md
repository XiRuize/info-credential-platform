# 信息流凭证平台（Information Credential Platform）

> **AI 时代的信息流存储、处理、分发平台**
> 参赛：第二十二届「花旗杯」金融创新应用大赛 · 花旗挑战赛道（出海罗盘）
> 本仓库为参赛主仓。当前版本：README v2（2026-11-30），覆盖两面全做的最新方案。

---

## 一、我们做什么

平台把"信息流"当成**事件**来处理，统一做四件事：**归一 → 凭证 → 存储 → 分发**。
同一套内核支撑两个业务面：

| 面 | 场景 | 事件来源 | 产出 |
|---|---|---|---|
| **A 商业流** | Agent 推送订单/服务/合同给人确认，银行/商户/中介各方出证 | Agent、人、支付各方 | 四类节点凭证（用户授权/模型决策/支付指令/风险控制）→ 争议证据包 |
| **B 情报流** | 公开信号（门户/公告/台账）→ 中资出海进度与跨境金融需求 | 政府门户、公告、存量台账 | 企业画像、需求匹配、标的清单 → 可离线验的证据包 |

一句话：**让信息流的接收方不必信任平台，就能自己验证。**

这条决定了三个设计取舍：
- 存储不是数据库，是「可独立复算的证据 + 原始载体」；
- 处理不是清洗，是「跨源异构 → 同一对象 + 可信度标注」；
- 分发不是查询接口，是「同一事实对不同角色给不同切片，切片离开平台仍可验」。

**合规边界（写进架构图，答辩可守）**：平台只存证与分发，**不持资金、不发起支付、不代持账户、不替人判责**。

---

## 二、架构

```
事件 ──▶ 归一 ──▶ 凭证 ──▶ 存储 ──▶ 分发
 ▲ Event   CIO      Credential  Store    Distribution
 │
两个入口                              四类受众
A 商业流（Agent↔人↔支付各方）          银行/商户/监管/客户经理
B 情报流（门户·公告·台账）
```

三条共同机制：**哈希与签名**（JCS 规范化后哈希）、**口径与置信度**（把「能不能用」做成字段）、**选择性披露**（切片离开平台仍可独立验）。

交互式架构图：`.archify/architecture-layers-20261130-150500/layers-architecture.html`
技术论证、层间契约、资产盘点与差距清单见 **[设计说明.md](设计说明.md)**。
业务、数据与获客视角（有哪些数据进来 / 怎么进来 / 怎么存储 / 解决什么问题 / 如何获得用户）见 **[docs/业务数据与获客设计.md](docs/业务数据与获客设计.md)**。

---

## 三、仓库结构

```
platform/
├─ core/                    凭证内核（两面共用）
│  ├─ schemas/              JSON Schema —— 唯一真源，代码从这里生成
│  ├─ normalize/            JCS 规范化 + 哈希 + 事件信封
│  ├─ credential/           Node 服务：SD-JWT 签发与验签
│  ├─ chain/                哈希链 + Merkle + 锚点
│  ├─ store/                Postgres schema + 迁移 + 事务封装
│  ├─ disclosure/           角色裁剪 + 阈值释放 + 证据包导出
│  └─ verifier/             离线验证器（CLI + 网页验真）
├─ face-a/                  商业流
│  ├─ adapters/             AP2 / 国内报文 → CIO
│  ├─ confirm/              确认闸门（nonce + 对象哈希 + 非 Agentic 界面）
│  ├─ nodes/                四类节点采集
│  └─ dispute/              六步核验 + 争议工作台
├─ face-b/                  情报流
│  ├─ ingest/               三档接入：API 直读 / 反代批量 / 浏览器兜底
│  ├─ normalize/            标的·企业·公告归一与口径判定
│  ├─ entity/               实体解析 + 企业实体层
│  ├─ needs/                板块 → 银行产品线映射与敞口估算
│  └─ views/                画像 / 清单 / 证据包
├─ web/                     统一前端（一个外壳，两个入口）
├─ docs/                    口径定义、信源清单（设计说明见根目录 设计说明.md）
└─ tests/                   单元 + 端到端 + 负向测试
```

---

## 四、模块清单（含验收标准）

> DoD = 完成定义。**没有 DoD 的模块等于没做。**

### 内核

| 编号 | 模块 | 关键产出 | DoD |
|---|---|---|---|
| **C0** | 领域模型 | `schemas/*.json`：EventEnvelope、CIO、四节点、五元组 | 所有代码从 schema 生成类型；改 schema 必须升版本 |
| **C1** | 规范化与哈希 | JCS 规范化 + SHA-256 + ULID | 有 KAT（已知答案测试）；同内容不同字段顺序→同哈希 |
| **C2** | 凭证签发 | Node 服务：SD-JWT 签发/验签/KB-JWT | 通过官方示例向量；与我们签的能互验 |
| **C3** | 证据链 | 追加写链 + Merkle 包含证明 + 每日外部锚点 | 篡改任意一条→验真失败；截断链尾→锚点比对失败 |
| **C4** | 存储 | Postgres schema + 原始载体对象存储 | 决策与证据**同事务**提交；故障注入后不出现"有日志无记录" |
| **C5** | 分发与披露 | 角色裁剪、阈值释放、证据包导出（Sigstore 结构） | 同一交易导出 4 个角色版本，交叉泄漏为 0 |
| **C6** | 离线验证器 | CLI + 网页：输入证据包→输出 pass/fail 与失败原因 | **断网状态下能验**；这是"不必信任平台"的证明 |

### 面 A（商业流）

| 编号 | 模块 | 关键产出 | DoD |
|---|---|---|---|
| **A1** | 协议适配 | AP2 open/closed 链路 → CIO；国内报文 mock | 能读官方示例；未知约束一律 fail-closed |
| **A2** | 确认闸门 | nonce + 对象哈希 + 人机确认页 + 留痕 | 重放同一确认→拒绝；确认后改对象→校验失败 |
| **A3** | 四节点采集 | 用户授权 / 模型决策 / 支付指令 / 风险控制 | 四类节点齐全才允许导出证据包 |
| **A4** | 争议核验 | 六步核验流水，每条断言带证据序号 | 只输出事实与缺失项，**不输出责任判定** |

### 面 B（情报流）

| 编号 | 模块 | 关键产出 | DoD |
|---|---|---|---|
| **B1** | 三档接入 | API 直读 / 反代批量 / 浏览器兜底，统一调度 | 每档都有真实源跑通；失败进日志并可重试 |
| **B2** | 归一与口径 | 标的/企业/公告统一 schema + 去重 + 置信度 | 台账 4,895 行可全量入库并标注口径 |
| **B3** | 实体解析 | 集团→合约方→执行主体三层；跨源同一 ID | 15 家实体可自动归并；人工可纠错并留痕 |
| **B4** | 需求映射 | 六条产品线 + 保函，强度加权 + 敞口区间 | 每条敞口都带 `is_estimate` 与依据文本 |
| **B5** | 视图 | 企业画像 / 市场信号 / 证据包下载 | 现场 30 秒出一条完整链路 |

### 前端与交付

| 编号 | 模块 | 关键产出 | DoD |
|---|---|---|---|
| **F1** | 统一前端 | 一个外壳两个入口（默认面 B） | 无业务逻辑；只读 JSON |
| **F2** | 文档交付 | 项目报告/商业计划/技术文档/原创性声明 | **中英双语**；赛方模板对齐 |

---

## 五、分工（三人）

| 成员 | 主责 | 模块 | 每周必须交付 |
|---|---|---|---|
| **@Billy-billy-max** | 凭证内核与后端 | C0 C1 C2 C3 C4 C6 | 一个可跑的内核里程碑 + 对应测试 |
| **@RIchardLiu-yz** | 面 B 数据工程 | B1 B2 B3 B4 | 一类源的全量入库 + 口径标注完整 |
| **@（仓库主）** | 面 A + 分发/前端 + 文档 | A1 A2 A3 A4 C5 F1 F2 | 一条端到端 demo 链路 + 文档一页 |

**为什么这样切**：内核是两面的公共依赖，必须一个人负责到底（接口稳定）；面 B 已有脚本基础，接手最快；面 A 是窄切片但要串起"人确认"这个体系锚点，适合放在能同时改前端与文档的人手上。

**交接纪律**
- 面 A / 面 B **只调用内核接口**，不直接读写内核的表；
- 前端**只读**后端产出的 JSON，不写业务逻辑；
- 任何人换掉，其他人能继续跑——这是判据。

**每周节奏**
- 周一 30 分钟：对齐本周接口变更（只在这个会改接口）
- 周三：接口冻结，之后改接口需 PR 说明
- 周五：演示（只演跑通的东西，不演 PPT）

---

## 六、接口契约（先定死，再写代码）

```json
// EventEnvelope —— 所有跨模块传递只有这一个外层
{
  "event_id": "01J...",            // ULID，全局唯一
  "type": "payment.authorized",     // 领域事件名
  "occurred_at": "2026-11-30T05:00:00Z",  // 一律 UTC，ISO 8601
  "actor": { "kind": "agent|user|system", "id": "..." },
  "subject": { "kind": "order|tender|entity", "id": "..." },
  "payload_hash": "sha256:...",     // 归一层算，JCS 之后
  "payload_ref": "s3://...",        // 大对象只给引用
  "sources": [{ "url": "...", "captured_at": "...", "snapshot_hash": "..." }]
}
```

四条硬约定：

1. **金额一律整数最小单位**（分），禁止 float。这是财务系统最容易埋雷的地方。
2. **时间一律 UTC**；窗口用半开区间 `[start, end)`。
3. **schema 是唯一真源**，代码从 schema 生成；手工改生成的类型一律 review 驳回。
4. **跨模块只传 `event_id` + 引用**，不传裸 JSON 大全。

---

## 七、技术选型（已定，不再讨论）

| 项 | 决定 | 理由 |
|---|---|---|
| 主语言 | **Python 3.12 + FastAPI** | 两面都能复用，招人容易 |
| 唯一 Node 服务 | `core/credential/`（SD-JWT） | PyPI 上的 SD-JWT 实现停在 2024-02，Node 侧活跃 |
| 数据库 | **PostgreSQL 单库** | 决策与证据必须**同事务**，拆库就没了这个保证 |
| 对象存储 | 本地文件系统（S3 兼容接口） | 原始载体不可变，按哈希寻址 |
| 前端 | 单页 + 原生 JS（不引框架） | 演示不需要构建链，减少故障面 |
| 哈希前置 | **JCS（RFC 8785）** | 不做规范化，同内容会算出不同哈希 |
| 锚点 | RFC 3161（快）+ OpenTimestamps（难篡改） | 双锚，防链尾截断 |
| 不做 | 区块链、OpenFGA、微服务拆分、K8s | 都会引入第二个存储或额外故障面 |

---

## 八、排期（设计先行，两面全做）

**规则**：每一阶段先把该阶段的 `schemas/` 与 mock 提交，再写实现。五层各自对着契约开发，不等上游跑通。

| 阶段 | 时间 | 交付 | 前置依赖 | 出口判据 |
|---|---|---|---|---|
| **S1** | 12-01 → 12-14 | C0 schema + 四个层间对象定稿；C1 JCS 与哈希（含 KAT）；B1 适配器接口 + 4 个实现；A1 骨架 | 无（唯一可开工的起点） | 一条事件从 L1 走到 L3 签出凭证 |
| **S2** | 12-15 → 12-28 | C3 链与锚点；C4 三分区落库 + 唯一写入口；B2 归一、B3 实体 | S1 的 schema 冻结 | 篡改任意一条→验真失败；4,895 行入库 |
| **S3** | 12-29 → 01-11 | C5 披露、C6 离线验证器；B4 需求映射；A2 确认闸门 | C4 查询接口 | **首个证据包可离线验**；01-04 报名前必须有可演示 |
| **S4** | 01-12 → 01-31 | A3 四节点、A4 争议核验；B5 视图；F1 统一外壳 | C6 验证器 | 面 A 端到端；两面共用一个外壳 |
| **S5** | 02-01 → 02-28 | 联调、负向测试、压测；中期报告 | S4 | 中期报告提交（02-28 前） |
| **S6** | 03-01 → 03-31 | 三件交付文档 + 双语 + 演示脚本 | 全部 | 最终报告提交（03-31 前） |

**关键路径**：C0 schema → C1 → C3/C4 → C6。C6（离线验证器）是全项目唯一能证明"不必信任平台"的模块，晚于它的一切都是装饰。

**可并行**：S1 一开始，B1/B2 与 A1/A2 就能对着 mock 开工，不必等内核。

**不可动的硬点**：01-04 报名截止 · 02-28 中期报告 · 03-31 最终报告 · 05-21~22 决赛。

---

## 九、工程铁律

1. **事实与估算分离**：台账原值 vs `合同额 × 系数`，后者永远带 `is_estimate` 与依据。
2. **缺失单列不补零**：金额未披露的项目计数显示，不参与求和。
3. **主口径优先**：主口径 385.25 亿美元、全部口径 463.08 亿美元是两个口径，界面同时显示并说明差异。
4. **拒绝也要留痕**：抓取失败、口径不明、被拦截，全部入库并在界面显示为缺失项。
5. **不宣称结论，只给可核引用**：每条判断后面跟证据序号。

---

## 十、协作

- **分支**：`main` 保护；`feat/<模块>-<简述>`；`fix/<简述>`。
- **提交**：`<模块>: <做了什么>`，例：`C3: 链路加入每日锚点与截断检测`。
- **PR**：至少 1 人 review；**改 schema 或口径必须同步改 `docs/`**。
- **不提交**：原始台账、门户原文、`.env`、登录态 profile、任何凭证。
- **数据合规**：只采公开可访问页面；控频；不绕过验证码/风控；遇拦截保留人工处理。

---

## 十一、现在就能开始的三个任务（各 1 天内可交付）

1. **C0/C1**（@Billy-billy-max）：写出 EventEnvelope 与 CIO 的 JSON Schema，并实现 JCS 规范化 + 哈希的单元测试（用 RFC 8785 附录向量做 KAT）。
2. **B1**（@RIchardLiu-yz）：把现有 `daily_tender_scan.py` 拆成「接入适配器接口 + 4 个实现」，不改行为，先让调用方统一。
3. **A2**（仓库主）：画出确认闸门的交互与字段（nonce、对象哈希、确认对象版本），确定"确认后对象被改"如何被检出。

---

## 十二、English Summary

**Information Credential Platform** — a storage / processing / distribution layer for the AI era, built on one kernel with two business faces.

Every information flow is treated as an event and normalized into a canonical object, then signed and hash-chained into a credential that can be verified **offline** by the receiving party. The kernel is shared by (A) an agent-commerce face — orders, contracts and confirmations witnessed across agent, user, bank, merchant and intermediaries — and (B) an intelligence face that turns fragmented public procurement signals into Chinese-enterprise global-expansion intelligence and cross-border banking product needs.

Three shared mechanisms: JCS-normalized hashing and signatures, explicit confidence/scoping fields, and role-scoped selective disclosure whose subsets remain independently verifiable outside the platform.

The platform stores and distributes evidence only: it never holds funds, initiates payments, or adjudicates liability.
