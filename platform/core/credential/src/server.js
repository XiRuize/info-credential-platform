// C2 HTTP 服务：POST /issue { claims, disclosure_frame? } · POST /verify { token, required_claims? } · GET /health
// 面向 Python 侧（L3 凭证层）的调用边界，JSON in / JSON out。
import { createServer } from "node:http";
import { loadIssuerKeys } from "./keys.js";
import { createIssuerInstance, createVerifierInstance, issueCredential, verifyCredential } from "./service.js";

const PORT = Number(process.env.PORT ?? 8940);

async function readBody(req) {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  if (!chunks.length) return {};
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

export async function startServer({ port = PORT } = {}) {
  const keys = await loadIssuerKeys();
  const issuer = await createIssuerInstance(keys);
  const verifier = await createVerifierInstance(keys);

  const server = createServer(async (req, res) => {
    const json = (code, body) => {
      res.writeHead(code, { "content-type": "application/json; charset=utf-8" });
      res.end(JSON.stringify(body));
    };
    try {
      if (req.method === "GET" && req.url === "/health") {
        return json(200, { ok: true, issuer: keys.issuer, kid: keys.kid });
      }
      if (req.method === "POST" && req.url === "/issue") {
        const { claims, disclosure_frame: frame } = await readBody(req);
        if (!claims || typeof claims !== "object") return json(400, { error: "claims 必须是对象" });
        const token = await issueCredential(issuer, claims, frame);
        return json(200, { token });
      }
      if (req.method === "POST" && req.url === "/verify") {
        const { token, required_claims: required } = await readBody(req);
        if (typeof token !== "string") return json(400, { error: "token 必须是字符串" });
        return json(200, await verifyCredential(verifier, token, required));
      }
      return json(404, { error: "not found" });
    } catch (err) {
      return json(400, { error: String(err?.message ?? err) });
    }
  });
  await new Promise((r) => server.listen(port, "127.0.0.1", r));
  const boundPort = server.address().port;
  return { server, port: boundPort, issuer: keys.issuer };
}

// 直接运行才起服务；被测试导入时不监听。
if (process.argv[1] && process.argv[1].endsWith("server.js")) {
  startServer().then(({ port, issuer }) => console.log(`C2 credential service on http://127.0.0.1:${port} (issuer=${issuer})`));
}
