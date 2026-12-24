"""批注版简历（稿件中心呈现）：简历原稿当画布，verdict 药丸打在句子和字段上。

范式依据（2026-11-11 拍板）：
    维度中心报告（仪表盘 + 维度列表）把密度外包给交互；人工专家报告天然是稿件中心的——
    直接引用原句、点名弱动词、逐条替换。中文市场没有人做「批注版简历」交付，这是差异化主图。
    4 轴管引擎口径，批注稿管呈现主体，维度报告降级为附页。

数据契约：
    药丸来源 = LayerBResult.findings（每条 text 必须能挂回原文）+ 轴失分项（文档级）。
    挂不回原句的结论不允许悄悄丢失，统一兜底收进「整页批注」条。

自包含约束：单文件 HTML，无脚本、无外部字体、无外链；灰度打印仍可辨（药丸带字形标记）。
"""
from __future__ import annotations

import re
from datetime import datetime
from html import escape as _e

from .axes import AxesVerdict
from .layer_b import clip_phrase
from .parser import ParsedResume
from .templating import render

# 药丸三态：红=硬伤（无量化/职责未成果） 黄=弱项（弱动词/套话/第一人称/超长） 绿=达标
_HARD_PILLS = {"无量化", "职责未成果"}
_SOFT_PILLS = {"弱动词", "套话", "第一人称", "超长"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _subseq(needle: str, hay: str) -> bool:
    """保序子序列：允许硬折行把原句拆进两行。"""
    it = iter(hay)
    return all(ch in it for ch in needle)


def _sev(pill: str) -> str:
    root = pill.split("「")[0]
    return "hard" if root in _HARD_PILLS else "soft"


# v3.6.6：只有项目符号的行（PDF 常把「•」单独抽成一行）
_LONE_MARK_RE = re.compile(r"^[•·▪◦‣\-*●○■□➢►]+$")


def _locate(text: str, lines: list[str]) -> int:
    """把 finding.text 挂回原稿行号；支持跨一行折行与子序列匹配。"""
    key = _norm(text)
    if not key:
        return -1
    nls = [_norm(ln) for ln in lines]
    for i, nl in enumerate(nls):
        if key in nl:
            return i
    for span in range(2, 13):              # 硬折行：句被拆进相邻多行（v3.6.11 与坐标合并上限一致）
        for i in range(len(nls) - span + 1):
            if key in "".join(nls[i:i + span]):
                return i
    for i, nl in enumerate(nls):           # 宽松兜底：保序子序列
        if len(key) >= 8 and _subseq(key, nl):
            return i
    for i in range(len(nls) - 1):
        if len(key) >= 8 and _subseq(key, nls[i] + nls[i + 1]):
            return i
    return -1


def _mode_banner(mode: str) -> tuple[str, str]:
    """返回 (mode_label, 不得交付横幅)。口径与 report.py 一致。"""
    if mode == "llm_partial":
        return "LLM 部分判定 + 人工复核（判定轮次异常）", ""
    full = mode in ("llm", "llm_partial")
    if full:
        return "LLM 判定 + 人工复核", ""
    if "llm" in mode:
        return "⛔ LLM 不可用，已回落规则判定", (
            "> ⛔ 本稿不得交付：B 层语义判定调用失败，已回落规则兜底，"
            "成果表达药丸可能偏多/偏严。请稍后重跑。")
    return "链路调试模式（未接入 LLM）", ""


def _axis_chips(v: AxesVerdict) -> list[dict]:
    chips = []
    for ax in v.axes:
        pct = int(ax.ratio * 100) if not ax.untested else 0
        cls = "ok" if pct >= 60 else ("mid" if pct >= 40 else "bad")
        label = f"{ax.score}/{ax.max_score}" if not ax.untested else "未测"
        chips.append({"cls": cls, "name": ax.name, "label": label, "pct": pct})
    return chips


def _doc_notes(v: AxesVerdict, unmatched: list) -> list[dict]:
    """文档级结论：没有句子可挂的失分项（A 层、B7–B11、C 层）+ 挂靠失败的逐条结论。"""
    notes = []
    seen = set()
    for ax in v.axes:
        for it in ax.items:
            code, mx, sc = it.code, it.max_score, it.score
            if sc >= mx or not code:
                continue
            # B1–B6 已有逐条药丸，不重复出现在整页批注里
            if code in {"B1", "B2", "B3", "B4", "B5", "B6"}:
                continue
            # 原实现按 evidence / suggestion 字段名读，A 层（字段叫 detail / fix）因此恒为空、
            # 只印项名。保持该呈现不变（改呈现须另行拍板）。
            is_a = code.startswith("A")
            ev = "" if is_a else (it.evidence or "").strip()
            sg = "" if is_a else (it.suggestion or "").strip()
            key = code + ev[:20]
            if key in seen:
                continue
            seen.add(key)
            notes.append({"code": code, "text": ev[:80] or it.name, "tail": sg[:60]})
    for fd in unmatched:
        notes.append({"code": "原文", "text": f"（未定位原句）{fd.text[:50]}",
                      "tail": "、".join(fd.pills) or "结论"})
    return notes


def render_annotated(r: ParsedResume, v: AxesVerdict, b_findings: list) -> str:
    """生成批注版简历：单文件自包含 HTML，无脚本。模板 templates/annotated.html.j2。

    b_findings = LayerBResult.findings（逐条药丸，来自 layer_b 两模式统一导出）。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    has_jd = not v.axis["岗位匹配"].untested
    mode_label, banner = _mode_banner(str(v.judge_mode))

    lines = [ln.rstrip() for ln in r.full_text.splitlines()]
    body = []            # (行号, 药丸列表, 改写方向)
    unmatched: list = []
    n_hard = n_soft = n_good = 0
    for fd in list(b_findings or []):
        idx = _locate(fd.text, lines)
        if idx < 0:
            unmatched.append(fd)
            continue
        pills = []
        for p in fd.pills:
            sev = _sev(p)
            n_hard += sev == "hard"
            n_soft += sev == "soft"
            pills.append({"sev": sev, "text": p})
        if fd.good and not fd.pills:
            n_good += 1
            pills.append({"sev": "good", "text": "量化达标"})
        advise = fd.rewrite or (clip_phrase(fd.fix) if fd.fix else "")
        body.append((idx, pills, advise))

    rows: list[dict] = []
    for i, ln in enumerate(lines):
        t = ln.strip()
        if not t:
            rows.append({"blank": True})
            continue
        hits = [h for h in body if h[0] == i]
        if _LONE_MARK_RE.match(t) and not hits:
            continue                    # v3.6.6：PDF 单独抽出的「•」行不印
        row = {"blank": False, "hit": bool(hits), "text": t, "cls": "ln", "glyph": "",
               "pills": [p for h in hits for p in h[1]],
               # 旧实现对已转义的 HTML 片段去重排序；按转义后文本排序以保持同一顺序
               "advise": sorted({h[2] for h in hits if h[2]}, key=_e)}
        sevs = {p["sev"] for p in row["pills"]}
        # 最高严重度决定字形栏与整行底色；硬伤 > 弱项 > 达标
        for sev, glyph in (("hard", "✕"), ("soft", "!"), ("good", "✓")):
            if sev in sevs:
                row["cls"], row["glyph"] = f"ln {sev}", glyph
                break
        rows.append(row)

    return render("annotated.html.j2",
                  file_name=r.file_name, score=v.normalized, grade=v.grade,
                  jd_note="含 JD 计分" if has_jd else f"未提交 JD，按 {v.raw_max} 分制归一",
                  axes=_axis_chips(v), now=now, mode_label=mode_label, banner=banner,
                  notes=_doc_notes(v, unmatched), lines=rows,
                  n_hard=n_hard, n_soft=n_soft, n_good=n_good)
