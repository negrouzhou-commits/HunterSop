"""改写工作台的构造用例（2026-11-23，M2.5 第 2 段）。

覆盖：回执解析、回执→待改写行（动词白名单/不改/未回执）、对照表渲染（预填只换动词）、
数字闸门（原句/买家事实之外的数字）、弱动词→强动词但无事实的升级提示。
不调 LLM、不读真实语料。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rewrite_workbench as RW


def _item(sid="S01", kind="fact", text="创建了交叉培训计划，确保前台员工胜任所有岗位。",
          problems=None, direction="补一句规模或效率", candidates=None, verb="", why=""):
    return {"sid": sid, "line_id": "L7", "kind": kind, "text": text,
            "problems": problems or ["无量化"],
            "direction": direction, "candidates": candidates or [], "verb": verb,
            "why": why, "block": "餐厅经理 | 某餐厅 | 2013–2016"}


def test_parse_receipt_reads_batch_and_rows():
    batch, rows = RW.parse_receipt(
        "Q20261123-5dcf\nS01|改|带 8 人团队，年度合同额 200 万\nS02|不改|\nS03|改|verb=压缩\n")
    assert batch == "Q20261123-5dcf"
    assert rows["S01"]["payload"].startswith("带 8 人团队")
    assert rows["S02"]["decision"] == "不改"
    assert rows["S03"]["payload"] == "verb=压缩"


def test_receipt_matches_by_content_hash_not_date():
    assert RW.receipt_matches("Q20261123-5dcf", "Q20261124-5dcf") == (True, True)
    assert RW.receipt_matches("Q20261124-5dcf", "Q20261124-5dcf") == (True, False)
    assert RW.receipt_matches("Q20261123-XXXX", "Q20261124-5dcf") == (False, False)


def test_parse_receipt_rejects_bad_lines():
    for bad in ("", "Q1\nS01|也许|", "Q1\n乱行"):
        try:
            RW.parse_receipt(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"应拒绝：{bad!r}")


def test_build_items_keeps_valid_verb_and_prefills_sentence():
    text = "通过控制加班、提高运营效率和减少浪费，将成本减少 7%。"
    item = _item("S03", "verb", text, problems=["弱动词「控制」"],
                 candidates=["压缩", "削减"], verb="控制")
    todo, skipped = RW.build_items([item], {"S03": {"decision": "改", "payload": "verb=压缩"}})
    assert len(todo) == 1 and not skipped
    assert todo[0]["rewritten"] == "通过压缩加班、提高运营效率和减少浪费，将成本减少 7%。"
    assert "控制→压缩" in todo[0]["direction"]


def test_build_items_drops_verb_not_in_candidates_and_unanswered():
    item = _item("S03", "verb", "通过控制加班，将成本减少 7%。", problems=["弱动词「控制」"],
                 candidates=["压缩"], verb="控制")
    todo, skipped = RW.build_items([item], {"S03": {"decision": "改", "payload": "verb=压降"}})
    assert not todo and skipped[0]["reason"].startswith("回执动词")
    todo2, skipped2 = RW.build_items([item], {})
    assert not todo2 and skipped2[0]["reason"] == "未回执"


def test_build_items_fact_keeps_payload_and_leaves_sentence_empty():
    item = _item("S01", "fact")
    todo, _skipped = RW.build_items([item], {"S01": {"decision": "改", "payload": "排班效率提升 20%"}})
    assert todo[0]["rewritten"] == ""
    assert todo[0]["fact"] == "排班效率提升 20%"
    _, skipped2 = RW.build_items([item], {"S01": {"decision": "不改", "payload": ""}})
    assert skipped2[0]["reason"] == "买家选择不改"


def test_render_md_contains_rows_and_escapes_pipes():
    item = _item("S03", "verb", "通过控制加班，将成本减少 7%。", problems=["弱动词「控制」"],
                 candidates=["压缩"], verb="控制", why="结果「减少 7%」与「控制加班」因果最弱")
    todo, skipped = RW.build_items([item], {"S03": {"decision": "改", "payload": "verb=压缩"}})
    skipped.append({**_item("S02", "fact"), "reason": "买家选择不改"})
    md = RW.render_md("测试简历", "Q20261123-5dcf", todo, skipped)
    assert "通过压缩加班" in md and "为什么是这个词" in md
    assert "| 买家选择不改 |" in md
    assert "未进入改写" in md
    assert md.count("| 编号 | 行号 | 类型 |") == 1
    assert "| S03 | L7 |" in md


def test_check_table_flags_invented_numbers():
    orig = "创建了交叉培训计划，确保前台员工胜任所有岗位。"
    md = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
          "|---|---|---|---|---|---|---|---|\n"
          f"| S01 | 补事实 | 某餐厅 | {orig} | 无量化 | 补结果 | | 带 8 人团队，覆盖 30 个岗位 |\n")
    issues = RW.check_table(md)
    assert any("之外的数字" in m for _, m in issues), issues


def test_check_table_accepts_numbers_from_buyer_fact():
    orig = "创建了交叉培训计划，确保前台员工胜任所有岗位。"
    md = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
          "|---|---|---|---|---|---|---|---|\n"
          f"| S01 | 补事实 | 某餐厅 | {orig} | 无量化 | 补结果 | 带 8 人团队 | 创建交叉培训计划，让 8 名员工胜任所有岗位 |\n")
    assert RW.check_table(md) == []


def test_check_table_flags_verb_upgrade_without_fact():
    orig = "协助策划门店促销活动。"
    md = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
          "|---|---|---|---|---|---|---|---|\n"
          f"| S02 | 补事实 | 某餐厅 | {orig} | 弱动词「协助」 | 换主动词 | | 主导策划门店促销活动 |\n")
    issues = RW.check_table(md)
    assert any("越权" in m for _, m in issues), issues


def test_check_table_enforces_b5_length():
    orig = "创建了交叉培训计划，确保前台员工胜任所有岗位。"
    long_ = "创建交叉培训计划，" + "覆盖前台员工客户服务、餐饮知识、销售技能与健康安全标准，" * 2 + "达标"
    short = "创建培训计划。"
    for rw, expect in ((long_, "超过"), (short, "不足")):
        md = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
              "|---|---|---|---|---|---|---|---|\n"
              f"| S01 | 补事实 | 某餐厅 | {orig} | 无量化 | 补结果 | | {rw} |\n")
        issues = RW.check_table(md)
        assert any(expect in m for _, m in issues), (rw, issues)


def test_check_table_flags_unfilled_sentence():
    orig = "创建了交叉培训计划，确保前台员工胜任所有岗位。"
    md = ("| 编号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |\n"
          "|---|---|---|---|---|---|---|---|\n"
          f"| S01 | 补事实 | 某餐厅 | {orig} | 无量化 | 补结果 | 5 个岗位 | |\n")
    issues = RW.check_table(md)
    assert issues and "未填写" in issues[0][1]
