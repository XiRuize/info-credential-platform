# 数据分析模块 · 存证验真与角色披露（verification）

本目录承接历史 `origin/feat/c1-jcs-hash` 分支的 C5–C6 能力，作为**数据分析模块的下属功能**。

## 目录

| 文件 | 作用 |
|---|---|
| `export.py` | `build_evidence_package(store, obj_id)`：导出完整证据包（对象 + 链 + Merkle 证明 + 锚点） |
| `verify.py` | `verify_evidence_package(pkg, anchor_key)`：Python 离线全量验证，逐项 pass/fail |
| `cli.py` | 断网 CLI：`python -m 数据分析模块.verification.cli verify <package.json> --anchor-key <hex>` |
| `disclosure/` | 角色裁剪（regulator / buyer / competitor / public）、字段承诺、manifest HMAC 与角色包验证 |
| `web/` | 纯前端离线验真页（`verify.js` 与 Python 验证器同判，无外链依赖） |

## 依赖

- Python：`pip install -r 数据存储模块/attestation/requirements.txt`
- 网页端：Node 22+，无 npm 依赖（仅 `node --test` 做一致性测试）

## 验证口径

- 完整包 8 项检查：`package_format`、`subject_hash`、`chain_segment`、`subject_on_chain`、`inclusion_proof`、`root_consistency`、`tree_size_consistency`、`anchor_commitment`。
- 角色包 10 项检查：在链条侧 7 项基础上增加 `disclosure_manifest`、`field_commitments`、`no_uncommitted_field`。
- 离线验真不访问网络，不依赖平台进程；锚点当前是本地 HMAC 演示后端（生产可换 RFC 3161 / OpenTimestamps）。

## 测试

```powershell
python -m unittest discover -s 测试模块 -q
cd 数据分析模块/verification/web
node --test verify.test.js      # 需先由测试生成 EVIDENCE_FIXTURE 和 ANCHOR_KEY_HEX
```