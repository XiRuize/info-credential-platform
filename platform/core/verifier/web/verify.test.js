// 网页验证核心（verify.js）与 Python 验证器的一致性测试。
// 证据包 fixture 由 pytest 生成并经环境变量传入。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { verifyEvidencePackage } from "./verify.js";

test("JS 验证器与 Python 验证器同判：合法证据包 pass", async () => {
  const pkg = JSON.parse(readFileSync(process.env.EVIDENCE_FIXTURE, "utf8"));
  const r = await verifyEvidencePackage(pkg, process.env.ANCHOR_KEY_HEX);
  assert.equal(r.status, "pass", JSON.stringify(r.checks, null, 2));
});

test("JS 验证器：篡改链条目 → fail 并指明 chain_segment", async () => {
  const pkg = JSON.parse(readFileSync(process.env.EVIDENCE_FIXTURE, "utf8"));
  pkg.chain_segment.entries[2].payload_hash = "sha256:" + "ff".repeat(32);
  const r = await verifyEvidencePackage(pkg, process.env.ANCHOR_KEY_HEX);
  assert.equal(r.status, "fail");
  assert.ok(r.checks.some((c) => c.check === "chain_segment" && !c.ok));
});

test("JS 验证器：篡改锚点根 → fail", async () => {
  const pkg = JSON.parse(readFileSync(process.env.EVIDENCE_FIXTURE, "utf8"));
  pkg.anchor.root = "sha256:" + "cc".repeat(32);
  const r = await verifyEvidencePackage(pkg, process.env.ANCHOR_KEY_HEX);
  assert.equal(r.status, "fail");
  assert.ok(r.checks.some((c) => c.check === "root_consistency" && !c.ok));
});
