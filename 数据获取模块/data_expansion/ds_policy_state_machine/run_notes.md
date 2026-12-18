# run_notes · ds_policy_state_machine

## 环境
Windows 10 / Git Bash / Python 3.12.12；仅标准库；**不联网**（只读 `ds_policy_registry` 做证据校验）。

## 前置
```bash
python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py
```

## 命令
```bash
python 数据获取模块/data_expansion/ds_policy_state_machine/build_ds_policy_state_machine.py
```

## 运行结果（2026-12-17 17:2x +08:00）
```
[校验] 证据未入库=无
[封存] rows=10 状态分布={'S0': 3, 'S2': 4, 'S1': 3}
```

## 自检
| 检查 | 结果 |
|---|---|
| 10 个品类，7 个要素齐全 | ✅ 每条都含 current/triggers/next/window/actions/signals/handoff |
| `evidence[].url` 能在条文库中找到 | ✅ 0 失配 |
| `is_manual=true` | ✅ 10/10 |
| 原始建模源登记且哈希可复算 | ✅ |
| 不写具体税率/配额数字 | ✅ 全部改为"以当期公告为准"或"待核" |

## 坑
1. **条文库的 URL 是唯一可校验的锚点**：标题会因栏目改版变化，`source_url` 不会。所以 evidence 以 URL 为准，校验也按 URL 做。
2. **别把"列表里有公告"当成"政策已生效"**：公告日 ≠ 生效日，`window.effective_rule` 专门写清这一点。
3. **状态码必须克制**：只有在有明确限制措施时才给 S2；"可能收紧"一律 S1。这条自律写进了建模说明，避免状态膨胀失去意义。
4. 改一条状态机 = 改 `POLICIES` 数组 = 重跑；`records.jsonl` 与 `originals` 会同时更新，哈希自动变，便于审计。