import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestProjectValidation(unittest.TestCase):
    def test_cases(self):
        # 准备一条完整、正确的数据
        valid = {
            "project_name": "海外设备采购项目",
            "company_name": "甲有限公司",
            "source_url": "https://example.com/notice/001",
            "captured_at": "2026-12-02T02:00:00Z"
        }

        # 0 表示接受，1 表示因数据不合格而拒绝
        cases = [
            ("正常数据", valid, 0),
            ("企业名称为空", dict(valid, company_name=""), 1),
            (
                "缺少项目名称",
                {k: v for k, v in valid.items() if k != "project_name"},
                1
            ),
            ("网址格式错误", dict(valid, source_url="随便一个网站"), 1),
            ("时间格式错误", dict(valid, captured_at="今天上午"), 1),
            ("多出未知字段", dict(valid, unknown_field="多出的内容"), 1)
        ]

        # 在临时文件里测试，不修改项目中的示例文件
        with tempfile.TemporaryDirectory() as folder:
            data_path = Path(folder) / "input.json"

            for name, data, expected in cases:
                with self.subTest(case=name):
                    data_path.write_text(
                        json.dumps(data, ensure_ascii=False),
                        encoding="utf-8"
                    )

                    result = subprocess.run(
                        [
                            sys.executable,
                            str(ROOT / "scripts/validate_project.py"),
                            str(data_path)
                        ],
                        capture_output=True,
                        text=True
                    )

                    self.assertEqual(
                        result.returncode,
                        expected,
                        msg=result.stdout + result.stderr
                    )


if __name__ == "__main__":
    unittest.main()