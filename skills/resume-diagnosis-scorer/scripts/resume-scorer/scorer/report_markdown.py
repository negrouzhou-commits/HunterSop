"""Markdown 诊断报告（归档用）：只组装视图数据，模板在 templates/report.md.j2。

领域规则（先修队列、一句话诊断、轴描述、耗时文案）已抽到 analysis.py；本文件只做 Markdown 排版。
"""
from __future__ import annotations

from datetime import datetime

from .analysis import (
    _AXIS_DESC,
    _UNFIXABLE,
    _bar,
    _one_line_diagnosis,
    _passed,
    _priority_section,
)
from .axes import AxesVerdict
from .layer_a import AItem
from .layer_b import BItem
from .layer_c import CItem
from .parser import ParsedResume
from .templating import render


def _axis_table(items: list) -> str:
    """A/C 类逐项表格。"""
    rows = ["| 状态 | 检查项 | 判定 | 得分 | 补分 |", "|---|---|---|---|---|"]
    for it in items:
        why = it.evidence
        gain = "" if _passed(it) else f"+{it.max_score - it.score}"
        rows.append(f"| {'✅' if _passed(it) else '❌'} | {it.name} | {why} | {it.score}/{it.max_score} | {gain} |")
    return "\n".join(rows)


def _axis_bullets(items: list) -> str:
    """B 类逐项：满分项折叠为单行，失分项展开（渐进披露）。"""
    out: list[str] = []
    passed_one_liners: list[str] = []
    for it in items:
        if it.score >= it.max_score:
            passed_one_liners.append(f"- ✅ {it.code} {it.name}　{it.score}/{it.max_score}")
            continue
        mark = "✅" if it.score >= it.max_score * 0.7 else "❌"
        # 不可改项（履历事实）不给「可补分」——补不了
        if it.code in _UNFIXABLE:
            out.append(f"### {mark} {it.code} {it.name}　{it.score}/{it.max_score}")
        else:
            out.append(f"### {mark} {it.code} {it.name}　{it.score}/{it.max_score}（可补 +{it.max_score - it.score} 分）")
        out.append(f"- 判定依据：{it.evidence}")
        sug = it.suggestion
        if sug:
            out.append(f"- 整改建议：{sug}")
        if it.before_after:
            out.append(f"- **改写对照**：{it.before_after}")
        if it.needs_review:
            out.append("- 🔍 该项标记人工复核")
        out.append("")
    if passed_one_liners:
        out.append("**已达标项：**")
        out.extend(passed_one_liners)
        out.append("")
    return "\n".join(out)



def build_report(
    r: ParsedResume,
    v: AxesVerdict,
    manual_comment: str = "",
) -> str:
    """生成 Markdown 诊断报告。v 来自 scorer.axes.compute_axes（唯一聚合出口）。模板 templates/report.md.j2。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    mode = str(v.judge_mode)
    full = mode in ("llm", "llm_partial")
    # 三种判定态必须让人一眼分清：真 LLM 判定 / 未接 LLM / 接了但失败
    if mode == "llm_partial":
        mode_label = "LLM 部分判定 + 人工复核（判定轮次异常）"
    elif full:
        mode_label = "LLM 判定 + 人工复核"
    elif "llm" in mode:
        mode_label = "⛔ LLM 不可用，已回落规则判定"
    else:
        mode_label = "链路调试模式（未接入 LLM）"

    axes = [{"untested": ax.untested, "name": ax.name, "score": ax.score, "max": ax.max_score,
             "bar": _bar(0 if ax.untested else ax.score, ax.max_score)} for ax in v.axes]
    sections = []
    for idx, ax in enumerate(v.axes, 1):
        if ax.untested:
            continue
        a_items = [it for it in ax.items if isinstance(it, AItem)]
        b_items = [it for it in ax.items if isinstance(it, BItem)]
        c_items = [it for it in ax.items if isinstance(it, CItem)]
        sections.append({
            "no": "一二三四"[idx - 1], "name": ax.name, "desc": _AXIS_DESC[ax.name],
            "a_table": _axis_table(a_items) if a_items else "",
            "bullets": _axis_bullets(b_items) if b_items else None,
            "c_table": _axis_table(c_items) if c_items else "",
            "jd_note": v.jd_skills_note if ax.name == "岗位匹配" else "",
        })

    return render(
        "report.md.j2",
        now=now, file_name=r.file_name, mode_label=mode_label,
        fallback="llm" in mode and not full, debug="llm" not in mode,
        score=v.normalized, grade=v.grade, has_jd=not v.axis["岗位匹配"].untested,
        raw=v.raw, raw_max=v.raw_max, gate=v.gate_applied, diagnosis=_one_line_diagnosis(v),
        axes=axes, priority=_priority_section(v),
        hard=v.tags_of("岗位硬约束"),
        hints=[it for it in v.tags_of("诊断提示") if it.score < it.max_score],   # 达标不提示
        project_hint=v.project_hint, sections=sections, overload=v.overload_warning, comment=manual_comment,
    )
