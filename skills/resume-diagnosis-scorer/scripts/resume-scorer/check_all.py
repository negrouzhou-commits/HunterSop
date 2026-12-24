"""全量验证入口：一次跑完所有校验工具，任何一项失败即停。

  python3 check_all.py            # 契约 → 规格 → 回归(LLM/离线) → 全产物 → 视觉 → 事实 → 变异

为什么需要：2026-11-18–20 的复盘发现，辅助工具（gold_prepare、check_regression、check_golden）
在重构后无人跑，坏了几天才暴露。校验工具本身也要被校验，所以固定跑一遍全部。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = [
    ("分值契约", ["check_contract.py"]),
    ("规格↔代码", ["check_spec_doc.py"]),
    ("12 份回归（LLM）", ["check_regression.py"]),
    ("12 份回归（离线）", ["check_regression.py", "--offline"]),
    ("全产物对比", ["check_golden.py"]),
    ("视觉验收", ["check_visual.py"]),
    ("B 层事实快照", ["check_facts.py"]),
    ("改写工作台", ["check_workbench.py"]),
    ("变异测试", ["check_mutants.py"]),
]


def main() -> int:
    failed = []
    for name, cmd in STEPS:
        t0 = time.time()
        print(f"\n== {name}（{' '.join(cmd)}）")
        r = subprocess.run([sys.executable, *cmd], cwd=HERE, check=False)
        dt = time.time() - t0
        if r.returncode != 0:
            failed.append(name)
            print(f"✗ {name} 失败（{dt:.1f}s）")
            break          # 前一项坏时不继续，避免下游结果误导
        print(f"✓ {name}（{dt:.1f}s）")
    if failed:
        print(f"\n❌ 失败：{failed[0]}")
        return 1
    print("\n✅ 全量验证通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
