"""D 裁剪版：面试官深挖报告（后置触达模块）。

D-20261109-04 裁决：D 方案非常设 SKU——买家告知「有面试邀约」时才私信推。
本模块只含一个 prompt 链 + 报告模板：模拟业务面试官对每条经历做第二层追问，
标出撑不住追问的 bullet，附补强方向。交付原则（D-02 裁决⑤）：
「任何技巧若对真人面试官无效，就不教」——所以追问必须是可以真实发生在面试里的。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .parser import ParsedResume

SYSTEM_DEEP = (
    "你是互联网公司的业务面试官（社招终面/专业面），以真实面试方式逐条追问候选人简历。"
    "对简历中每条工作经历/项目 bullet，判断：①这条经历在第二层追问下是否撑得住"
    "（追问示例：这个数字怎么统计出来的？你的具体动作是什么？遇到的最大阻碍？为什么是你做？）；"
    "②若撑不住，给出真实面试中大概率会被问到的 1–2 个追问原话，以及补强方向（补数据/补细节/补视角）。"
    '输出严格 JSON 对象 {"items": [...]}，items 每项：'
    '{"bullet": str, "verdict": "solid"|"weak"|"fake_risk", "followup": [str], "fix": str}。'
    "fake_risk 表示该表述在追问下有编造嫌疑（如数字无出处、职责超出职级）。"
    "只输出 JSON。"
)


@dataclass
class DeepDiveItem:
    bullet: str
    verdict: str          # solid / weak / fake_risk
    followups: list[str] = field(default_factory=list)
    fix: str = ""


@dataclass
class DeepDiveResult:
    items: list[DeepDiveItem] = field(default_factory=list)
    mode: str = "llm"

    @property
    def weak_count(self) -> int:
        return sum(1 for i in self.items if i.verdict == "weak")

    @property
    def risk_count(self) -> int:
        return sum(1 for i in self.items if i.verdict == "fake_risk")


OFFLINE_FOLLOWUP_TEMPLATES = [
    "这个结果是怎么统计出来的？口径是什么？",
    "这件事里你个人的具体动作是什么？",
    "过程中最大的阻碍是什么，你怎么解决的？",
    "为什么这个项目由你来做而不是别人？",
]


def run_deep_dive(r: ParsedResume, jd_text: str = "") -> DeepDiveResult:
    """后置触达：买家拿到面试邀约后私信推送。有 LLM 则逐条真实追问，无则模板追问。"""
    # v3.5：与 B 层共用同一份成果条目分母，后置触达不拿证书/学历/公司信息做追问对象。
    # 深挖不参与出分，但「给 PMP 生成面试官追问」和「给 PMP 打无量化」是同一个病。
    from .layer_b import work_bullets
    bullets = work_bullets(r)
    result = DeepDiveResult()

    # v3.7.12：统一走主网关 llm_client（旧实现直连 LLM_API_BASE，本机未配、一直静默走模板）
    from . import llm_client
    if llm_client.is_enabled():
        try:
            prompt = SYSTEM_DEEP + "\n\n简历全文：\n" + r.full_text[:6000]
            if jd_text:
                prompt += "\n\n目标岗位 JD：\n" + jd_text[:2000]
            out = llm_client.chat_json(
                "你是资深面试官。只输出 JSON，不要解释。", prompt, max_tokens=12000,
                check=lambda o: isinstance(o.get("items"), list) and bool(o["items"]),
            )
            for it in out["items"]:
                if not isinstance(it, dict):
                    continue
                result.items.append(DeepDiveItem(
                    bullet=str(it.get("bullet", ""))[:80],
                    verdict=str(it.get("verdict", "weak")),
                    followups=list(it.get("followup", []) or [])[:2],
                    fix=str(it.get("fix", "")),
                ))
            if result.items:
                result.mode = "llm"
                return result
        except llm_client.LLMError:
            pass

    # 离线兜底：过滤标题/短行/基本信息行，按 bullet 特征给模板追问（仅调试用）
    skip_pat = re.compile(r"(教育背景|技能[：:]|基本信息|联系方式|^\d{4}|工作经历|项目经历)")
    cand = [b for b in bullets if len(b) >= 14 and not skip_pat.search(b[:12])]
    for b in cand[:10]:
        has_number = re.search(r"\d", b)
        verdict = "solid" if has_number else ("weak" if len(b) > 18 else "fake_risk")
        result.items.append(DeepDiveItem(
            bullet=b[:80],
            verdict=verdict,
            followups=OFFLINE_FOLLOWUP_TEMPLATES[:2],
            fix="" if has_number else "补数字口径与你的具体动作细节",
        ))
        result.mode = "offline_heuristic"
    return result


def render_deep_dive_report(res: DeepDiveResult) -> str:
    lines = [
        "# 面试官深挖报告（后置触达交付物）",
        "",
        "> 触发条件：买家告知已获面试邀约。这是真实业务面试官视角的第二层追问预演。",
        "> 原则：以下每条追问都可能真实出现在面试里——准备好了它们，就是准备好了面试。",
        "",
        f"**结论概览**：{len(res.items)} 条经历中，",
        f"撑得住追问 {len(res.items) - res.weak_count - res.risk_count} 条，",
        f"需补强 {res.weak_count} 条，⚠️ 编造风险 {res.risk_count} 条。",
        "",
    ]
    for i, it in enumerate(res.items, 1):
        icon = {"solid": "✅", "weak": "⚠️", "fake_risk": "❌"}.get(it.verdict, "⚠️")
        lines.append(f"### {i}. {icon} {it.bullet}")
        for q in it.followups:
            lines.append(f"- 面试官会问：「{q}」")
        if it.fix:
            lines.append(f"- 补强方向：{it.fix}")
        lines.append("")
    return "\n".join(lines)
