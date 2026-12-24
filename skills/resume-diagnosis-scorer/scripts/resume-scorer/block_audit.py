"""区块拆分审计（P0）：给每行补语义区块，导出可核对的 Markdown 表。

  python3 block_audit.py <简历.pdf|docx> [--jd jd.txt] [--out 区块复核.md] [--rule-only]

区块标签由 `scorer/blocks.py` 推导（标题词表 + 作用域传播），**不改 line_kinds、不参与评分**。
默认同时列出规则层 kind 与 LLM 最终角色，方便判断问题在哪一层；`--rule-only` 不调 LLM。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))

from rewrite_compare import load_verdict
from scorer import blocks as BK

WORK_ROLES = {"achievement", "duty"}
ROLE_CN = {
    "personal": "基本信息", "summary": "自我评价", "company": "公司/职位",
    "heading": "区块标题", "education": "教育", "skill": "技能",
    "certificate": "证书", "other": "其他", "achievement": "成果", "duty": "职责",
    "contact": "联系方式",
}


def issues(row: BK.BlockRow, role: str) -> list[str]:
    out: list[str] = []
    if row.sublabel and role == "heading":
        out.append("子标签被当区块标题")
    if row.block not in (BK.WORK, BK.PROJECT) and role in WORK_ROLES:
        out.append("非工作块进入成果")
    if row.date and role == "company":
        out.append("纯日期行被判公司")
    if row.block == BK.SUMMARY and role in WORK_ROLES:
        out.append("自我评价进入成果")
    return out


def render(nick: str, path: str, rows: list[BK.BlockRow], roles: dict[str, str]) -> tuple[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.block] = counts.get(r.block, 0) + 1
    L = [f"# {nick} · 区块拆分复核（P0）", "",
         f"> 来源 `{path}`", "> 区块标签由标题词表 + 作用域传播推导；不参与评分。",
         "> 规则层 = `sections.line_kinds`；LLM = 最终逐行角色。", "",
         "**区块行数**：" + "；".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
         "| 行号 | 区块 | 规则层 | LLM | 标记 | 原文 |", "|---|---|---|---|---|---|"]
    flagged = 0
    for r in rows:
        role = roles.get(r.id, "")
        marks = []
        if r.heading:
            marks.append("区块标题")
        if r.sublabel:
            marks.append("字段/子标签")
        if r.date:
            marks.append("日期")
        iss = issues(r, role)
        if iss:
            flagged += 1
            marks += iss
        txt = re.sub(r"\s+", " ", r.text).replace("|", "｜")[:60]
        L.append(f"| {r.id} | {r.block} | `{r.rule}` | `{role or '—'}` | {'；'.join(marks) or '—'} | {txt} |")
    L += ["", f"**有问题的行 {flagged} / {len(rows)}**", ""]
    return "\n".join(L) + "\n", flagged


def main() -> int:
    ap = argparse.ArgumentParser(description="区块拆分审计（只呈现，不改评分）")
    ap.add_argument("resume")
    ap.add_argument("--jd")
    ap.add_argument("--out")
    ap.add_argument("--rule-only", action="store_true", help="不调 LLM，只看规则层")
    args = ap.parse_args()

    jd = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    roles: dict[str, str] = {}
    if args.rule_only:
        from scorer.parser import parse_file
        r = parse_file(args.resume)
    else:
        r, b, v = load_verdict(args.resume, jd)
        roles = {x.id: x.role for x in b.facts.lines} if b.facts else {}
        if str(v.judge_mode) == "llm_partial":
            print("⚠️ llm_partial：LLM 角色有异常轮次，复核表仅供参考。", file=sys.stderr)

    rows = BK.annotate_resume(r, roles)
    text, flagged = render(Path(args.resume).stem, args.resume, rows, roles)
    out = Path(args.out or f"区块复核_{Path(args.resume).stem}.md")
    out.write_text(text, encoding="utf-8")
    print(f"✅ 区块复核写入 {out}（{len(rows)} 行，标出 {flagged} 行待核对）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
