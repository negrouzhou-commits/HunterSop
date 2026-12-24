"""E' 呈现层：HTML 皮肤（屏显版 + A4 打印版，输出打磨阶段 3）。

设计纪律（沿用 loop/v2 tokens.css 与 ia-spec.md 的裁决口径）
--------------------------------------------------------------------------
1. **单一数据源**：分数、轴分、优先级排序、一句话诊断全部复用 report.py 的
   既有函数（_collect_gaps / _one_line_diagnosis / _fmt_cost / _passed），
   HTML 层只负责排版，绝不另算一遍分。改口径只改一处。
2. **阅读顺序 = 决策顺序**：结论（总分/等级/一句话）→ 缺口（四轴）→
   先修哪个（Top5）→ 逐项证据 → 总评。左栏常驻四轴，滚到明细也不迷失。
3. **token 纪律**：颜色/字号/间距只引用 CSS 变量，禁魔法数字；语义色 4 + 灰阶 3。
4. **灰度可辨**：三档严重度各带字形标记（✕ / ! / ✓）与不同明度，去色仍能读。
5. **密度红线 15–20 组块**：满分项折叠成一行，失分项才展开成卡片。
6. **三态验收**：屏显（双栏 sticky）/ A4 打印（单栏、分页不破卡）/ 灰度打印。
"""
from __future__ import annotations

import html
import re
from datetime import datetime

from markupsafe import Markup

from .analysis import (
    _AXIS_DESC,
    _UNFIXABLE,
    _collect_gaps,
    _fmt_cost,
    _one_line_diagnosis,
)
from .axes import AxesVerdict
from .layer_a import AItem
from .layer_b import BItem
from .layer_c import CItem
from .parser import ParsedResume
from .templating import render

# 改写对照的三种病名（贴原句的药丸文案）
_RW_PILL = {
    "B1": ("缺可验证结果", "补数字"),
    "B4": ("只写职责", "写变化"),
}

# CSS（含 token）已移到 templates/dimension.css，由模板原样插入


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _grade_key(grade: str) -> str:
    return {"优秀": "ok", "需整改": "warn"}.get(grade, "fatal")


def _passed(it) -> bool:
    return it.passed


def _split_rw(text: str) -> tuple[str, str]:
    """把 `「原句」→「改写」` 拆成两段；格式不符则原样返回在 before 位。"""
    if not text:
        return "", ""
    m = re.match(r"^「(.+?)」\s*→\s*「(.*)」$", text.strip(), re.DOTALL)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return text.strip(), ""


def _rw(it) -> dict | None:
    before, after = _split_rw(it.before_after)
    if not before:
        return None
    bad_pill, good_pill = _RW_PILL.get(it.code, ("原句", "改写"))
    return {"bad_pill": bad_pill, "before": before, "good_pill": good_pill, "after": after}


def _card(it) -> dict:
    return {"code": it.code, "name": it.name, "score": it.score, "max": it.max_score,
            "gain": it.max_score - it.score, "unfixable": it.code in _UNFIXABLE,
            "passed": _passed(it), "evidence": it.evidence, "suggestion": it.suggestion,
            "rw": _rw(it), "needs_review": it.needs_review}


def _table_rows(items: list) -> list[dict]:
    return [{"ok": _passed(it), "name": it.name, "evidence": it.evidence,
             "score": it.score, "max": it.max_score,
             "gain": "" if _passed(it) else f"+{it.max_score - it.score}"} for it in items]


def _fold(items: list) -> dict:
    return {"kind": "fold", "entries": [{"code": it.code, "name": it.name, "score": it.score,
                                       "max": it.max_score} for it in items]}


def _axis_section(no: str, ax) -> dict:
    a_items = [it for it in ax.items if isinstance(it, AItem)]
    b_items = [it for it in ax.items if isinstance(it, BItem)]
    c_items = [it for it in ax.items if isinstance(it, CItem)]
    blocks: list[dict] = []
    if a_items:
        bad = [it for it in a_items if not _passed(it)]
        if bad:
            blocks.append({"kind": "table", "rows": _table_rows(bad)})
        blocks.append(_fold([it for it in a_items if _passed(it)]))
    if b_items:
        bad = sorted([it for it in b_items if it.score < it.max_score],
                     key=lambda i: (i.max_score - i.score), reverse=True)
        blocks.extend({"kind": "card", "card": _card(it)} for it in bad)
        blocks.append(_fold([it for it in b_items if it.score >= it.max_score]))
    if c_items:
        bad = [it for it in c_items if not _passed(it)]
        if bad:
            blocks.append({"kind": "table", "rows": _table_rows(bad)})
        blocks.append(_fold([it for it in c_items if _passed(it)]))
    # 旧实现：各块拼起来为空（只有空的已达标折叠）时，补一句「均已达标」
    if all(b["kind"] == "fold" and not b["entries"] for b in blocks):
        blocks.append({"kind": "allpass"})
    return {"no": no, "name": ax.name, "desc": _AXIS_DESC[ax.name], "blocks": blocks}


_JUDGE = {"llm_partial": ("flat", "LLM 部分判定 + 人工复核（判定轮次异常）"),
          "full": ("ok", "✓ LLM 判定 + 人工复核"),
          "fallback": ("fatal", "⛔ LLM 不可用 · 已回落规则"),
          "debug": ("flat", "链路调试模式 · 未接入 LLM")}


def build_html(
    r: ParsedResume,
    v: AxesVerdict,
    manual_comment: str = "",
    stamp: str | None = None,
) -> str:
    """生成自包含 HTML 报告（无外部依赖，可直接打印成 A4 PDF）。模板 templates/dimension.html.j2。"""
    now = stamp or datetime.now().strftime("%Y-%m-%d %H:%M")
    mode = str(v.judge_mode)
    full = mode in ("llm", "llm_partial")
    jk = "llm_partial" if mode == "llm_partial" else ("full" if full else ("fallback" if "llm" in mode else "debug"))
    has_jd = not v.axis["岗位匹配"].untested
    if has_jd:
        note = f"能力分 {v.raw}/{v.raw_max}，按 {v.raw_max} 分制归一化为百分制"
    else:
        note = (f"能力分 {v.raw}/{v.raw_max}——未提交 JD，岗位匹配轴未测，"
                f"按可得满分 {v.raw_max} 归一化；提交 JD 后口径更严")

    alerts = []
    if "llm" in mode and not full:
        alerts.append({"warn": False, "text": "⛔ 本报告不得交付：B 层语义判定调用失败，"
                                              "已回落规则兜底，成果表达轴分数可能偏低。请稍后重跑。"})
    if v.gate_applied:
        alerts.append({"warn": False, "text": "⛔ 门槛封顶生效：机器可读轴得分率低于 60%——"
                       "版式问题是第一道淘汰，先修机器可读轴，其他轴的分值在它及格前只是装饰。"})
    if v.overload_warning:
        alerts.append({"warn": True, "text": "⚠ 关键词命中率已超 85%，不建议继续堆砌——"
                                             "现代解析系统可检测堆砌行为，过犹不及。"})

    axes = []
    for ax in v.axes:
        if ax.untested:
            axes.append({"untested": True, "name": ax.name})
            continue
        ratio = ax.score / max(ax.max_score, 1)
        axes.append({"untested": False, "name": ax.name, "score": ax.score, "max": ax.max_score,
                     "key": "ok" if ratio >= 0.8 else ("warn" if ratio >= 0.6 else "fatal"),
                     "pct": f"{ratio * 100:.1f}"})

    gaps = _collect_gaps(v)[:5]
    top_gain = max((g["gain"] for g in gaps), default=1) or 1
    queue = [{"rk": f"{n:02d}", "name": g["name"], "fix": g["fix"],
              "w": f"{g['gain'] / top_gain * 100:.1f}", "gain": g["gain"], "cost": _fmt_cost(g["cost"])}
             for n, g in enumerate(gaps, 1)]

    # 章节编号：01 先修清单 → 02.. 四轴明细 → 末位 总评（未测轴不占号）
    measured = [ax for ax in v.axes if not ax.untested]
    jd_body = ""
    if has_jd and v.jd_skills_note:
        jd_body = Markup.escape(v.jd_skills_note).replace("**", "").replace("\n\n", Markup("<br>"))

    return render(
        "dimension.html.j2",
        file_name=r.file_name, score=v.normalized, now=now, grade=v.grade, gkey=_grade_key(v.grade),
        judge={"cls": _JUDGE[jk][0], "text": _JUDGE[jk][1]}, note=note, alerts=alerts, axes=axes,
        hard=v.tags_of("岗位硬约束"),
        hints=[it for it in v.tags_of("诊断提示") if it.score < it.max_score],   # 达标不提示
        project_hint=v.project_hint,
        diagnosis=_one_line_diagnosis(v), queue=queue,
        sections=[_axis_section(f"{i + 2:02d}", ax) for i, ax in enumerate(measured)],
        summary_no=f"{len(measured) + 2:02d}", jd_body=jd_body, jd_desc=_AXIS_DESC["岗位匹配"],
        comment=manual_comment,
    )


def build_html_file(r, v, path: str, manual_comment: str = "") -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_html(r, v, manual_comment))
    return path
