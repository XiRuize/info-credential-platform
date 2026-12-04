"""pytest 路径引导：把 platform/ 加入 sys.path，使 `core` 包可导入。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "platform"))
