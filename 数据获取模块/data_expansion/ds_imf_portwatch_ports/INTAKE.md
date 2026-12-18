# INTAKE · ds_imf_portwatch_ports（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_imf_portwatch_ports` |
| 路径 | `platform/raw/ds_imf_portwatch_ports/`（3 页原件 + records + manifest + source） |
| 记录数 | **2,071**（records 2.54 MB） |
| dir_sha256 | `2552bdd28dcbdca1…` |
| captured_at / as_of | 2026-12-17T16:02:53+08:00 / 2026-12-17 |
| license | IMF PortWatch，CC BY 4.0 口径，需署名 |

## 2. 主键与字段
- 主键：`fields.portid`（`portXXXX`）；辅助键 `fields.locode`（1,480 个有值）
- 关键字段：`portname, fullname, country, iso3, continent, lat, lon, locode, vessel_total, vessel_container,
  vessel_dry_bulk, vessel_general_cargo, vessel_roro, vessel_tanker, industry_top1~3,
  share_country_maritime_import/export`

## 3. 建议落库
- **建议层**：`07_market`（市场/地理主数据）或新建 `geo` 类表。建议表名 `port_master`：
  `port_id PK, locode, name, fullname, country_iso3, continent, lat, lon, vessel_total, vessel_container,
   vessel_dry_bulk, vessel_general_cargo, vessel_roro, vessel_tanker, industry_top1..3,
   share_import, share_export, record_id, captured_at`
- 与既有 `company` 无直接 join；与**未来的航线/运价表**通过 `portid` 或 `locode` 关联。
- evidence：`excerpt` 取 `title`（"Fullname (LOCODE) — ISO3 大洲"）；`content_sha256` = 该记录所属页文件的 `raw_sha256`。

## 4. 样例（完整 5 条见 `samples.jsonl`）
| portid | 港口 | LOCODE | ISO3 | 集装箱船 | 前三大货类 |
|---|---|---|---|---|---|
| port1325 | Tsuruga, Japan | — | JPN | 77 | Mineral Products / Wood / Vegetable |
| （中国港口 2 条、全球枢纽 2 条、无 LOCODE 1 条见样例文件） | | | | | |

## 5. 使用注意
1. `vessel_count_*` 是**快照**，不能算同比；要做趋势必须接日度港口数据（批次 2）。
2. `share_country_maritime_*` 是**本国份额**，跨国家横比无意义。
3. 29% 港口无 LOCODE，与中文港名对齐时建议「中文名 → portid」人工映射表，不要用名称模糊匹配。
4. `industry_top*` 是英文 HS 大类，需与 HS 章节表映射后才能与 `company.industry` 对齐。