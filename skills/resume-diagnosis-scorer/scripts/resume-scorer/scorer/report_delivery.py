"""交付版报告：一条动线 / 双段总-分-总 / I 档 C（F 下半步的真实落地）。

拍板与依据
----------
`视觉重构/逐页用户心智与P1可视化欠账_20261112.md`
  §九（2026-11-12 17:28 拍板 J 双段总-分-总 + I 档 C + C4 挂起）
  §十（F 下半步：把静态稿落进渲染器）、§8.2（4 处语义色外借清单）

设计纪律
--------
1. **单一数据源**：分数、轴分、Top5、一句话诊断全部复用 `report.py`，绝不另算一遍。
   理论分按 `(v.raw + sum(gain)) / v.raw_max × 100` 现算，标「理论值，需复测」。
2. **E 一条动线一个 P1**：P1 判决页 → P2…N 稿件长卷 → P.last 行动总账与依据层，
   同一份自包含 HTML。不再有两份独立文件各带首页。
3. **J 双段总-分-总**：P1 只留 1 行先修方向 + 不带箭头的指路文字；全量 Top5、
   25 项明细、口径、判定模式、免责声明全部收进 P.last（接住 §6.1 B 类）。
4. **I 档 C 通道隔离**：品牌蓝明度阶梯 `--brand-mid/light/pale` 只染 P1 / P.last 的
   **非语义量级图形**（标尺分段、缺口实心、回报条、标题下边框、主刻度）；
   三态语义色只出现在 P2…N 稿件卷的药丸 / 行组。两类元件**不同页**，天然视区隔离。
5. **C4 继续挂起**：大分数仍中性墨 `--ink`，不随分换色。
6. **H 已拍删除 CTA**：全篇无箭头跳转、无锚点承诺；指路文字只说明内容在哪一页。
7. **不丢结论**：挂不回原句的 finding 统一收进 P.last「未定位原句的结论」条。

与 `report_html.py` 的关系：维度附页仍产屏显双栏版（DOM 由 tests/test_contract.py 钉住），
本文件是 A4 交付主件；两者共用同一套分数字段与丙′ token。
"""
from __future__ import annotations

import html
from datetime import datetime

from markupsafe import Markup

from .analysis import (
    _collect_gaps,
    _fmt_cost,
    _one_line_diagnosis,
)
from .axes import AxesVerdict
from .layer_b import clip_phrase
from .parser import ParsedResume
from .registry import BY_CODE
from .report_annotated import (  # 复用稿件挂靠与药丸分级，口径唯一
    _LONE_MARK_RE,
    _locate,
    _sev,
)
from .templating import render
from .version import SPEC_VERSION

# CSS（含 token）已移到 templates/delivery.css，由模板原样插入


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _passed(it) -> bool:
    return bool(it.passed)


def _judge_label(mode: str) -> str:
    if mode == "llm_partial":
        return "LLM 部分判定 + 人工复核（判定轮次异常）"
    full = mode in ("llm", "llm_partial")
    if full:
        return "LLM 判定 + 人工复核"
    if "llm" in mode:
        return "LLM 不可用 · 已回落规则判定"
    return "链路调试模式 · 未接入 LLM"


def _gap_rows(v: AxesVerdict) -> list[dict]:
    measured = [ax for ax in v.axes if not ax.untested]
    weak = min(measured, key=lambda a: a.ratio).name if measured else ""
    rows = []
    for ax in v.axes:
        if ax.untested:
            rows.append({"untested": True, "name": ax.name})
            continue
        pct = ax.score / max(ax.max_score, 1) * 100
        rows.append({"untested": False, "name": ax.name, "weak": ax.name == weak,
                     "pct": f"{pct:.1f}", "score": ax.score, "max": ax.max_score})
    return rows


def _manuscript_data(r: ParsedResume, b_findings: list) -> tuple[dict, list]:
    """稿件长卷（v3.7.4 卡片版，IA §2）：只印有 ✕/! 标记的行，按原文顺序、按小节分组，达标行收成一行。
    挂不回原句的结论仍返回给 P.last。

    2026-11-17 用户拍板删除「卡片序号 = 先修队列序号」：旧实现的序号从未生效（对 HTML 片段做前缀匹配，
    永远不命中，25 组 golden 产物里 0 次），图例与卡片徽标一并删去，排序维持原文顺序。"""
    lines = [ln.rstrip() for ln in r.full_text.splitlines()]
    kinds = r.line_kinds
    if len(kinds) != len(lines):
        kinds = ["work"] * len(lines)

    # 1) finding 挂行（同一行多条合并）
    hits: dict[int, dict] = {}
    unmatched: list = []
    n_hard = n_soft = 0
    for fd in b_findings or []:
        idx = _locate(fd.text, lines)
        if idx < 0:
            unmatched.append(fd)
            continue
        h = hits.setdefault(idx, {"pills": [], "advise": set(), "bad": False, "good": False,
                                  "text": lines[idx].strip()})
        for p_ in fd.pills:
            sev = _sev(p_)
            h["bad"] = True
            n_hard += sev == "hard"
            n_soft += sev == "soft"
            h["pills"].append({"sev": sev, "text": p_})
        if fd.good and not fd.pills:
            h["good"] = True
            h["pills"].append({"sev": "good", "text": "量化达标"})
        hint = fd.rewrite or fd.fix
        if hint:
            h["advise"].add(clip_phrase(hint))

    # 2) 行分类：标记行（✕/!）/ 达标行 / 无标记行（不印）
    shown: dict[int, dict] = {}
    good_lines: dict[int, bool] = {}
    n_total = 0
    for i, ln in enumerate(lines):
        t = ln.strip()
        if not t or (_LONE_MARK_RE.match(t) and i not in hits):
            continue
        n_total += 1
        h = hits.get(i)
        if not h:
            continue
        if h["bad"]:
            shown[i] = h
        elif h["good"]:
            good_lines[i] = True

    # 3) 小节分组：heading 行切节；首节前 / 无标题 → 「开篇」
    sections: list[dict] = []
    cur = {"title": "开篇", "lines": []}
    for i in range(len(lines)):
        if kinds[i] == "heading" and lines[i].strip():
            sections.append(cur)
            cur = {"title": lines[i].strip()[:14], "lines": []}
        cur["lines"].append(i)
    sections.append(cur)
    # 2026-11-18：原文没有「工作经历」标题时（工作条目直接跟在「个人信息」后面），
    # 工作行会被归到非工作标题的节下（实测餐厅简历的卡片显示在「个人信息」下）。
    # 这里把非工作标题节里从第一条工作行起的部分单独成节，标注「原文无标题」。
    nonwork_titles = {"个人信息", "基本信息", "联系方式", "个人简介", "个人总结", "自我评价", "开篇"}
    split_sections: list[dict] = []
    for sc in sections:
        if sc["title"] in nonwork_titles:
            wi = next((k for k, i in enumerate(sc["lines"]) if kinds[i] == "work"), None)
            if wi not in (None, 0):
                split_sections.append({"title": sc["title"], "lines": sc["lines"][:wi]})
                split_sections.append({"title": "工作经历（原文无标题）", "lines": sc["lines"][wi:]})
                continue
        split_sections.append(sc)
    sections = [sc for sc in split_sections
                if any(i in shown or i in good_lines for i in sc["lines"])]
    if len(sections) == 1 and sections and sections[0]["title"] == "开篇":
        sections[0]["title"] = "全文"

    # 4) 每节按原文序列出标记卡，末尾附达标行计数
    out_secs = []
    for sc in sections:
        cards = [_card(shown[i]) for i in sc["lines"] if i in shown]
        gcount = sum(1 for i in sc["lines"] if i in good_lines)
        if cards or gcount:
            out_secs.append({"title": sc["title"], "cards": cards, "gcount": gcount})
    return ({"n_total": n_total, "n_marked": len(shown), "sections": out_secs,
             "n_hard": n_hard, "n_soft": n_soft, "n_good": len(good_lines)}, unmatched)


def _manuscript(r: ParsedResume, b_findings: list) -> tuple[str, list]:
    """稿件长卷 HTML 片段 + 挂不回原句的结论（契约直接检查这段 HTML）。"""
    ms, unmatched = _manuscript_data(r, b_findings)
    return render("delivery_manuscript.html.j2", ms=ms), unmatched


def _card(h: dict) -> dict:
    glyph = "✕" if any(p["sev"] == "hard" for p in h["pills"]) else "!"
    # 旧实现对已转义的 HTML 片段排序；按转义后文本排序以保持同一顺序
    return {"cls": "card hard" if glyph == "✕" else "card soft", "glyph": glyph,
            "text": h["text"], "pills": h["pills"], "advise": sorted(h["advise"], key=_e)}


def _detail(v: AxesVerdict) -> dict:
    cols, untested = [], []
    for ax in v.axes:
        if ax.untested:
            untested.append(ax.name)
            continue
        # v3.6：needs_review 在主交付以 ◆ 标出（低分不可解释比低分更麻烦）
        rows = [{"ok": _passed(it), "name": it.name, "rv": it.needs_review,
                 "v": f"{it.score}/{it.max_score}"} for it in ax.items]
        # 不计分诊断提示挂在注册表 shown_under 指定的轴下，标「不计分」（✕/· 仍按判定）
        rows += [{"ok": _passed(it), "name": it.name, "rv": False, "v": "不计分"}
                 for it in v.tags_of("诊断提示") if BY_CODE[it.code].shown_under == ax.name]
        cols.append({"name": ax.name, "score": ax.score, "max": ax.max_score, "rows": rows})
    return {"cols": cols, "ncols": max(1, len(cols)), "untested": "、".join(untested),
            "n_tested": sum(len(ax.items) for ax in v.axes if not ax.untested)}


def build_delivery_html(
    r: ParsedResume,
    v: AxesVerdict,
    b_findings: list,
    manual_comment: str = "",
    stamp: str | None = None,
    layout: str = "a4",
) -> str:
    """生成一条动线的交付版 HTML（自包含、无脚本、无外链）。模板 templates/delivery.html.j2。

    layout="a4"：A4 附件；layout="narrow"：105mm × 297mm 窄页主交付（2026-11-16 用户拍板）。
    两种布局同内容同结构，只差页面几何。"""
    now = stamp or datetime.now().strftime("%Y-%m-%d %H:%M")
    gaps = _collect_gaps(v)[:5]
    total_gain = sum(g["gain"] for g in gaps)
    theory = None
    if gaps and not v.gate_applied:
        theory = round((v.raw + total_gain) / max(v.raw_max, 1) * 100)
    has_jd = not v.axis["岗位匹配"].untested
    # 离线（链路调试）不是交付口径：页眉横幅显式说明，配合文件名「_调试版」
    debug = "llm" not in str(v.judge_mode)

    scale_key = "刻度：60 封顶 · 70 需整改 · 85 优秀"
    pot = None
    if theory is not None and theory > v.normalized:
        pot = {"left": min(theory, 100), "theory": theory}
        scale_key += "　｜　空心点 = 先修队列补满后的理论分，需复测"
    if v.gate_applied:
        scale_key += "　｜　门槛封顶生效，理论分不适用，未显示潜力点"

    top = max((g["gain"] for g in gaps), default=1) or 1
    queue = [{"rk": f"{n:02d}", "name": g["name"], "w": f"{g['gain'] / top * 100:.1f}",
              "gain": g["gain"], "cost": _fmt_cost(g["cost"])} for n, g in enumerate(gaps, 1)]

    ms, unmatched = _manuscript_data(r, b_findings)
    jd_body = ""
    if has_jd and v.jd_skills_note:     # v3.7.2：JD 技能清单；无 JD 不出该区块
        jd_body = Markup.escape(v.jd_skills_note).replace("**", "").replace("\n\n", Markup("<br>"))

    return render(
        "delivery.html.j2",
        file_name=r.file_name, score=v.normalized, grade=v.grade, now=now, spec_version=SPEC_VERSION,
        draft="" if manual_comment.strip() else " · 内部草稿 · 未签字",
        judge_label=_judge_label(str(v.judge_mode)), judge_mode=str(v.judge_mode), has_jd=has_jd,
        n_measured=sum(1 for ax in v.axes if not ax.untested),
        n_items=sum(len(ax.items) for ax in v.axes),
        pot=pot, scale_key=scale_key, diagnosis=_one_line_diagnosis(v), gate=v.gate_applied,
        overload=v.overload_warning, gap_rows=_gap_rows(v),
        n_gaps=len(gaps), total_gain=total_gain, theory=theory, raw=v.raw, raw_max=v.raw_max,
        ms=ms, queue=queue, jd_body=jd_body, detail=_detail(v),
        debug_html=(Markup('<div class="gate">⛔ 链路调试模式（未接入 LLM）：本报告不得交付，'
                           'B 层语义判定未执行，分数不具参考性。</div>\n    ') if debug else ""),
        hard_names=[it.name for it in v.tags_of("岗位硬约束")],
        unmatched=[f.text[:40] for f in unmatched],
        # v3.7.2 签字门禁：总评区块始终出现；未签字渲染占位，不得交付
        comment=manual_comment if manual_comment.strip() else "",
        bodycls="narrow-page" if layout == "narrow" else "a4-page",
        page_css="@page{size:105mm 297mm;margin:8mm 7mm}" if layout == "narrow" else "",
    )


def build_delivery_html_file(r, v, b_findings, path: str,
                             manual_comment: str = "", layout: str = "a4") -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_delivery_html(r, v, b_findings, manual_comment, layout=layout))
    return path
