"""口径版本戳（Single Source of Truth 的锚点）。

为什么需要这个文件：
    105 分 BUG 的根因是「文档说 40 / 代码算 45 / run.py 分母写 100」三处各自为政。
    修数字时又发现同一种病有第三个入口——磁盘上存在两份 scorer 代码
    （/workspace/resume-scorer 与 skill 安装目录下的一份旧快照），
    改了 A 却跑了 B，改动静默失效、无人报警。

    version.py 是唯一的口径快照：
      - 各层模块 import 时与这里比对，不一致 → 立即 ImportError，进程起不来
      - registry.py 的轴上限 / 层分 / 不计分项与本文件交叉断言
      - 改分值：先改 registry.py，再改本文件的锁定值，两处不同步会在 import 期崩

改分值时只改这里 + 各层的 *_ITEM_MAX / B_SPEC，两处不同步会直接崩。
"""
from __future__ import annotations

SPEC_VERSION = "3.0"

# ---------- L1 判定引擎（度量单位，逐项判定用） ----------
A_MAX_TOTAL = 32
B_MAX_TOTAL = 43
C_MAX_TOTAL = 25
GRAND_TOTAL = A_MAX_TOTAL + B_MAX_TOTAL + C_MAX_TOTAL      # 100

A_ITEM_COUNT = 10
B_ITEM_COUNT = 10
C_ITEM_COUNT = 5
ITEM_COUNT = A_ITEM_COUNT + B_ITEM_COUNT + C_ITEM_COUNT     # 25

# ---------- 4 轴聚合与总分评定（对外口径） ----------
# 轴上限由 scorer/registry.py 推导；这里只留锁定值，改了注册表忘改这里会在 import 期崩
AX_MAX_TOTALS = {"机器可读": 28, "结构完整": 15, "成果表达": 30, "岗位匹配": 21}
AXES_GRAND_MAX = sum(AX_MAX_TOTALS.values())                # 94
NO_JD_AXES_MAX = AXES_GRAND_MAX - AX_MAX_TOTALS["岗位匹配"]  # 73
TAG_ITEM_CODES = ("C3", "B8")                              # 不计分：标签 / 诊断提示
GATE_AXIS = "机器可读"
GATE_RATIO = 0.60
GATE_CAP = 60

assert GRAND_TOTAL == 100, f"三层标称之和 {GRAND_TOTAL} ≠ 100"
assert AXES_GRAND_MAX == 94, f"4 轴之和 {AXES_GRAND_MAX} ≠ 94（C3 4 分、B8 2 分不计分）"

from . import registry as _reg

assert _reg.AX_MAX == AX_MAX_TOTALS, f"注册表轴上限 {_reg.AX_MAX} ≠ 锁定值 {AX_MAX_TOTALS}"
assert tuple(_reg.TAG_ITEMS) == TAG_ITEM_CODES, f"注册表不计分项 {tuple(_reg.TAG_ITEMS)} ≠ {TAG_ITEM_CODES}"
assert _reg.LAYER_MAX == {"A": A_MAX_TOTAL, "B": B_MAX_TOTAL, "C": C_MAX_TOTAL}, f"注册表层分 {_reg.LAYER_MAX}"
