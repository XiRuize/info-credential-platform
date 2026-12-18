# 数据分析模块

职责：把存储层的数据变成可核验的规则判断、查询结果、专题分析载荷与产品快照。包含 v3 核心引擎、v4 只读应用层、专题分析层（港航 / 出海意愿 / 三流 / 图谱与供应链链条），以及 v0 派生数据构建器。

## 目录

| 子目录 | 作用 |
|---|---|
| `core/` | 规则/认知/查询引擎：配置、规范化、证据、抽取、阶段推断、需求映射、实体解析、血缘、v3 查询与只读 API（原 `compass/*.py`） |
| `app/` | v4 只读应用层：`db.py` 只读连接（挂载 8 个域库）、`queries.py` KPI/榜单/证据/审计查询、`export.py` 快照导出、`serve.py` API + 静态页面 |
| `analysis/` | 专题分析层：`shipping.py`（港航地图载荷：港口/咽喉/贸易流/运价/LPI）；`enterprise.py`（出海意愿 OEI/ODR/OCC，读 `分析产物/企业出海识别/out/企业出海评分_全量.csv`）；`flows.py`（物流·资金流·信息流三流载荷）；`network.py`（企业关联图谱 `company_graph` + 12 商品全球供应链上下游链条 `supply_chain_payload`）；说明见 [`analysis/README.md`](analysis/README.md) |
| `verification/` | 存证验真与披露（C5–C6）：`export.py` 证据包导出、`verify.py` 离线验真、`disclosure/` 四角色裁剪与字段承诺、`cli.py` 命令行、`web/` 纯前端验真页；说明见 [`verification/README.md`](verification/README.md) |
| `product_builders/` | v0 派生数据构建器：企业实体层、渠道台账、联系与触达渠道层 |
| `data/` | 派生数据：`entities.json`、`channels.json`、`contacts.json`、`market.json` 与 `v4/` 快照（生成物，git 忽略） |
| `文档/` | v3 验收说明、产品与洞察等未迁出的历史文档（产品级报告统一归档到 `产品开发报告与调研/`） |

## 常用命令（仓库根目录）

```powershell
python -m 数据分析模块.app export                 # 从 v4 分域多库导出快照到 数据分析模块/data/v4/（含 enterprise / flows / supply_chain）
python -m 数据分析模块.analysis.shipping          # 直接打印港航分析摘要（调试用）
python -m 数据分析模块.analysis.enterprise        # 打印出海意愿 OEI/ODR/OCC 分布摘要（调试用）
python -m 数据分析模块.analysis.flows             # 打印三流载荷摘要（调试用）
python -m 数据分析模块.analysis.network           # 打印企业关联图谱与供应链链条摘要（调试用）
python -m 数据分析模块.app serve --port 8788      # v4 只读 API + 页面（http://127.0.0.1:8788/）
python -m 数据分析模块.verification.cli verify package.json --anchor-key <hex>  # 离线验真
python -m 数据分析模块.core.cli serve --port 8787 # v3 旧终端（冻结快照）
python 数据分析模块\product_builders\build_entities.py
```

## 文档索引

- 产品级报告（设计说明、口径定义、业务与获客、产品蓝图、技术选型、全局规划、洞察简报、架构图）：[`产品开发报告与调研/README.md`](../产品开发报告与调研/README.md)
- 数据仓库设计与字典：[`数据存储模块/文档/数据仓库分域多库-设计与字典.md`](../数据存储模块/文档/数据仓库分域多库-设计与字典.md)
- v3 交付验收说明：`文档/v3-交付验收说明.md`
- 专题分析层（港航 / 出海意愿 / 三流 / 图谱与供应链链条）：[`analysis/README.md`](analysis/README.md)
- 存证验真与角色披露：[`verification/README.md`](verification/README.md)
- v4 数据洞察简报：[`产品开发报告与调研/洞察简报/v4数据洞察简报.md`](../产品开发报告与调研/洞察简报/v4数据洞察简报.md)
- 五层架构图：[`产品开发报告与调研/架构图/五层架构-20261130/layers-architecture.html`](../产品开发报告与调研/架构图/五层架构-20261130/layers-architecture.html)