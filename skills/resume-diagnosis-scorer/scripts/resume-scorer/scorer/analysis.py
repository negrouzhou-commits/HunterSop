"""领域服务：只看分数与判定项，不产出任何格式。

先修队列排序、一句话诊断、修复耗时与轴描述曾住在 md 渲染器 `report` 里，导致三个渲染器
都要从「报告生成器」拿业务规则（分层倒置）。2026-11-18 第二批重构抽出本模块：
四个渲染器只读这里的函数。
"""
from __future__ import annotations

from . import registry as _reg
from .axes import AxesVerdict
from .layer_b import clip_phrase


def _bar(score: int, max_s: int, width: int = 20) -> str:
    filled = round(score / max(max_s, 1) * width)
    return "█" * filled + "░" * (width - filled)


def _passed(it) -> bool:
    return it.passed


def _fmt_cost(minutes: int) -> str:
    if minutes < 60:
        return f"约 {minutes} 分钟"
    h, m = divmod(minutes, 60)
    return f"约 {h} 小时" + (f" {m} 分钟" if m else "")


# 修复耗时（分钟）——来源：聚类文档 §三「25 项逐项档案」修复成本列
# 不可改项（履历事实）不进优先级队列。两者都由 scorer/registry.py 推导
_COST_MIN = _reg.COST_MIN
_UNFIXABLE = _reg.UNFIXABLE


def _collect_gaps(v: AxesVerdict) -> list[dict]:
    """收集全部失分项 → 候选队列条目（含回报字段）。"""
    gaps: list[dict] = []
    for ax in v.axes:
        if ax.untested:
            continue
        for it in ax.items:
            code = it.code
            if code in _UNFIXABLE or code not in _COST_MIN:
                continue
            if code == "B9" and any(g["code"] == "A8" for g in gaps):
                # B9 与 A8 同一行判据（字数），A8 已覆盖时不再重复进队列
                continue
            gain = it.max_score - it.score
            if gain <= 0:
                continue
            fix = it.suggestion
            gaps.append({
                "code": code, "name": it.name, "gain": gain,
                "cost": _COST_MIN[code], "fix": fix,
            })
    # 回报 = 可补分 ÷ 耗时；分相同时补分多的优先
    gaps.sort(key=lambda g: (g["gain"] / g["cost"], g["gain"]), reverse=True)
    return gaps


def _priority_section(v: AxesVerdict) -> list[str]:
    """Top5 优先级队列：先修哪个、怎么修、值几分、花多久。"""
    gaps = _collect_gaps(v)[:5]
    if not gaps:
        return []
    out = ["### 🎯 先修这 5 项（按回报排序：补分 ÷ 耗时）", ""]
    for n, g in enumerate(gaps, 1):
        out.append(f"{n}. **{g['name']}**（+{g['gain']} 分，{_fmt_cost(g['cost'])}）：{g['fix']}")
    out.append("")
    return out


def _one_line_diagnosis(v: AxesVerdict) -> str:
    """一句话诊断：HR 15 秒会死在哪。取可补分最大的失分项（最痛的点），
    与优先级队列（性价比序）目的不同：队列管「先修哪个划算」，这里管「死在哪」。"""
    if v.gate_applied:
        return "第一关是机器可读：版式问题让 ATS 读不进去，先修机器可读轴——其他轴的失分在它及格前不用管。"
    gaps = _collect_gaps(v)
    if not gaps:
        return "各轴均有不错基础，按优先级队列做细节修缮即可。"
    # gain 平分时取修复更快的（更快见效）
    top = max(gaps, key=lambda g: (g["gain"], -g["cost"]))
    fix = clip_phrase(top["fix"])   # v3.6.7：短语边界截断，不切断引号
    return f"最先卡在「{top['name']}」——{fix}（修完 +{top['gain']} 分，是所有扣分里最重的一项）。"




_AXIS_DESC = {
    "机器可读": "ATS 能不能读出你——章节、联系方式、日期、表格、字体、页数",
    "结构完整": "对方 15 秒能不能抓到你是谁——摘要、页数、教育、履历交代",
    "成果表达": "每条经历是不是在讲成果而不是职责——量化、动词、对照改写",
    "岗位匹配": "和这份 JD 对不对得上——技能、职责、经验（需提交 JD）",
}
