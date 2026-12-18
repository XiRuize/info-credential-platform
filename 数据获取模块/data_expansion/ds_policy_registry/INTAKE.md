# INTAKE · ds_policy_registry（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_policy_registry` |
| 路径 | `数据存储模块/raw/ds_policy_registry/`（6 个列表页原件） |
| 记录数 | **123**（关税 30 / 贸易救济 36 / 税收 24 / 会计准则 33） |
| dir_sha256 | `50d1f778f450…` |
| as_of | 2026-12-16 |
| license | 政府公开信息，注明来源 |

## 2. 主键与字段
- 主键：`source_url`（唯一 URL，去重依据）；`record_id = POL_<hash>`
- 关键字段：`category / issuer / doc_no / pub_date / effective_date / keywords[] / excerpt / url`

## 3. 建议落库
- **建议层**：`06_evidence`（证据）+ `05_intel`（政策事件）。建议表名 `policy_document`：
  `doc_id, category, issuer, doc_no, pub_date, effective_date, title, url, excerpt, record_id`，
  主键 `doc_id`，唯一索引 `url`。
- **建议再做一张 `policy_keyword_hit`**（doc_id, keyword, hit）用于"政策突变信号"检索——
  关键词清单见脚本 `KEYWORDS`（关税/出口管制/配额/两证/原产地/豁免…）。
- evidence：`excerpt` 取 `fields.excerpt`；`content_sha256` = `detail_sha256`（有详情页时）否则 `raw_sha256`。

## 4. 样例（4 条见 `samples.jsonl`）
| 日期 | 类别 | 标题 |
|---|---|---|
| 2026-11-09 | 关税 | 关于调整对原产于美国的进口商品加征关税措施的公告 |
| 2025-12-31 | 关税 | 关于发布《中华人民共和国进出口税则（2026）》的公告 |
| 2026-04-28 | 关税 | 关于对非洲建交国实施零关税举措的公告 |
| 2026- | 贸易救济 | 商务部公告2026年第56号（乙叉降冰片烯反倾销立案） |

## 5. 使用注意
1. **`pub_date` 为空不等于没有日期**：贸易救济站点 URL 不带日期，需按栏目归档页补；
   不要用文件名/序号去猜月份。
2. **不要假设"列表最新=政策最新"**：栏目排序可能是按发布而非按生效。
3. **效力状态（失效/废止）不在本表**：判"当前有效"必须回到原文或另建效力表。
4. 海关税则/监管条件**未接入**，任何"税则号列对应的监管证件"判断都不能只靠本表。