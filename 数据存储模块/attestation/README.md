# 数据存储模块 · 存证内核（attestation）

本目录承接历史 `origin/feat/c1-jcs-hash` 分支中已完成的 C1–C4 存证能力，作为**数据存储模块的下属功能**，与 v4 的 `06_evidence.sqlite3` 并存、互补。

## 一、能力与文件

| 历史编号 | 能力 | 落点 |
|---|---|---|
| C1 | RFC 8785 JCS 规范化、SHA-256、ULID、EventEnvelope、4 份 schema | `normalize/`、`schemas/` |
| C2 | SD-JWT 凭证签发/验签（Node ES256） | `credential/` |
| C3 | 追加式哈希链、RFC 6962 Merkle 包含证明、本地 HMAC 锚点 | `chain/` |
| C4 | 三分区 SQLite（Blob / 对象 / 链）+ 唯一写入口 + 决策与证据同事务 | `store/` |

验真、角色披露与离线 CLI/网页端位于 `数据分析模块/verification/`（C5–C6）。

## 二、与现有 v4 证据链的关系

- `数据存储模块/database/06_evidence.sqlite3`：**全量数据仓库的证据台账**。每一条 `evidence` 有 `content_sha256`、`evidence_id`，每个数据集有 `evidence_digest` 与 `audit_events` 顺序哈希链；由 `warehouse/verify.py` 逐条复算（59 项检查）。
- `数据存储模块/attestation/`：**面向外部交付的密码学存证内核**。把某个归一对象做成可离线验证的证据包：JCS 对象哈希 → 链上承诺 → Merkle 包含证明 → 锚点承诺；支持按角色裁剪和字段承诺，接收方无需回查平台。
- 两者不是二选一：`06_evidence` 保证“全量数据可回放到原文”，`attestation` 保证“单份证据包离开平台仍可独立验真”。

## 三、依赖与运行

```powershell
pip install -r 数据存储模块/attestation/requirements.txt
# 可选：Node 22+，用于 SD-JWT 凭证服务
cd 数据存储模块/attestation/credential
npm ci
npm test
npm start   # POST http://127.0.0.1:8940/issue | /verify | GET /health
```

Python 侧最小示例：

```python
from 数据存储模块.attestation import Store, LocalHmacAnchor
from 数据分析模块.verification import build_evidence_package, verify_evidence_package

store = Store(":memory:")
obj = store.put_object(
    obj_id="OBJ-1", obj_type="tender",
    payload={"title": "Oman road tender", "amount_minor": 38525000000},
    confidence="high", koujing={"kind": "active"},
)
store.append_chain(obj["obj_hash"])
key = b"demo-anchor-key-32-bytes-000000".ljust(32, b"0")
store.seal_day(LocalHmacAnchor(key))
pkg = build_evidence_package(store, "OBJ-1")
assert verify_evidence_package(pkg, key)["status"] == "pass"
```

离线验证 CLI：

```powershell
python -m 数据分析模块.verification.cli verify package.json --anchor-key <hex>
```

## 四、边界说明

- 当前锚点后端是 `LocalHmacAnchor`（本地 HMAC 演示级），**不等同于外部可信时间戳**；生产替换 RFC 3161 + OpenTimestamps 时接口不变。
- C2 凭证服务只在本地 `127.0.0.1` 监听；私钥落在 `credential/keys/`，已被 `.gitignore` 忽略，不入库。
- 历史 `face_b` B1–B4 的采集/实体/需求流水线未迁入：当前 `数据获取模块` 与 `数据分析模块` 已有 v4 实现，避免两套重复。
- A2 确认闸门仅有设计稿，已归档到 `数据存储模块/文档/存证-A2确认闸门设计.md`，未冒充已实现代码。