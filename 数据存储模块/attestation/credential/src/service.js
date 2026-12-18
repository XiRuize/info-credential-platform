// C2 SD-JWT 凭证签发与验签。
// 拼装：@sd-jwt/sd-jwt-vc（签发/选择性披露/KB-JWT）+ WebCrypto ES256。
// 约定（README 技术选型）：唯一 Node 服务；PyPI 侧 SD-JWT 实现停在 2024-02，故走 Node 侧。
import { SdJwtVcInstance } from "@sd-jwt/sd-jwt-vc";

const te = new TextEncoder();

/** 16 字节随机盐 → base64url 字符串（SaltGenerator 签名：(length) => string）。 */
function makeSalt() {
  return Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString("base64url");
}

/** 用 WebCrypto 造 signer/verifier（ES256）。
 * 库的 Signer 约定：返回 base64url 字符串；Verifier 收到的 signature 也是字符串。
 */
function makeCryptoHooks(keys) {
  return {
    signAlg: "ES256",
    signer: async (data) => {
      const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, keys.privateKey, te.encode(data));
      return Buffer.from(sig).toString("base64url");
    },
    verifier: async (data, signature) => {
      try {
        const sigBytes = typeof signature === "string" ? base64urlToBytes(signature) : signature;
        return await crypto.subtle.verify(
          { name: "ECDSA", hash: "SHA-256" },
          keys.publicKey,
          sigBytes,
          te.encode(data),
        );
      } catch {
        return false;
      }
    },
  };
}

function base64urlToBytes(s) {
  const b64 = s.replace(/-/g, "+").replace(/_/g, "/");
  return new Uint8Array(Buffer.from(b64, "base64"));
}

/** 签发方实例（持私钥）。 */
export async function createIssuerInstance(keys) {
  const hook = makeCryptoHooks(keys);
  return new SdJwtVcInstance({
    ...hook,
    issuer: keys.issuer,
    kid: keys.kid,
    saltGenerator: makeSalt,
    hasher: async (data) => new Uint8Array(await crypto.subtle.digest("SHA-256", te.encode(data))),
    hashAlg: "sha-256",
  });
}

/** 独立验签方实例（只持公钥）——"不必信任签发方进程"的互验入口。 */
export async function createVerifierInstance(keys) {
  const hook = makeCryptoHooks({ ...keys, privateKey: keys.publicKey });
  return new SdJwtVcInstance({
    ...hook,
    issuer: keys.issuer,
    kid: keys.kid,
    saltGenerator: makeSalt,
    hasher: async (data) => new Uint8Array(await crypto.subtle.digest("SHA-256", te.encode(data))),
    hashAlg: "sha-256",
  });
}

/**
 * 签发凭证。claims 为领域字段（金额一律整数最小单位）。
 * disclosureFrame 为选择性披露帧：对象层用 `_sd` 键列表，如 { _sd: ["bidder_share"] }；
 * 数组元素用 `_sd: [0, 2]` 索引列表。
 */
export async function issueCredential(issuerInstance, claims, disclosureFrame) {
  const payload = {
    iss: issuerInstance.issuer ?? undefined,
    ...claims,
    iat: Math.floor(Date.now() / 1000),
  };
  return disclosureFrame
    ? issuerInstance.issue(payload, disclosureFrame)
    : issuerInstance.issue(payload);
}

/**
 * 验签。required 缺一即 fail-closed（requiredClaimKeys）。
 * 返回 { verified, reason?, payload?, disclosures?, token }。
 */
export async function verifyCredential(verifierInstance, token, requiredClaims) {
  try {
    const options = requiredClaims?.length ? { requiredClaimKeys: requiredClaims } : undefined;
    const result = await verifierInstance.verify(token, options);
    return {
      verified: true,
      payload: result.payload,
      disclosures: result.disclosures ?? [],
      token,
    };
  } catch (err) {
    return { verified: false, reason: String(err?.message ?? err), token };
  }
}

/**
 * 持有方"扣下披露"：从 compact token 中剥掉指定字段的 disclosure 段。
 * SD-JWT 的选择性披露是持有方权利——同一凭证可按受众出示不同子集。
 */
export function stripDisclosure(token, claimKey) {
  const segments = token.split("~");
  const kept = segments.filter((seg) => {
    if (!seg) return true;
    try {
      const arr = JSON.parse(Buffer.from(seg, "base64url").toString("utf8"));
      return !(Array.isArray(arr) && arr[1] === claimKey);
    } catch {
      return true;
    }
  });
  return kept.join("~");
}
