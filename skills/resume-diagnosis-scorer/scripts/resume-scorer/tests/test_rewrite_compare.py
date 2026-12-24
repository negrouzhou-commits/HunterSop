"""复测对比脚本的构造用例（2026-11-20）。

只测纯函数：数字来源分类、中文数字定位、逐项差异。不调 LLM、不读真实语料，
所以可以和分值契约一起秒级跑完（check_contract.py 会连带执行本文件）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rewrite_compare as RC


def test_facts_confirm_number():
    # 改写后新增 120，买家事实文件里有 120 → 归「已确认」，不列待确认
    allowed, need = RC.diff_numbers(
        "2026 年处理 120 单，零逾期。",
        "2026 年处理 80 单，确保不逾期。",
        "买家确认：年均处理 120 单",
    )
    assert allowed == [120.0], allowed
    assert need == [], need


def test_invented_number_is_flagged():
    allowed, need = RC.diff_numbers("转化率提升 35%，月均 120 单", "负责转化率优化，月均 80 单", "")
    assert allowed == []
    assert need == [35.0, 120.0], need


def test_zero_with_negation_is_not_invented():
    # 原文有否定语境（「不逾期」），改写「零逾期」是同义复述，不判编造
    _allowed, need = RC.diff_numbers("零逾期交付", "确保不逾期交付", "")
    assert need == [], need


def test_zero_without_negation_is_invented():
    # 原文没写否定，改写凭空写「零差错」→ 按编造处理
    _allowed, need = RC.diff_numbers("零差错交付", "负责交付工作", "")
    assert need == [0.0], need


def test_fmt_num_is_readable():
    assert RC.fmt_num(2000000.0) == "2,000,000"
    assert RC.fmt_num(35.0) == "35"
    assert RC.fmt_num(1.5) == "1.5"


def test_line_of_finds_chinese_numeral():
    text = "工作经历\n月均处理三十单\n负责对接客户"
    assert "月均处理三十单" in RC.line_of(text, 30.0), RC.line_of(text, 30.0)


def test_changed_items_only_reports_changes():
    class It:
        def __init__(self, code, name, score, max_score):
            self.code, self.name, self.score, self.max_score = code, name, score, max_score

    class Ax:
        def __init__(self, items):
            self.items = items

    class V:
        def __init__(self, axes):
            self.axes = axes

    v0 = V([Ax([It("B1", "成果量化", 2, 8), It("B5", "条目长度", 3, 3)])])
    v1 = V([Ax([It("B1", "成果量化", 6, 8), It("B5", "条目长度", 3, 3)])])
    assert RC.changed_items(v0, v1) == [("B1", "成果量化", 2, 6, 8)]
