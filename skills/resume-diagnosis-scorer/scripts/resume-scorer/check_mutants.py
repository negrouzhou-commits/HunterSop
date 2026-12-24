"""变异测试：故意改坏一处代码，看测试能不能拦住。用来证明「换测试框架 / 重构后，测试没有变弱」。

  python3 check_mutants.py                       # 用 check_contract.py 当测试
  python3 check_mutants.py --cmd "python3 -m pytest -q tests"

每个变异体在临时目录的副本里改，不碰工作区。变异点按「文本片段」定位，在 scorer/、templates/ 下
找唯一出现处替换；重构后同一语义的片段搬到模板里也能找到。找不到或不唯一 → 标「未应用」，不算拦住。
"""
from __future__ import annotations

import argparse
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCR = Path(__file__).resolve().parent

# (名称, 原片段, 改坏后的片段[, 限定文件名])。只选重构前后语义都在的点：计分、聚合、降级留痕、呈现里的关键文案
MUTANTS = [
    ("注册表：B8 满分 2→3", 'ItemDef("B8", "技能分组", 2,', 'ItemDef("B8", "技能分组", 3,'),
    ("B1 档线 0.30→0.40", "B1_EDGES = [0.15, 0.30, 0.50]", "B1_EDGES = [0.15, 0.40, 0.50]"),
    ("B4 每条职责扣 2 → 扣 1", "max(0, 10 - 2 * min(duty, 5))", "max(0, 10 - min(duty, 5))", "layer_b.py"),
    ("双栏又开始扣分", 'col_note = "；双栏排版（不扣分）"', 'col_note = "；双栏排版"'),
    ("门槛封顶 60→70", "GATE_CAP = 60", "GATE_CAP = 70", "axes.py"),
    ("降级留痕：词典兜底不记来源", '    LAST_SKILLS_SOURCE = "dict"\n', "\n"),
    # 原变异体（删 _UNFIXABLE 判断）拦不住：B11 同时没有 cost_min，被第二个条件挡住。
    # 改为给 B11 补上修复耗时——此时只有「不可改项」这一道判断能拦住它。
    ("不可改项集合被清空（B11 会进先修队列）",
     "UNFIXABLE: set[str] = {d.code for d in ITEMS if not d.fixable}", "UNFIXABLE: set[str] = set()"),
    ("交付版不计分项改显示分数", '"rv": False, "v": "不计分"}', '"rv": False, "v": f"{it.score}/{it.max_score}"}', "report_delivery.py"),
    ("交付版岗位硬约束标签文案丢失", "<b>岗位硬约束（不计分标签）</b>：", "<b>岗位约束</b>：", "delivery.html.j2"),
    ("md 报告不再写可补分", "（可补 +{it.max_score - it.score} 分）", ""),
    ("HTML 模板关掉自动转义", 'return bool(name) and name.endswith(".html.j2")', "return False", "templating.py"),
]


def _apply(root: Path, old: str, new: str, only: str = "") -> bool:
    hits = [p for d in ("scorer", "templates") if (root / d).exists()
            for p in (root / d).rglob("*") if p.is_file() and p.suffix in (".py", ".html", ".j2", ".md", ".css")
            and old in p.read_text(encoding="utf-8")]
    hits = [p for p in hits if p.read_text(encoding="utf-8").count(old) == 1 and (not only or p.name == only)]
    if len(hits) != 1:
        return False
    hits[0].write_text(hits[0].read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    # 默认继承当前解释器：本机 PATH 里的裸 python3 可能是另一个 Python（缺依赖），
    # 直接用会让基线假失败（2026-11-23 实测）。
    ap.add_argument("--cmd", default=f"{sys.executable} check_contract.py")
    a = ap.parse_args()
    cmd = shlex.split(a.cmd)
    base = subprocess.run(cmd, cwd=SCR, capture_output=True, text=True, timeout=900, check=False)  # nosemgrep: dangerous-subprocess-use-tainted-env-args — 本地开发脚本的自有 --cmd，非不可信输入；已 shlex.split 无 shell
    if base.returncode != 0:
        print("✗ 未变异的基线就已失败——此时任何「拦住」都不可信，先修基线")
        print((base.stdout or base.stderr).strip().splitlines()[-5:])
        return 2
    rows = []
    for name, old, new, *only in MUTANTS:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "rs"
            shutil.copytree(SCR, root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            if not _apply(root, old, new, *only):
                rows.append((name, "未应用"))
                continue
            res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=900, check=False)  # nosemgrep: dangerous-subprocess-use-tainted-env-args — 本地开发脚本的自有 --cmd，非不可信输入；已 shlex.split 无 shell
            rows.append((name, "拦住" if res.returncode != 0 else "漏过"))
    for name, r in rows:
        print(f"  {'✓' if r == '拦住' else '✗'} {r}　{name}")
    caught = sum(r == "拦住" for _, r in rows)
    applied = sum(r != "未应用" for _, r in rows)
    print(f"拦住 {caught}/{len(rows)}（其中未应用 {len(rows) - applied} 个不算拦住）")
    if applied < len(rows):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
