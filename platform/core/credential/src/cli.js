#!/usr/bin/env node
// C2 CLI：genkey / issue / verify —— 供脚本与演示离线调用。
import { loadIssuerKeys } from "./keys.js";
import { createIssuerInstance, createVerifierInstance, issueCredential, verifyCredential } from "./service.js";

const [cmd, ...args] = process.argv.slice(2);

async function main() {
  if (cmd === "genkey") {
    const k = await loadIssuerKeys();
    console.log(JSON.stringify({ issuer: k.issuer, kid: k.kid }));
    return;
  }
  if (cmd === "issue") {
    const claims = JSON.parse(args[0]);
    const frame = args[1] ? JSON.parse(args[1]) : undefined;
    const keys = await loadIssuerKeys();
    const inst = await createIssuerInstance(keys);
    console.log(await issueCredential(inst, claims, frame));
    return;
  }
  if (cmd === "verify") {
    const token = args[0];
    const required = args[1] ? JSON.parse(args[1]) : [];
    const keys = await loadIssuerKeys();
    const inst = await createVerifierInstance(keys);
    console.log(JSON.stringify(await verifyCredential(inst, token, required), null, 2));
    return;
  }
  console.error("用法: cli.js genkey | issue '<claims json>' [disclosure_frame json] | verify '<token>' [required_claims json]");
  process.exit(1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
