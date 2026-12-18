# 测试模块

职责：覆盖数据获取解析、核心规则、v4 应用层、港航地图分析/API、v3 冻结库契约、页面/接口契约与历史存证内核（JCS/哈希链/Merkle/Store/离线验真/角色披露）的回归测试（当前 231 项）。

## 运行（仓库根目录）

```powershell
python -m unittest discover -s 测试模块 -q
```

> 存证测试的 Python 依赖：`pip install -r 数据存储模块/attestation/requirements.txt`；C2 凭证服务测试需在 `数据存储模块/attestation/credential/` 下执行 `npm ci`，缺依赖时自动跳过；`node` 不可用时网页验真一致性用例自动跳过。

## 目录

- `test_*.py`：22 个测试文件，覆盖公告规则、数据抽取、字段归一、阶段推断、需求映射、管道解析/存储/序列/运行器、证据链、仓库契约、gulf 复用、v4 快照/API/只读约束、港航地图与 `/api/v4/ports`、出海意愿/三流/图谱/链条，以及存证内核 `test_attestation_{normalize,chain_store,verify,credential}.py`
- `fixtures/`：测试用离线样例（公告标题、巨潮页面、F10 页面 JSON）
- 测试临时目录：`临时工作目录/_test_tmp/`