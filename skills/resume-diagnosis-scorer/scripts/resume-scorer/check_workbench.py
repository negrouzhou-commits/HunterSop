"""改写工作台的验收脚本（2026-11-23）：不调 LLM、不读真实语料，只用构造夹具验行为。

  python3 check_workbench.py

验的是「回归会静默吗」这类问题，不是语义质量：
  - 回执解析：合法格式 / 三类坏格式（空、决定非法、乱行）
  - 回执 → 待改写：动词候选白名单、不改/未回执入跳过区、补事实留空
  - 对照表：预填只换动词的整句、因果提示落列、管道符转义、跳过区原因
  - --check：合格表放行；编数字 / 未填 / 弱动词→强动词无事实 各报各的错
  - CLI 退出码：合格 0，不合格 1，且报错写到 stdout（不是静默 0/0）

任何一条夹具为空、解析出 0 行，都直接失败：不许静默通过。
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import rewrite_workbench as RW

FAILS: list[str] = []
CHECKS = 0
HEAD = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
        "|---|---|---|---|---|---|---|---|\n")


def check(cond: bool, msg: str, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)
        print(f"✗ {msg}" + (f"：{detail}" if detail else ""))


def _item(sid, kind, text, problems, direction="", candidates=None, verb="", why=""):
    return {"sid": sid, "line_id": "L7", "kind": kind, "text": text, "problems": problems,
            "direction": direction, "candidates": candidates or [], "verb": verb,
            "why": why, "block": "某公司 | 某职位 | 2019–2024"}


def _md(rows: str) -> str:
    return HEAD + rows


def main() -> int:
    global CHECKS
    # ---- 1. 回执解析 ----
    good = "Q20261123-5dcf\nS01|改|带 8 人团队\nS03|改|verb=压缩\nS02|不改|\n"
    batch, rows = RW.parse_receipt(good)
    check(batch == "Q20261123-5dcf", "回执批次解析错误", batch)
    check(len(rows) == 3, f"回执行数不对（应 3，实际 {len(rows)}）")
    for bad in ("", "Q1\nS01|也许|内容", "Q1\n这不是回执行"):
        CHECKS += 1
        try:
            RW.parse_receipt(bad)
        except ValueError:
            continue
        FAILS.append(f"坏回执未被拒绝：{bad!r}")
        print(f"✗ 坏回执未被拒绝：{bad!r}")

    # ---- 1bis. 批次跨日期只认内容哈希 ----
    check(RW.receipt_matches("Q20261123-5dcf", "Q20261124-5dcf") == (True, True),
          "隔天回执应仍认同一简历并提示日期差")
    check(RW.receipt_matches("Q20261123-XXXX", "Q20261124-5dcf") == (False, False),
          "内容哈希不同不应放行")

    # ---- 2. 回执 → 待改写 ----
    text = "通过控制加班、提高运营效率和减少浪费，将成本减少 7%。"
    verb_item = _item("S03", "verb", text, ["弱动词「控制」"], candidates=["压缩", "削减"],
                      verb="控制", why="结果「减少 7%」与「控制加班」因果最弱")
    fact_item = _item("S01", "fact", "创建了交叉培训计划，确保前台员工胜任所有岗位。",
                      ["无量化"], direction="补一句规模或效率")
    todo, skipped = RW.build_items([verb_item, fact_item],
                                   {"S03": {"decision": "改", "payload": "verb=压缩"},
                                    "S01": {"decision": "改", "payload": "带 8 人团队"}})
    check(len(todo) == 2 and not skipped, "合法回执应产生 2 条待改写", f"todo={len(todo)}")
    check(todo[0]["rewritten"] == "通过压缩加班、提高运营效率和减少浪费，将成本减少 7%。",
          "只换动词卡未预填替换后的整句", todo[0]["rewritten"])
    check(todo[1]["rewritten"] == "" and todo[1]["fact"] == "带 8 人团队",
          "补事实卡应留空且保留买家事实")
    _, sk = RW.build_items([verb_item], {"S03": {"decision": "改", "payload": "verb=压降"}})
    check(len(sk) == 1 and "不在候选里" in sk[0]["reason"],
          "候选外的动词应进跳过区", str(sk))
    _, sk2 = RW.build_items([verb_item], {"S03": {"decision": "不改", "payload": ""}})
    check(len(sk2) == 1 and sk2[0]["reason"] == "买家选择不改", "不改项应进跳过区")

    # ---- 3. 对照表渲染 ----
    md = RW.render_md("验收简历", "Q20261123-5dcf", todo, skipped)
    check("通过压缩加班" in md, "表里没有预填的改写句")
    check("为什么是这个词" in md and "因果最弱" in md, "因果提示没有落列")
    check("| 补事实 |" in md and "| 只换动词 |" in md, "类型列缺失")
    check("| 编号 | 行号 | 类型 |" in md and "| S03 | L7 |" in md, "行号列缺失")
    rows_parsed = RW.parse_table(md)
    check(len(rows_parsed) == 2, "表行数与待改写数不一致", str(len(rows_parsed)))
    check(all(r.get("原句") for r in rows_parsed), "原句列出现空单元格")

    # ---- 4. --check 判定 ----
    orig = "创建了交叉培训计划，确保前台员工胜任所有岗位。"
    ok_md = _md(f"| S01 | 补事实 | 某公司 | {orig} | 无量化 | 补结果 | 带 8 人团队 | "
                "创建交叉培训计划，让 8 名员工胜任所有岗位 |\n")
    check(RW.check_table(ok_md) == [], "合格表误报", str(RW.check_table(ok_md)))
    bad_num = _md(f"| S01 | 补事实 | 某公司 | {orig} | 无量化 | 补结果 | "
                  "带 8 人团队 | 让 25 名员工胜任所有岗位 |\n")
    issues = RW.check_table(bad_num)
    check(any("之外的数字：25" in m for _, m in issues), "编造数字未拦截", str(issues))
    bad_up = _md("| S01 | 补事实 | 某公司 | 协助策划门店促销活动。 | 弱动词「协助」 | "
                 "换主动词 | | 主导策划门店促销活动 |\n")
    issues = RW.check_table(bad_up)
    check(any("越权" in m for _, m in issues), "无事实的动词升级未提示", str(issues))
    empty = _md(f"| S01 | 补事实 | 某公司 | {orig} | 无量化 | 补结果 | 5 个岗位 | |\n")
    issues = RW.check_table(empty)
    check(issues and "未填写" in issues[0][1], "未填改写句未报错", str(issues))
    long_md = _md(f"| S01 | 补事实 | 某公司 | {orig} | 无量化 | 补结果 | 8 人 | "
                  + "覆盖前台员工客户服务、餐饮知识、销售技能与健康安全标准，" * 2
                  + "并完成年度培训覆盖率达标 |\n")
    issues = RW.check_table(long_md)
    check(any("超过 60" in m for _, m in issues), "超 60 字未拦截", str(issues))
    short_md = _md(f"| S01 | 补事实 | 某公司 | {orig} | 无量化 | 补结果 | 8 人 | 招聘 8 人 |\n")
    issues = RW.check_table(short_md)
    check(any("不足 20" in m for _, m in issues), "不足 20 字未拦截", str(issues))

    # ---- 5. CLI 退出码（真跑子进程，防止「函数对、命令行静默」）----
    with tempfile.TemporaryDirectory() as td:
        good_p = Path(td) / "ok.md"
        bad_p = Path(td) / "bad.md"
        none_p = Path(td) / "none.md"
        good_p.write_text(ok_md, encoding="utf-8")
        bad_p.write_text(bad_num, encoding="utf-8")
        none_p.write_text(empty, encoding="utf-8")
        r0 = subprocess.run([sys.executable, str(HERE / "rewrite_workbench.py"), "--check", str(good_p)],
                            capture_output=True, text=True, check=False)
        r1 = subprocess.run([sys.executable, str(HERE / "rewrite_workbench.py"), "--check", str(bad_p)],
                            capture_output=True, text=True, check=False)
        r2 = subprocess.run([sys.executable, str(HERE / "rewrite_workbench.py"), "--check", str(none_p)],
                            capture_output=True, text=True, check=False)
        check(r0.returncode == 0 and "通过" in r0.stdout, "CLI 合格表退出码/输出不对",
              f"{r0.returncode} {r0.stdout[:40]}")
        check(r1.returncode == 1 and "25" in r1.stdout, "CLI 编数字表应 exit=1",
              f"{r1.returncode} {r1.stdout[:60]}")
        check(r2.returncode == 1 and "未填写" in r2.stdout, "CLI 未填表应 exit=1",
              f"{r2.returncode} {r2.stdout[:60]}")

    # ---- 汇总 ----
    if FAILS:
        print(f"\n❌ 工作台验收失败：{len(FAILS)} 项 / 共 {CHECKS} 项")
        return 1
    print(f"✅ 工作台验收通过（{CHECKS} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
