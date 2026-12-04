// C2 测试（node:test）。DoD：与我们签的能互验；选择性披露可用；篡改必失败。
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// 测试用独立 KEY_DIR，避免污染开发密钥
process.env.KEY_DIR_OVERRIDE ??= "";

import { loadIssuerKeys } from "../src/keys.js";
import {
  createIssuerInstance,
  createVerifierInstance,
  issueCredential,
  verifyCredential,
} from "../src/service.js";
import { startServer } from "../src/server.js";
import { stripDisclosure } from "../src/service.js";

async function freshSetup() {
  const dir = mkdtempSync(join(tmpdir(), "c2-test-"));
  // keys.js 的 KEY_DIR 由模块常量决定——这里用环境变量重启不可行，
  // 因此直接构造内存密钥（生成一次，不落盘）。
  const { generateKeyPair, exportJWK, importJWK } = await import("jose");
  const { publicKey, privateKey } = await generateKeyPair("ES256", { extractable: true });
  const publicJwk = await exportJWK(publicKey);
  const keys = {
    issuer: "https://citicup-2027.local/credential",
    kid: "test-key-1",
    privateKey,
    publicKey: await importJWK(publicJwk, "ES256"),
    publicJwk,
  };
  const issuer = await createIssuerInstance(keys);
  const verifier = await createVerifierInstance(keys);
  rmSync(dir, { recursive: true, force: true });
  return { keys, issuer, verifier };
}

test("签发→独立实例互验通过，DoD『与我们签的能互验』", async () => {
  const { issuer, verifier } = await freshSetup();
  const token = await issueCredential(issuer, {
    sub: "T-2026-0001",
    vct: "https://citicup-2027.local/vct/tender/v1",
    amount_minor: 38525000000,
    koujing: "active",
  });
  assert.ok(token.startsWith("eyJ"), "应输出 compact SD-JWT");
  const result = await verifyCredential(verifier, token, ["sub", "amount_minor"]);
  assert.equal(result.verified, true);
  assert.equal(result.payload.amount_minor, 38525000000);
});

test("篡改 payload 任一字符 → 验签失败并给出原因", async () => {
  const { issuer, verifier } = await freshSetup();
  const token = await issueCredential(issuer, { sub: "X-1", vct: "https://c/v1", n: 1 });
  const parts = token.split(".");
  const payload = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8"));
  payload.n = 999;
  parts[1] = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const tampered = parts.join(".");
  const result = await verifyCredential(verifier, tampered);
  assert.equal(result.verified, false);
  assert.ok(result.reason);
});

test("选择性披露：持有方出示→可见；扣下→仍可验但不可见", async () => {
  const { issuer, verifier } = await freshSetup();
  const token = await issueCredential(
    issuer,
    { sub: "E-1", vct: "https://c/v1", bidder_share: 0.35, project: "Oman road" },
    { _sd: ["bidder_share"] },
  );
  // 出示完整 token：bidder_share 可见
  const presented = await verifyCredential(verifier, token);
  assert.equal(presented.verified, true);
  assert.equal(presented.payload.bidder_share, 0.35);
  // 持有方扣下 bidder_share 的披露段：验签仍通过，但字段不可见
  const stripped = stripDisclosure(token, "bidder_share");
  assert.notEqual(stripped, token);
  const withheld = await verifyCredential(verifier, stripped);
  assert.equal(withheld.verified, true, "扣下披露不破坏凭证有效性");
  assert.ok(!("bidder_share" in withheld.payload));
  assert.equal(withheld.payload.project, "Oman road");
});

test("requiredClaims 缺失 → fail-closed", async () => {
  const { issuer, verifier } = await freshSetup();
  const token = await issueCredential(issuer, { sub: "X-2", vct: "https://c/v1" });
  const result = await verifyCredential(verifier, token, ["amount_minor"]);
  assert.equal(result.verified, false);
});

test("HTTP 服务端到端：/issue → /verify", async () => {
  const { server, port } = await startServer({ port: 0 });
  try {
    const health = await fetch(`http://127.0.0.1:${port}/health`).then((r) => r.json());
    assert.equal(health.ok, true);
    const { token } = await fetch(`http://127.0.0.1:${port}/issue`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ claims: { sub: "O-9", vct: "https://c/v1", amount_minor: 100 } }),
    }).then((r) => r.json());
    assert.ok(token);
    const verdict = await fetch(`http://127.0.0.1:${port}/verify`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token, required_claims: ["amount_minor"] }),
    }).then((r) => r.json());
    assert.equal(verdict.verified, true);
    assert.equal(verdict.payload.amount_minor, 100);
  } finally {
    server.close();
  }
});
