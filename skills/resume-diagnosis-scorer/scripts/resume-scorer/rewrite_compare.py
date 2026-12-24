"""改写前后复测对比（改写阶段第 3 段，2026-11-20 用户拍板形态 A）。

  python3 rewrite_compare.py <改写前.pdf|docx> <改写后.pdf|docx>
                            [--jd jd.txt] [--facts 买家事实.txt] [--out 对比.md] [--offline]

输出四块：
  1. 分数：总分 / 四轴 / 分档 / 逐项变化（只列变化项）
  2. 批注：改写后新增/消失的提示（无量化、职责未成果、弱动词…）
  3. 数字来源：改写后出现、原简历里没有的数字，分「买家事实已确认」与「待确认」两类
     （原则 2「不编数字」：改写里的数字只能来自买家本人；--facts 放买家补充的真实数字）
  4. 判定模式：写明两轮各走了哪条路径（llm / llm_partial / offline），降级必须留痕

不做的事：不新增评分项、不改分数口径、不判「改得好不好」——引擎只提供可核对的变化。
B 层语义判定需要 LLM（缓存命中即可）；不可用时按项目规则直接报错，不回落离线。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))

from run import to_markdown
from scorer.axes import AxesVerdict, compute_axes
from scorer.layer_a import evaluate_layer_a
from scorer.layer_b import (
    LLMRequiredError,
    evaluate_layer_b,
    invented_numbers,
    numbers_in,
)
from scorer.layer_c import evaluate_layer_c
from scorer.parser import parse_file


def load_verdict(path: str, jd: str, offline: bool = False):
    """跑一次完整诊断，返回 (ParsedResume, LayerBResult, AxesVerdict)。

    守卫与 run.py 保持一致：文档打不开 / 正文为空 → 中止（退出码 2）；
    LLM 未配置或判定失败 → 中止（退出码 3），不回落离线、不出分数。
    """
    r = parse_file(path)
    if r.parse_warnings:
        print("⚠️ 解析警告：", "; ".join(r.parse_warnings), file=sys.stderr)
    if any("文档打开失败" in w for w in r.parse_warnings):
        print(f"❌ 中止：文档无法打开（{path}）", file=sys.stderr)
        raise SystemExit(2)
    if not r.paragraphs and not r.tables:
        print(f"❌ 中止：未提取到任何正文内容（{path}）", file=sys.stderr)
        raise SystemExit(2)

    try:
        b = evaluate_layer_b(r, to_markdown(r), jd, offline=offline)
    except LLMRequiredError as e:
        print(f"❌ 中止：{e}。B 层语义判定只走 LLM；只做链路调试可加 --offline。",
              file=sys.stderr)
        raise SystemExit(3)
    headings = [x.section for x in b.facts.lines if x.role == "heading"] if b.facts else None
    a = evaluate_layer_a(r, headings)
    c = evaluate_layer_c(r, jd) if jd else None
    return r, b, compute_axes(a, b, c)


def pills_map(b) -> dict[str, set[str]]:
    """把 B 层提示按「命中文字」归组，便于前后比对新增/消失的批注。"""
    out: dict[str, set[str]] = {}
    for f in b.findings:
        if f.pills:
            out.setdefault(f.text[:60], set()).update(f.pills)
    return out


def changed_items(v0: AxesVerdict, v1: AxesVerdict) -> list[tuple[str, str, int, int, int]]:
    """逐项比较分值与满分；只返回有变化的项（code, name, 改写前, 改写后, 满分）。"""
    out: list[tuple[str, str, int, int, int]] = []
    for x, y in zip(v0.axes, v1.axes):
        for i0, i1 in zip(x.items, y.items):
            if i1.score != i0.score:
                out.append((i1.code, i1.name, i0.score, i1.score, i1.max_score))
    return out


def diff_numbers(after_text: str, before_text: str, facts_text: str = "") -> tuple[list[float], list[float]]:
    """改写后新增的数字，分成（买家事实已覆盖, 仍需买家确认）两拨。

    复用 layer_b.invented_numbers：中文数字换算、单位归一、「零」的否定语境放行都只在一处实现。
    """
    need = invented_numbers(after_text, before_text)
    facts = numbers_in(facts_text) if facts_text else set()
    allowed = sorted(need & facts)
    need = need - facts
    return allowed, sorted(need)


def fmt_num(n: float) -> str:
    """数值的买家可读写法：整数加千分位，避免 2e+06 这类科学计数法。"""
    return f"{int(n):,}" if float(n).is_integer() else f"{n:g}"


def line_of(text: str, n: float) -> str:
    """找该数字在改写后简历里的第一处所在行（中文数字也认）。"""
    for ln in (text or "").splitlines():
        if n in numbers_in(ln):
            return ln.strip()[:60]
    return ""


def render(before_name: str, after_name: str, v0: AxesVerdict, v1: AxesVerdict,
           p0: dict[str, set[str]], p1: dict[str, set[str]],
           allowed: list[float], need: list[float], after_text: str,
           offline: bool = False) -> str:
    L = [f"# 改写复测对比：{before_name} → {after_name}", "",
         "> 分数仅作前后对照参考，不是交付承诺；改写是否有价值，仍以买家认可与复核为准。", ""]
    if offline:
        L += ["> ⚠️ **链路调试模式（offline），不得交付**：B 层走离线启发式，分数会系统性偏高。", ""]

    L += [f"## 总分：{v0.normalized} → {v1.normalized}（{v1.normalized - v0.normalized:+d}）", "",
          f"能力分 {v0.raw}/{v0.raw_max} → {v1.raw}/{v1.raw_max}；分档 {v0.grade} → {v1.grade}", "",
          "| 轴 | 改写前 | 改写后 | 变化 |", "|---|---|---|---|"]
    for x, y in zip(v0.axes, v1.axes):
        if x.untested or y.untested:
            L.append(f"| {x.name} | 未测 | 未测 | — |")
        else:
            L.append(f"| {x.name} | {x.score}/{x.max_score} | {y.score}/{y.max_score} | {y.score - x.score:+d} |")

    changed = changed_items(v0, v1)
    L += ["", "## 逐项变化（只列有变化的项）", ""]
    if changed:
        L += ["| 项 | 改写前 | 改写后 |", "|---|---|---|"]
        L += [f"| {c} {n} | {s0}/{m} | {s1}/{m} |" for c, n, s0, s1, m in changed]
    else:
        L.append("（无变化）")

    new_p = [(t, p1[t] - p0.get(t, set())) for t in p1 if p1[t] - p0.get(t, set())]
    gone_p = [(t, p0[t] - p1.get(t, set())) for t in p0 if p0[t] - p1.get(t, set())]
    L += ["", "## 批注变化", ""]
    L += [f"- 新增提示「{t[:50]}」：{'、'.join(sorted(p))}" for t, p in new_p] or ["- 无新增提示"]
    L += [f"- 消失提示「{t[:50]}」：{'、'.join(sorted(p))}" for t, p in gone_p] or ["- 无消失提示"]

    L += ["", "## 数字来源（原则 2：不编数字）"]
    if allowed:
        L += ["", "### 已由买家事实确认（--facts）"]
        L += [f"- `{fmt_num(n)}`　所在行：{line_of(after_text, n)}" for n in allowed]
    if need:
        L += ["", "### 待买家确认来源（未确认前不得交付）",
              "以下数字改写后出现、原简历与买家事实里都没有——**逐条确认来源后才能交付**："]
        L += [f"- `{fmt_num(n)}`　所在行：{line_of(after_text, n)}" for n in need]
        L += ["", "> 年份、日期、序号也可能被列出；同一句里「200 万元」会同时抽出 200 与 2,000,000，按所在行核对即可。"]
    if not allowed and not need:
        L += ["", "未发现新增数字。"]

    L += ["", "## 判定模式（降级留痕）", "",
          f"- 改写前：`{v0.judge_mode}`　改写后：`{v1.judge_mode}`"]
    if "llm_partial" in (v0.judge_mode, v1.judge_mode):
        L.append("- ⚠️ 存在 `llm_partial`：判定轮次异常，B1/B2/B4 须人工先复核后再签字。")
    if "llm" not in f"{v0.judge_mode}{v1.judge_mode}":
        L.append("- ⚠️ 非 LLM 判定，本对比只作链路调试。")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="改写前后复测对比（诊断→改写→复测）")
    ap.add_argument("before", help="改写前简历")
    ap.add_argument("after", help="改写后简历")
    ap.add_argument("--jd", help="目标岗位 JD 文本文件（提供则启用 C 层，两轮都用同一份）")
    ap.add_argument("--facts", help="买家补充/确认的真实数字文本（改写中出现的这些数字视为有来源）")
    ap.add_argument("--out", help="对比 Markdown 输出路径（缺省打印到终端）")
    ap.add_argument("--offline", action="store_true",
                    help="链路调试：B 层走离线启发式，对比标调试版、不得交付")
    args = ap.parse_args()

    jd = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    facts = Path(args.facts).read_text(encoding="utf-8") if args.facts and Path(args.facts).exists() else ""

    r0, b0, v0 = load_verdict(args.before, jd, offline=args.offline)
    r1, b1, v1 = load_verdict(args.after, jd, offline=args.offline)
    allowed, need = diff_numbers(r1.full_text, r0.full_text, facts)
    text = render(Path(args.before).name, Path(args.after).name,
                  v0, v1, pills_map(b0), pills_map(b1),
                  allowed, need, r1.full_text, offline=args.offline)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"✅ 对比写入 {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
