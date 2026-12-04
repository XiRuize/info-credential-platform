// C6 网页验真核心 —— 纯 WebCrypto 实现，零外部资源，断网可用。
// 与 verify.py 检查项一一对应；本文件也用于 Node --test 自动化验证。
// 注意：index.html 内嵌了同一份逻辑，两处需保持同步。

const FORMAT = "icp-evidence-package";
const VERSION = 1;
const ANCHOR_ALGS = ["hmac-sha256", "rfc3161+ots"];

const te = new TextEncoder();

async function sha256Hex(bytes) {
  const d = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function hexToBytes(hex) {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

/** mini-JCS：仅用于链上条目 {payload_hash, prev_hash, seq}——键序已按 UTF-16 排定，
 * 值均为 ASCII hex / 整数，JSON.stringify 紧凑输出即等于 RFC 8785。 */
function miniJcsEntry(e) {
  return `{"payload_hash":${JSON.stringify(e.payload_hash)},"prev_hash":${JSON.stringify(e.prev_hash)},"seq":${e.seq}}`;
}

// RFC 6962：k = 小于 n 的最大 2 的幂
function splitK(n) {
  let k = 1;
  while (k * 2 < n) k *= 2;
  return k;
}

function expectedPathLen(index, treeSize) {
  if (treeSize <= 1) return 0;
  const k = splitK(treeSize);
  if (index < k) return 1 + expectedPathLen(index, k);
  return 1 + expectedPathLen(index - k, treeSize - k);
}

// 递归验证器：proof 自底向上
function calcRoot(leafHash, index, treeSize, proof) {
  function calc(i, n, path) {
    if (n === 1) {
      // RFC 6962 单叶：H(0x00 || leaf)
      const leaf = new Uint8Array(leafHash.length + 1);
      leaf[0] = 0;
      leaf.set(leafHash, 1);
      return crypto.subtle.digest("SHA-256", leaf);
    }
    const k = splitK(n);
    if (i < k) {
      return calc(i, k, path.slice(0, -1)).then((left) => {
        const buf = new Uint8Array(1 + left.byteLength + path[path.length - 1].byteLength);
        buf[0] = 1;
        buf.set(new Uint8Array(left), 1);
        buf.set(new Uint8Array(path[path.length - 1]), 1 + left.byteLength);
        return crypto.subtle.digest("SHA-256", buf);
      });
    }
    return calc(i - k, n - k, path.slice(0, -1)).then((right) => {
      const p = path[path.length - 1];
      const buf = new Uint8Array(1 + p.byteLength + right.byteLength);
      buf[0] = 1;
      buf.set(new Uint8Array(p), 1);
      buf.set(new Uint8Array(right), 1 + p.byteLength);
      return crypto.subtle.digest("SHA-256", buf);
    });
  }
  return calc(index, treeSize, proof);
}

export async function verifyEvidencePackage(pkg, anchorKeyHex) {
  const checks = [];
  const add = (name, ok, detail = "") => {
    checks.push({ check: name, ok, detail });
    return ok;
  };

  if (pkg.format !== FORMAT || pkg.version !== VERSION) {
    add("package_format", false, `format=${pkg.format} version=${pkg.version}`);
    return { status: "fail", checks, subject: null };
  }
  add("package_format", true);

  const subject = pkg.subject;
  const seg = pkg.chain_segment;
  const anchor = pkg.anchor;

  // 2. 链段完整性（对象哈希复算依赖完整 JCS，网页端不做——见 subject_hash 说明）
  let chainOk = true;
  let why = "";
  let prev = "genesis";
  for (let idx = 0; idx < seg.entries.length; idx++) {
    const e = seg.entries[idx];
    if (e.seq !== idx) {
      chainOk = false;
      why = `seq 断档于位置 ${idx}`;
      break;
    }
    if (e.prev_hash !== prev) {
      chainOk = false;
      why = `prev_hash 断链于 seq=${e.seq}`;
      break;
    }
    const canon = miniJcsEntry(e);
    const h = await sha256Hex(te.encode(canon));
    if ("sha256:" + h !== e.entry_hash) {
      chainOk = false;
      why = `entry_hash 复算不符于 seq=${e.seq}`;
      break;
    }
    prev = e.entry_hash;
  }
  if (chainOk) why = `${seg.entries.length} 条连续`;
  const ok2 = add("chain_segment", chainOk, why);

  // 3. 主体上链
  const ok3 =
    ok2 &&
    seg.leaf_index >= 0 &&
    seg.leaf_index < seg.entries.length &&
    add(
      "subject_on_chain",
      seg.entries[seg.leaf_index].payload_hash === subject.obj_hash,
      `leaf_index=${seg.leaf_index}`,
    );

  // 4. 包含证明
  let ok4 = false;
  try {
    ok4 = add(
      "inclusion_proof",
      proofLenOk(seg) &&
        (await calcRoot(hexToBytes(seg.entries[seg.leaf_index].entry_hash.slice(7)), seg.leaf_index, seg.tree_size, seg.inclusion_proof.map(hexToBytes)).then(
          (root) => "sha256:" + [...new Uint8Array(root)].map((b) => b.toString(16).padStart(2, "0")).join("") === seg.root,
        )),
      `tree_size=${seg.tree_size} proof_len=${seg.inclusion_proof.length}`,
    );
  } catch (e) {
    ok4 = add("inclusion_proof", false, String(e));
  }

  // 5. 根一致
  const ok5 = add("root_consistency", seg.root === anchor.root);

  // 6. 尺寸一致（截断检测）
  const ok6 = add(
    "tree_size_consistency",
    anchor.tree_size === seg.tree_size && seg.tree_size === seg.entries.length,
    `anchor=${anchor.tree_size} segment=${seg.tree_size} entries=${seg.entries.length}`,
  );

  // 7. 锚点 HMAC。序列化口径必须与 verify.py 完全一致：
  //    Python: json.dumps({alg,date,root,tree_size}, sort_keys=True, separators=(',',':'))
  //    键按字母序（alg<date<root<tree_size），紧凑分隔，无空格。
  let ok7 = false;
  if (ANCHOR_ALGS.includes(anchor.alg)) {
    const ordered = { alg: anchor.alg, date: anchor.date, root: anchor.root, tree_size: anchor.tree_size };
    const payload = JSON.stringify(ordered);
    const key = await crypto.subtle.importKey(
      "raw",
      hexToBytes(anchorKeyHex),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const sig = await crypto.subtle.sign("HMAC", key, te.encode(payload));
    const mac = [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
    ok7 = add("anchor_commitment", mac === anchor.mac, `alg=${anchor.alg} date=${anchor.date}`);
  } else {
    ok7 = add("anchor_commitment", false, `未知锚点算法 ${anchor.alg}`);
  }

  const status = [ok2, ok3, ok4, ok5, ok6, ok7].every(Boolean) ? "pass" : "fail";
  return { status, checks, subject };
}

function proofLenOk(seg) {
  return seg.inclusion_proof.length === expectedPathLen(seg.leaf_index, seg.tree_size);
}

// 供网页调用（非 module 环境挂 window）
if (typeof window !== "undefined") {
  window.icpVerify = verifyEvidencePackage;
}
