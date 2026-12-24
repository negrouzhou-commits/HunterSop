"""判定项的统一读接口。

A / B / C 三层的判定项字段名历史上不一致（A 层叫 detail / fix，B / C 层叫 evidence / suggestion），
报告层只能到处写 getattr(it, "evidence", "") or getattr(it, "detail", "")。

三个 Item 类的构造签名保持不变（判定代码不动），但都实现本协议：
报告层一律按下面的属性名读，不再 getattr 猜字段。
"""
from __future__ import annotations

from typing import Protocol

PASS_RATIO = 0.7   # 无显式 passed 的项：得分率 ≥70% 视为达标（✕ / · 标记）


class ScoredItem(Protocol):
    code: str
    name: str
    score: int
    max_score: int

    @property
    def evidence(self) -> str: ...        # 判定依据
    @property
    def suggestion(self) -> str: ...      # 整改建议
    @property
    def passed(self) -> bool: ...
    @property
    def before_after(self) -> str: ...    # 改写对照（B1/B2/B4 才有）
    @property
    def needs_review(self) -> bool: ...


def ratio_passed(score: int, max_score: int) -> bool:
    return score >= max_score * PASS_RATIO
