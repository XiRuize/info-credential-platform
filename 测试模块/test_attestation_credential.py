# -*- coding: utf-8 -*-
"""C2 凭证服务测试：Node 依赖与源码存在时，运行上游 service.test.js。"""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRED_DIR = ROOT / "数据存储模块" / "attestation" / "credential"


class TestCredentialService(unittest.TestCase):
    def test_files_present(self):
        for rel in ("package.json", "src/service.js", "src/server.js", "src/cli.js", "test/service.test.js"):
            self.assertTrue((CRED_DIR / rel).is_file(), rel)

    def test_node_service_suite(self):
        if shutil.which("node") is None:
            self.skipTest("node 不可用")
        if not (CRED_DIR / "node_modules").is_dir():
            self.skipTest("请先在 credential/ 下执行 npm ci")
        proc = subprocess.run(
            ["node", "--test", "test/service.test.js"],
            cwd=CRED_DIR, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()