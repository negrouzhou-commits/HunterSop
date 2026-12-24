"""B 层评分：只吃事实对象，纯函数，不调 LLM、不读文件。

2026-11-18 第三批（ADR-1 第一步）：从 `judge_b_lines` 拆出。B1/B2/B3/B4/B5/B7 的分值、
判定依据文案与逐条 Finding 全部在这里；事实由 `layer_b_lines.annotate()` 产出。
"""
from __future__ import annotations

from .facts import BFacts
from .layer_b import (
    B_SPEC,
    BItem,
    Finding,
    LayerBResult,
    _ba,
    b4_score,
    b5_length_score,
    is_seniority_only,
)


def score_b(facts: BFacts, base_items: list) -> LayerBResult:
    """事实 → B 层分数。base_items 提供非语义项（B6/B8/B9/B10/B11）的规则判定。"""
    from .layer_b_lines import (  # 延迟导入避免循环
        B1_EDGES,
        BAND_GUARD,
        MIN_BULLET,
        WORK_ROLES,
        _band,
    )
    base = LayerBResult(items=list(base_items))
    off = {i.code: i for i in base_items}
    findings: list[Finding] = []
    bullets = [v for v in facts.lines if v.role in WORK_ROLES and len(v.text) >= MIN_BULLET]
    n = len(bullets)
    quant = sum(1 for v in bullets if v.has_quant)
    sum(1 for v in bullets if v.strength == "weak")
    duty = sum(1 for v in bullets if v.outcome == "duty" and not v.has_quant)
    problems = facts.problems

    findings: list[Finding] = []
    for v in bullets:
        t = v.text
        pills: list[str] = []
        if v.strength == "weak" and getattr(v, "verb", None):
            pills.append(f"弱动词「{v.verb[:6]}」")
        if not v.has_quant:
            pills.append("无量化")
        # v3.7.11 绿标边界 B：弱动词 + 职责描述，有数量词也提示（只动呈现；B4 计分不变）
        if v.outcome == "duty" and (not v.has_quant or v.strength == "weak"):
            pills.append("职责未成果")
        if len(t) > 60:
            pills.append("超长")
        rw = (getattr(v, "rewrite", None) or "").strip()
        if pills or rw:
            findings.append(Finding(
                text=t[:120], pills=pills, rewrite=rw[:60],
                fix="补可验证结果（规模/增长/效率/金额）" if "无量化" in pills else
                    ("改用主动性动词开头" if pills and pills[0].startswith("弱动词") else
                     ("拆分到 20–60 字" if "超长" in pills else "")),
            ))
        elif v.has_quant and v.outcome == "change" and not is_seniority_only(t):
            findings.append(Finding(text=t[:120], good=True))
    for v in facts.lines:
        if getattr(v, "typo", None):
            w, r_ = v.typo
            findings.append(Finding(text=v.text[:120], pills=[f"疑似错字「{w}→{r_}」"],
                                    fix=f"核对：「{w}」是否应为「{r_}」（只提示，不计分）"))

    def _note_tail() -> str:
        tail = ""
        if facts.votes > 1:
            qs = facts.round_quant
            tail += f"；{facts.votes} 轮逐行投票（各轮量化 {min(qs)}–{max(qs)} 条）"
        if problems:
            tail += f"；{len(problems)} 处标注校验未通过"
        if facts.conflicts:
            tail += f"；{facts.conflicts} 行模型与规则角色不一致，需人工复核"
        if facts.all_degraded:
            tail += f"；{facts.degraded_rounds} 轮输出均异常，取最严一轮定分，需人工复核"
        elif facts.degraded_rounds:
            tail += f"；{facts.degraded_rounds} 轮输出异常已剔除"
        return tail

    # B1
    ratio = quant / max(n, 1)
    edge = any(abs(ratio - e) <= BAND_GUARD for e in B1_EDGES)
    no_q = [v for v in bullets if not v.has_quant]
    off["B1"] = BItem(
        "B1", "量化成果比例", [0, 3, 6, 10][_band(ratio, B1_EDGES)] if n else 0, 10,
        (f"逐行标注：{quant}/{n} 条成果条目含可验证量化（{ratio:.0%}）"
         + ("；比例贴近分档线，按从严口径取低档" if edge else "") + _note_tail())
        if n else "未检测到工作 / 项目成果条目，量化比例未测" + _note_tail(),
        "把工作成果改写为含数字的表述（比例/规模/时长/金额；中文数字与「从 X 到 Y」也算）",
        before_after=_ba(no_q[0].text, no_q[0].rewrite or "补一句可验证结果（规模/增长/效率/金额）", 60)
        if no_q else "",
        needs_review=bool(problems) or edge or bool(facts.conflicts) or not n,
        subs={"n": n, "quant": quant, "ratio": round(ratio, 3), "edge": edge},
    )
    # B4
    duty_rows = [v for v in bullets if v.outcome == "duty" and not v.has_quant]
    off["B4"] = BItem(
        "B4", "职责vs成果导向", (b4_score(duty)) if n else 0, 10,
        f"{duty}/{n} 条只写职责未写变化" if n else "未检测到成果条目，职责/成果判定未测",
        "每条 bullet 回答「带来了什么变化」，用前→后对比",
        before_after=_ba(duty_rows[0].text, duty_rows[0].rewrite or "每条补一句「带来的变化」：指标前→后 或 规模提升幅度", 60)
        if duty_rows else "",
        needs_review=True, subs={"n": n, "duty": duty},
    )
    # B5（与 B1/B2/B4 同一分母）
    b5, b5_note = b5_length_score([len(v.text) for v in bullets])   # v3.7.7 占比分档
    off["B5"] = BItem(
        "B5", "bullet长度", b5, 3, b5_note,
        "一条 bullet 只讲一个成果，20–60 字（两行以内）；超过 60 字拆成两条，不足 20 字说明只有动作没有结果",
        needs_review=not n,
    )
    # B3
    idioms = facts.idioms
    off["B3"] = BItem(
        "B3", "套话填充", 5 if not idioms else max(0, 5 - 2 * min(len(idioms), 3)), 5,
        ("命中无证据空话：" + "、".join(idioms[:5])) if idioms else "未见无证据空话",
        "删除无证据空话，替换为具体事实",
    )
    # B7
    sm = facts.summary
    present = bool(sm.get("present"))
    elems = [bool(sm.get("identity")), bool(sm.get("scale")), bool(sm.get("direction"))]
    hook = {3: 2, 2: 1}.get(sum(elems), 0)
    missing = [nm for nm, v in zip(("身份", "量级", "方向"), elems) if not v]
    # v3.7.6（待办 3，用户拍板）：存在分 = 3 行内 2 / 超 3 行 1 / 无摘要 0；无摘要时三要素不计
    try:
        n_lines = int(sm.get("lines") or 0)
    except (TypeError, ValueError):
        n_lines = 0
    exist_pts = (2 if n_lines <= 3 else 1) if present else 0
    long_note = "，超过 3 行，建议压到 3 行内" if present and n_lines > 3 else ""
    off["B7"] = BItem(
        "B7", "摘要质量", (exist_pts + hook) if present else 0, 4,
        (f"摘要存在（{n_lines or '?'} 行{long_note}）；首屏三要素命中 {sum(elems)}/3"
         + ("，缺" + "、".join(missing) if missing else "，三要素齐备")) if present else "未检测到摘要区块",
        "摘要压到 3 行内，第一句写清「我是谁 + 做了多少年 + 主攻什么方向」",
        needs_review=True,
    )

    for spec in B_SPEC:
        it = off[spec["code"]]
        it.score = max(0, min(it.score, spec["max"]))
    base.items = [off[s["code"]] for s in B_SPEC]
    base.total = sum(i.score for i in base.items)
    base.judge_mode = "llm_partial" if facts.all_degraded else "llm"
    base.facts = facts      # 供调用方读标题区块等事实（run.py 用它定 A2）
    base.findings = findings
    return base
