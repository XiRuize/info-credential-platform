import argparse
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, SchemaError


# 找到项目最外层文件夹
ROOT = Path(__file__).resolve().parents[1]

# 可以指定要检查的数据文件；不指定就检查我们的示例
parser = argparse.ArgumentParser(description="检查项目记录是否符合规则")
parser.add_argument("file", nargs="?", default="examples/project.example.json")
args = parser.parse_args()

schema_path = ROOT / "platform/core/schemas/project.schema.json"
data_path = ROOT / args.file

try:
    # 读取规则和数据
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    data = json.loads(data_path.read_text(encoding="utf-8"))

    # 先检查规则本身，再按规则检查数据
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = list(validator.iter_errors(data))

except (OSError, json.JSONDecodeError, SchemaError) as error:
    print(f"无法完成检查：{error}")
    sys.exit(2)

if errors:
    print("检查未通过：")
    for error in errors:
        field = ".".join(str(part) for part in error.absolute_path) or "整条记录"
        print(f"- {field}：{error.message}")
    sys.exit(1)

print("检查通过：这条数据符合项目记录规则。")