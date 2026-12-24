"""分值契约自检入口（防复发）。断言本体在 tests/test_contract.py（pytest），本脚本只负责调用。

历史 bug：B 层 10 项相加 45，但 max_total 写 40，run.py 分母又硬编码 100，带 JD 时满分变 105。
契约把这类口径固化成可执行断言；2026-11-17 起按版本小节拆成 33 个 pytest 测试，断言原文未改。

用法：python3 check_contract.py [pytest 参数，如 -k s29]
退出码：0 = 全部通过，非 0 = 契约破裂
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    cmd = [sys.executable, "-m", "pytest", str(HERE / "tests"), "-q", "-p", "no:cacheprovider", *sys.argv[1:]]
    rc = subprocess.run(cmd, cwd=HERE, check=False).returncode
    print("✅ 全部通过，分值契约完好" if rc == 0 else "❌ 契约未通过（见上方失败清单）")
    sys.exit(rc)
