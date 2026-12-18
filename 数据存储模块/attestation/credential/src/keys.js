// C2 keys —— ES256 签发密钥的加载/生成与持久化。
// keys/ 目录不入库（见 .gitignore）；演示环境一把发行方密钥即可。
import { generateKeyPair, exportJWK, importJWK } from "jose";
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const KEY_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "keys");
const KEY_FILE = join(KEY_DIR, "issuer_es256.json");

/** 加载或生成发行方 ES256 密钥对。返回 CryptoKey + JWK。 */
export async function loadIssuerKeys() {
  if (existsSync(KEY_FILE)) {
    const saved = JSON.parse(readFileSync(KEY_FILE, "utf8"));
    return {
      issuer: saved.issuer,
      kid: saved.kid,
      privateKey: await importJWK(saved.privateJwk, "ES256"),
      publicKey: await importJWK(saved.publicJwk, "ES256"),
      publicJwk: saved.publicJwk,
    };
  }
  const { publicKey, privateKey } = await generateKeyPair("ES256", {
    extractable: true,
  });
  const privateJwk = await exportJWK(privateKey);
  const publicJwk = await exportJWK(publicKey);
  const kid = "issuer-es256-" + Date.now().toString(36);
  const issuer = "https://citicup-2027.local/credential";
  mkdirSync(KEY_DIR, { recursive: true });
  writeFileSync(KEY_FILE, JSON.stringify({ issuer, kid, privateJwk, publicJwk }, null, 2));
  return {
    issuer,
    kid,
    privateKey: await importJWK(privateJwk, "ES256"),
    publicKey: await importJWK(publicJwk, "ES256"),
    publicJwk,
  };
}
