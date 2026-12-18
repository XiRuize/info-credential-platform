# 专题分析层（analysis）

职责：面向具体业务主题，把 `数据存储模块/database` 的只读数据（及 `分析产物/企业出海识别/out` 的评分 CSV）加工为地图/图谱/链条/看板可直接消费的分析载荷。当前有 4 个专题：`shipping.py`（港航）、`enterprise.py`（出海意愿 OEI/ODR/OCC）、`flows.py`（物流·资金流·信息流）、`network.py`（企业关联图谱 + 全球供应链上下游链条），由 `数据分析模块/app` 的 `export`（快照）与 `serve`（API）调用；全部只读、无业务数字写死、空值返回 null。

## 港航专题 `shipping.py`

数据源：`数据存储模块/database/08_chain.sqlite3`（只读），包含：

| 表 | 内容 | 规模 |
|---|---|---|
| `port_master` | IMF PortWatch 港口快照：港口、国别、坐标、到港船舶艘次（按船型）、主要货类 | 2,071 个港口 / 180 个国家 |
| `chokepoint_daily` | 28 个海上咽喉点每日通行艘次与载重吨容量 | 2019-01-01 至最新日期，81,312 行 |
| `commodity_trade_flow` | UN Comtrade 国家间商品贸易流（年度/月度） | 中国对 10 个伙伴国有 2024/2025 年度伙伴级拆分 |
| `freight_index` / `lpi_score` | 运价指数（CCFI/SCFI）与物流绩效指数 | 最新一期 |

### 口径（页面同步展示，不混算）

- **港口吞吐 = AIS 到港船舶艘次快照**（按船型），不是吨位吞吐；不同港口快照窗口一致，但不能当作年度吞吐。
- **咽喉点 = 当日通行艘次 + 载重吨容量（DWT）**，卡口不等于港口，不可与港口艘次混算。
- **贸易流 = 国家间年度贸易额（value_usd）**，仅中国有伙伴国拆分；流向线是中国↔伙伴国，不是港口 OD。
- **坐标**：港口来自 PortWatch；28 个咽喉点由 `CHOKEPOINT_META` 静态地理补齐；贸易流用 `COUNTRY_CENTROIDS` 国家中心点近似。

### 对外接口

- `build_shipping_map(con)` → 完整地图载荷（schema `compass.v4.shipping/1`）：
  - `meta` / `summary` / `type_meta`（运输类型、中文名、颜色）
  - `ports[]`：id/name/country/iso3/continent/lat/lon/total/types/industries/import_share/export_share/rank/evidence
  - `top_ports{}`：各船型 TOP 10 港口
  - `chokepoints[]`：坐标、当日通行、载重吨容量、30 日均值、change_pct、zscore、近 60 日序列
  - `chokepoint_watch[]`：按较 30 日均值变动绝对值排序的 6 个咽喉
  - `flows[]`：贸易流（含 from/to 坐标、中文国名、商品、价值、重量）
  - `trade_insight` / `freight` / `lpi`
- `port_detail(con, portid)` → 单个港口完整记录（含原始字段 `raw`）；未知 id 返回 `None`。

### 消费方

- 快照：`python -m 数据分析模块.app export` 把载荷写入快照顶层 `shipping`，并计入 counts。
- API：`GET /api/v4/shipping`、`GET /api/v4/ports`（两者等价返回完整载荷）、`GET /api/v4/ports/{portid}`。
- 前端：`前端模块/v4/app.js` 的 `renderPorts()` 用 Leaflet 渲染全球港航地图（`#/ports`）。
- 测试：`测试模块/test_app_v4.py::test_shipping_map_snapshot_and_api` 校验快照、API 与数据库实时计数一致。
---

## 出海意愿专题 `enterprise.py`

数据源：`数据分析模块/分析产物/企业出海识别/out/企业出海评分_全量.csv`（6,193 行 × 57 列，UTF-8-BOM）+ 同目录 `校验结果.json`（收敛效度 AUC / 阳性样本）+ `compass.company_360`（行业 / 省份 / 阶段元数据补齐）。

- `build_enterprise_payload(con) -> dict`（schema `compass.v4.enterprise/1`）：
  - `method`：OEI 六分项与权重（行为信号 30 / 收入暴露 25 / 落地金额与国别 20 / 境外主体识别 10 / 知识产权国际化 10 / 规模与能力 5）、战略分类规则、ODR 四档、OCC 四档；
  - `summary`：n、六档战略分类（n / share / 各档 OEI·ODR·OCC 均值）、ODR 档、OCC 档、置信度、分位（p10–p90）、`validation` 三项 AUC、行业 Top15、省份 Top12、口径计数；
  - `rows[company_id]`：精简 42 字段（oei / 六个分项 / odr / occ / strategy / odr_level / occ_tier / confidence / overseas_ratio / 金额与事件计数等，含 name / industry_l1 / province / stage）；
  - `top`：OEI / ODR / OCC 三榜各 50。
- `company_score(con, company_id) -> dict | None`：单公司分数 + 百分位 + `oei_parts`（六分项 value/max），未知返回 None。
- 代码映射：CSV 的 `secucode`（如 `300308.SZ`，北交所 `.NQ` 按数值代码对齐到 `.BJ`）→ `CN:300308.SZ`，与 `company_360.company_id` 对齐。
- 消费方：快照顶层 `enterprise`；API `GET /api/v4/enterprise`、`GET /api/v4/enterprise/{company_id}`；`queries.company_detail()["enterprise_score"]`；前端 `#/enterprise` 与企业 360 的 OEI 卡片。

## 三流专题 `flows.py`

`build_flows_payload(con) -> dict`（schema `compass.v4.flows/1`），把「全球供应链三流」加工为看板载荷：

- `logistics`：港口/咽喉/到港艘次/CCFI·SCFI 概览（复用 `shipping.shipping_summary` 口径）、28 个咽喉点最新通行与变动、CCFI 分航线 12 条、LPI Top、中国 LPI、Top10 港口；
- `capital`：SAFE 分地区跨境收支（`07_market.region_flow_month`，最新月 2026-11，36 地区 × 8 项结构 + 83 个月全国序列）、结售汇分地区（累计期 2026-CUM）、主要货币汇率（11 个，含近一年涨跌）、利率（SHIBOR 8 档 / LPR / SOFR / 中美 3M 利差）、ODI 目的地（事件与金额区间，未披露单列）；
- `info`：统一出海事件月度分布、事件类型构成、国别 Top12、全球招标国别 Top10、10 条政策监管状态、近期政策（优先关税/贸易救济等出海相关类别，`policy_doc.title` 为空时回退为「发布方 · 类别」）。
- 口径注记随载荷返回（`notes`）：资金流为 SAFE 亿美元口径、港口为到港艘次快照不可与年度吞吐混算、ODI 金额为公告区间等。
- 消费方：快照顶层 `flows`；API `GET /api/v4/flows`；前端 `#/flows`。

## 图谱与供应链链条专题 `network.py`

- `company_graph(con, company_id, limit=12) -> dict | None`（schema `compass.v4.graph/1`）：中心公司 + 最新报告期前五大股东（剔除港交所中央结算/公募/券商通道等名义持有人噪声）+ 同受同一控股股东的兄弟公司 + 海外国家/地区节点（国别敞口/ODI/统一事件）+ 行业节点；节点带 `detail.rows`（展示用 k/v 行）与 `link`（企业 360 链接），边带 `kind` 与 `label`；未知公司返回 None。
- `supply_chain_payload(con) -> dict`（schema `compass.v4.chain/1`）：12 个商品（原油、铁矿石未烧结/烧结、铜矿砂、大豆、液化天然气、精炼铜、烟煤、未锻轧铝、棕榈油、玉米、尿素）的「上游资源国 → 进口规模 → 政策监管 → 物流节点（伙伴国代表港口）→ 下游出口/相关行业企业」链条数据；全部来自 `08_chain`（`commodity_trade_flow` 中国视角 reporter='China'，World 行为合计、伙伴行算份额）与 `company_360`，行业映射为规则映射（商品→行业，非官方分类）并在 `notes` 标注。
- 消费方：API `GET /api/v4/graph/company/{company_id}?limit=`、`GET /api/v4/supply-chain`；快照顶层 `supply_chain`；前端 `#/graph`、`#/chain`（图谱为实时 API，离线快照给出提示）。
- 测试：`测试模块/test_app_v4_views.py`（8 项）对上述四个载荷与数据库/CSV 实时对账，并检查前端新视图契约与无 CDN。
