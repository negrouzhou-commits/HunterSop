"""B 层事实对象：模型/规则判定出的「是什么」，不含分数。

2026-11-18 第三批（ADR-1 第一步）：事实与评分分开。
`annotate()` 产出 `BFacts`，`score_b()` 是只吃事实的纯函数；
事实可以用 check_facts.py 逐字段快照比较，证明拆分没有改变判定。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LineFacts:
    id: str
    text: str
    role: str
    evidence: str = ""
    has_quant: bool = False      # 仅 role ∈ {achievement, duty} 时有意义
    strength: str = ""           # strong / weak
    outcome: str = ""            # change / duty
    verb: str = ""
    rewrite: str = ""
    typo: tuple | None = None    # (错字, 正字)；疑似错字只提示，不计分
    section: str = ""            # 仅 heading 行：work/project/education/skill/summary/contact/other


@dataclass
class BFacts:
    lines: list[LineFacts]
    idioms: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)   # 标注校验未通过的条目
    conflicts: int = 0                            # 模型角色与规则角色不一致的行数
    votes: int = 1
    degraded_rounds: int = 0
    all_degraded: bool = False
    round_quant: list[int] = field(default_factory=list)
    source: str = "llm"                           # llm / offline

    def rows(self) -> dict[str, LineFacts]:
        """按行号索引，兼容旧调用方的 snap["rows"] 用法。"""
        return {x.id: x for x in self.lines}
