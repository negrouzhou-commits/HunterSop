#!/usr/bin/env python3
"""match_gate_check.py 自测（2026-12-25）。

覆盖 rubric v3.0 的硬规则:
  - 引用在档案里找不到 → FAIL（withhold）
  - 引用能命中 → PASS
  - 缺证据等级 / 超封顶 → FAIL
  - 待核实维却给了分 → FAIL
  - blocking 不过但建议非淘汰 → FAIL
  - 加权验算差 >1 → WARN

用法: python3 scripts/tests/test_match_gate_check.py
退出码: 0=全通过, 1=有用例失败。
"""
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "match_gate_check.py"

RESUME = """---
类型: 候选人
姓名: 测试
---

# 测试候选人

## 工作经历

### 渠道总监 / 某公司 (2021.03 — 至今)
- 负责华东区 30 家门店的渠道开发与动销，年度销售额 3000 万。
- 搭建经销商体系，签约 120 家。

## 期望薪资

- 期望薪资：30-40k
"""

ENTRY_OK = """### T01｜测试｜综合 78/100｜建议：初试｜触达：A

- 档案：`{resume}`

**5 维结论**

| 维度 | 结论/分 | 置信度 | 依据（简历原文引用） |
|:--|:--|:--|
| 技能匹配 | 强 / 90 | 高 | E1「负责华东区 30 家门店的渠道开发与动销，年度销售额 3000 万。」— 直接负责 + 量化。 |
| 行业公司背景 | 中 / 65 | 中 | E2「搭建经销商体系，签约 120 家。」— 渠道体系经验。 |
| 经验年限 | 中 / 65 | 中 | E2「渠道总监 / 某公司 (2021.03 — 至今)」— 3 年多。 |
| 动机稳定性 | 中 / 65 | 中 | E2「负责华东区 30 家门店的渠道开发与动销」— 在职稳定。 |
| 薪资匹配 | 中偏强 / 72 | 高 | E1「期望薪资：30-40k」— 在预算内。 |

**红线判定**：blocking：学历=过；important：英语=过；soft：行业=待核实。

**核心亮点**：
- 门店 30 家、年销 3000 万。

**风险疑点**：
- ⚠️ 行业口径待核实。

**录用建议：初试** — 三项 gate 均过。

**触达分级：A** — 在职 + 期望薪资在带内。

**覆盖度**：100%
"""

ENTRY_BAD_QUOTE = ENTRY_OK.replace(
    "「负责华东区 30 家门店的渠道开发与动销，年度销售额 3000 万。」",
    "「负责华南区 30 家门店的渠道开发与动销，年度销售额 3000 万。」",
)

ENTRY_NO_EVIDENCE = ENTRY_OK.replace("E1", "X1").replace("E2", "X2")

ENTRY_OVER_CAP = ENTRY_OK.replace(
    "| 技能匹配 | 强 / 90 | 高 | E1", "| 技能匹配 | 强 / 90 | 高 | E2"
)

ENTRY_PENDING_SCORED = ENTRY_OK.replace(
    "| 动机稳定性 | 中 / 65 | 中 | E2", "| 动机稳定性 | 待核实（不计分） | 中 | E2"
)

ENTRY_BLOCKING_FAIL = ENTRY_OK.replace("blocking：学历=过", "blocking：学历=不过")
ENTRY_BLOCKING_FAIL = ENTRY_BLOCKING_FAIL.replace("建议：初试", "建议：录用").replace(
    "**录用建议：初试**", "**录用建议：录用**"
)

ENTRY_BAD_ARITH = ENTRY_OK.replace("综合 78/100", "综合 60/100")

# 表格化 gate：blocking 不过 → 建议必须淘汰
ENTRY_GATE_TABLE_FAIL = ENTRY_OK.replace(
    "**红线判定**：blocking：学历=过；important：英语=过；soft：行业=待核实。",
    "| 红线 | severity | 判定 | 依据 |\n"
    "|:--|:--|:--|:--|\n"
    "| 统招本科 | blocking | 不过 | 「非统招」 |\n"
    "| 英语 | important | 过 | 「CET6」 |",
).replace("建议：初试", "建议：初试")

# 表格化 gate 全过 → 不该误报
ENTRY_GATE_TABLE_OK = ENTRY_OK.replace(
    "**红线判定**：blocking：学历=过；important：英语=过；soft：行业=待核实。",
    "| 红线 | severity | 判定 | 依据 |\n"
    "|:--|:--|:--|:--|\n"
    "| 统招本科 | blocking | 过 | 「本科」 |\n"
    "| 英语 | important | 过 | 「CET6」 |",
)

# 缺置信度列（旧 3 列格式）→ 只报 WARN，不 FAIL
ENTRY_NO_CONFIDENCE = ENTRY_OK.replace(
    "| 维度 | 结论/分 | 置信度 | 依据（简历原文引用） |", "| 维度 | 结论/分 | 依据（简历原文引用） |"
).replace("| 技能匹配 | 强 / 90 | 高 |", "| 技能匹配 | 强 / 90 |").replace(
    "| 行业公司背景 | 中 / 65 | 中 |", "| 行业公司背景 | 中 / 65 |"
).replace("| 经验年限 | 中 / 65 | 中 |", "| 经验年限 | 中 / 65 |").replace(
    "| 动机稳定性 | 中 / 65 | 中 |", "| 动机稳定性 | 中 / 65 |"
).replace("| 薪资匹配 | 中偏强 / 72 | 高 |", "| 薪资匹配 | 中偏强 / 72 |")


CASES = [
    ("合规条目 → PASS", ENTRY_OK, 0),
    ("引文对不上 → FAIL", ENTRY_BAD_QUOTE, 1),
    ("缺证据等级 → FAIL", ENTRY_NO_EVIDENCE, 1),
    ("E2 超封顶(90>72) → FAIL", ENTRY_OVER_CAP, 1),
    ("待核实维却计分 → FAIL", ENTRY_PENDING_SCORED, 1),
    ("blocking 不过却建议录用 → FAIL", ENTRY_BLOCKING_FAIL, 1),
    ("加权验算差 25 分 → WARN(非 strict 不算 FAIL)", ENTRY_BAD_ARITH, 0),
    ("表格化 gate: blocking 不过 → FAIL", ENTRY_GATE_TABLE_FAIL, 1),
    ("表格化 gate 全过 → 不误报", ENTRY_GATE_TABLE_OK, 0),
    ("缺置信度列(旧格式) → 只 WARN", ENTRY_NO_CONFIDENCE, 0),
]


def run(entry_text, resume_text, strict=False):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        rp = td / "resume.md"
        rp.write_text(resume_text, encoding="utf-8")
        entry = td / "entry.md"
        entry.write_text(entry_text.replace("{resume}", f"`{rp}`"), encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT), str(entry), "--resume", str(rp)]
        if strict:
            cmd.append("--strict")
        p = subprocess.run(cmd, capture_output=True, text=True)
        return p.returncode, p.stdout


def main():
    failed = 0
    for name, text, expect_fail in CASES:
        rc, out = run(text, RESUME)
        ok = (rc == 1) if expect_fail else (rc == 0)
        print(f"[{'PASS' if ok else 'FAIL'}] {name} (rc={rc}, expect_fail={expect_fail})")
        if not ok:
            failed += 1
            print(out)
    # strict 模式：算分差应升级为 FAIL
    rc, out = run(ENTRY_BAD_ARITH, RESUME, strict=True)
    ok = rc == 1
    print(f"[{'PASS' if ok else 'FAIL'}] strict 模式下算分差 → FAIL (rc={rc})")
    if not ok:
        failed += 1
        print(out)
    print(f"\nFAILED={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
