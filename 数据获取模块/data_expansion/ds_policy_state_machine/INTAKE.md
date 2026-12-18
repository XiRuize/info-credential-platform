# INTAKE · ds_policy_state_machine（给采集工程智能体 B）

## 1. 落盘
| 项 | 值 |
|---|---|
| dataset_id | `ds_policy_state_machine` |
| 路径 | `数据存储模块/raw/ds_policy_state_machine/` |
| 记录数 | **10**（10 个品类的政策状态机） |
| dir_sha256 | 见 `_manifest.json` |
| 性质 | **人工模型**（`is_manual=true`），依据来自 `ds_policy_registry` |

## 2. 结构（一条记录就是一个状态机）

```
fields.current_state   {code, since, note, basis}
fields.triggers[]      {from, to, condition, lag}
fields.next_state      {code, label, condition}
fields.window          {effective_rule, review_cycle, transition}
fields.compliance_actions[] {when, action, owner, output}
fields.mutation_signals[]   {signal, source, threshold, action}
fields.handoff         {to, package[], fields[]}
fields.evidence[]      {title, url, date}
fields.is_manual       true
```

## 3. 建议落库
- **建议层**：`05_intel`（政策事件/推断层）。建议三张表：
  - `policy_state`：`policy_key PK, name, regulator, state_code, since, note, basis, updated_at`
  - `policy_transition`：`policy_key, from_code, to_code, condition, lag_days, source_url`
  - `policy_action`：`policy_key, state_code, when_label, action, owner, output`（合规动作清单，可直接生成待办）
- **不要**把状态机当证据（evidence）：证据是 `ds_policy_registry`。状态机是推断，应标 `is_estimate=false` 但 `is_manual=true`。
- 与商品表的 join：`scope_hs6 → commodity_trade_flow.hs6`；与产品线：按 `regulator`/`scope` 人工映射六条银行产品线。

## 4. 用法示例（合规待办自动生成）

```
输入：policy_key=soybean_import, 当前 S2, 公告日 2026-11-09
输出：T+0 监控公告 → T+1 重算美豆到岸价 → T+3 调整船期
      → 负责人：合规/贸易/分析；交付物：关税变动日志/原产地成本对比/压榨利润敏感性
```

## 5. 使用注意
1. **不能当法律意见**：状态是人工判断，正式决策需法务复核原文。
2. **不写数字**：税率、配额、退税率一律"以当期公告为准"；需要数字时去 `ds_policy_registry` 找原文。
3. **S2 的判定标准**：必须有已生效的限制措施；"可能收紧"只能给 S1。
4. 更新方式：改脚本里的 `POLICIES` 再重跑，`records.jsonl` 与 `originals/state_machine_source.json` 同步刷新，哈希自动变化便于审计。