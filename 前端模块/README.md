# 前端模块

职责：承载「出海罗盘」的浏览器端页面与静态资源，只读消费 `数据分析模块/data` 的快照或 `数据分析模块/app` 提供的只读 API。

## 目录

| 子目录 | 作用 |
|---|---|
| `v4/` | **现行 v4 单页应用**：`index.html`、`style.css`、`app.js`、`vendor/`。原生 JS + hash 路由，11 个主视图（01 总览 / 02 企业 360 / 03 需求与机会池 / 04 阶段与分布 / 05 港航地图 / 06 证据审计 / 07 口径与边界 / **08 出海意愿** / **09 物流·资金流·信息流** / **10 供应链链条** / **11 企业关联图谱**）+ 证据抽屉 |
| `v3_legacy/` | v3 旧单文件终端：`compass.html`（离线单文件，18 视图）及模板 `compass.template.html`、`compass.css`、`compass.js` |
| `v0_demo/` | v0 离线 demo：`index.html`（数据内联，双击即开） |
| `文档/` | `演示脚本-5分钟.md`、`截图/`（v3/v4 页面截图）、`产品层说明-历史说明.md` |

## 启动与离线打开

```powershell
# 启动 v4 只读 API + 页面（默认自动重新导出快照）
python -m 数据分析模块.app serve --port 8788
# 浏览器打开 http://127.0.0.1:8788/ ，港航地图入口：http://127.0.0.1:8788/#/ports

# 离线：先导出快照，再直接双击 前端模块/v4/index.html
python -m 数据分析模块.app export
```

离线时 `前端模块/v4/app.js` 会读取 `../../数据分析模块/data/v4/snapshot.js`；HTTP 模式下由服务端 `/data/v4/` 提供 `数据分析模块/data/v4/`。

## v4 港航地图视图（`#/ports`）

- **布局**：中间为真实地图（Leaflet 1.9.4，`vendor/leaflet/`），左右为可收起/展开的图标面板（收起后保留边缘箭头按钮）。
- **左侧控制面板**：运输流类型（全部船型 / 集装箱 / 干散货 / 杂货 / 滚装 / 油轮）按钮，按所选类型控制港口圆点与咽喉菱形的**明暗、大小与颜色**；图层开关（港口 / 咽喉 / 贸易流）；贸易流筛选（年份 2024/2025、流向、商品；选商品后其余商品淡化为背景）；底图切换（浅色 / 标准 / 离线轮廓）；重置视角。
- **中间地图**：2,071 个港口用 `L.canvas + circleMarker` 渲染；28 个海上咽喉用菱形 `divIcon`；贸易流向线用弧线（进口青绿实线 / 出口朱红虚线，线宽随年度贸易额变化，按商品筛选时其余淡化为背景）。点击港口或咽喉节点会 `flyTo` 放大并弹出简示框（港口：名称、所属国别、当前船型/全部到港艘次、主要货类；咽喉：当日通行、较 30 日均值、DWT 容量与日期）。
- **右侧信息面板**：选中节点的完整详情（含按船型拆解、到港艘次/份额或 60 日趋势 sparkline、证据链接）；当前船型 TOP 10 港口榜（点击聚焦并弹框）；咽喉要道异动（较 30 日均值）；运价与 LPI；口径注记与来源。
- **底图与离线兜底**：浅色（Esri Light Gray Base + Reference，无需 API Key）、标准（Esri World Street Map）、离线轮廓（`vendor/countries-110m.js` 世界国家 TopoJSON + `vendor/topojson-client.min.js`）。在线瓦片连续失败会自动切到离线轮廓底图。
- **口径**：港口吞吐为 IMF PortWatch AIS 到港船舶艘次快照（非吨位吞吐）；咽喉为当日通行艘次/载重吨容量；贸易流为 UN Comtrade 国家间年度贸易额（非港口 OD）；所有数字来自快照 `shipping` 段或 `/api/v4/shipping`，页面不写死业务数值。分析层见 [`../数据分析模块/analysis/README.md`](../数据分析模块/analysis/README.md)。

## v4 多模态视图（08–11）

- **08 `#/enterprise` 出海意愿**：KPI（评分主体 / 战略分类 / 有境外收入 / OEI 中位数与 P90）、六档战略分类分布（n·share·OEI/ODR/OCC 均值）、OEI/ODR/OCC 五分位刻度、战略×行业×省份×搜索筛选 + 三分数排序榜单（Top 50，点击进企业 360）、**OEI×OCC 四象限 SVG 散点**（点击气泡进 360）、口径与收敛效度（三项 AUC + 阳性样本）。数据来自快照 `enterprise`（`analysis/enterprise.py`）。
- **09 `#/flows` 物流·资金流·信息流**：顶部物流 KPI（港口 / 咽喉 / CCFI / SCFI / 到港艘次）；物流区块（CCFI 分航线、咽喉异动列表，点击展开明细，链接到 `#/ports`）；资金流区块（SAFE 分地区跨境收支双向条、全国月度收支三线 sparkline、结售汇分地区、主要货币汇率与近一年涨跌、SHIBOR/LPR/SOFR/中美 3M 利差、ODI 目的地 TOP12、跨境与结售汇项目结构表）；信息流区块（月度事件图、事件类型构成、国别分布、10 条政策监管状态、招标国别 TOP10、近期政策）。所有可点条目在 `#flowDetail` 展开。数据来自快照 `flows`（`analysis/flows.py`）。
- **10 `#/chain` 全球供应链链条**：12 个商品 chips + 全商品进口额对比条切换；五节点可点击链条「上游·资源国 → 进口规模 → 政策监管 → 物流节点 → 下游·出口/行业企业」，点击节点在 `#chainDetail` 展开（进口伙伴份额、金额/同比/单价/参考价格、政策状态、伙伴国代表港口、出口伙伴、规则映射行业、相关主体 OEI 前列并可跳转 360/图谱）。数据来自快照 `supply_chain`（`analysis/network.py`）。
- **11 `#/graph` 企业关联图谱**：候选来自 `enterprise.top.oei` 前 50（可搜索，支持 `#/graph?id=<company_id>` 直达）；纯 SVG 环形初始化 + 斥力/引力迭代布局，节点按 kind 着色（company 中心 / shareholder / country / industry），边带标签；点击节点在右侧 `#graphDetail` 展示 `detail.rows` 与「打开企业 360 →」链接，点击空白重置。图谱数据走实时 API `GET /api/v4/graph/company/<id>?limit=12`（`V4.api=false` 时给出友好提示）。
- **企业 360 详情页**：新增「出海意愿评分（OEI / ODR / OCC）」卡片（三分数 + 战略标签 + 境外占比 + 六分项条形 + 「查看关联图谱 →」入口）。
- **截图**：`文档/截图/v4-enterprise.png`、`v4-flows.png`、`v4-chain.png`、`v4-graph.png`、`v4-company-oei.png`（2026-12-18 真页截图）。

> v4 采用零构建单页结构，全部视图的渲染函数都在 `v4/app.js` 内；新增样式统一用 `x-` 前缀追加在 `style.css` 末尾。