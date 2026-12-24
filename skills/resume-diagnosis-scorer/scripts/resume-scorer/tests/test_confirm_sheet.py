"""确认单生成器的构造用例（2026-11-20，方案 A）。

覆盖：候选提取（问题合并/去重/排序/限量/资历句排除）、方向不夹带编造数字、
单文件 HTML 的闭合与数据嵌入。不调 LLM、不读真实语料。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import confirm_sheet as CS
from scorer.facts import BFacts, LineFacts


def _line(text, role="duty", **kw):
    return LineFacts(id=str(kw.pop("id", 1)), text=text, role=role, **kw)


def _verdict(b1=0, b4=5, b5=3):
    def it(code, score, max_score):
        return SimpleNamespace(code=code, score=score, max_score=max_score)
    axes = [SimpleNamespace(items=[it("B1", b1, 10), it("B4", b4, 10), it("B5", b5, 3)])]
    return SimpleNamespace(axes=axes)


def test_candidates_merge_problems_and_skip_clean_lines():
    facts = BFacts(lines=[
        _line("负责门店日常运营管理，确保每日正常运转。", outcome="duty", has_quant=False, verb="负责"),
        _line("将门店月营业额从 80 万提升到 105 万。", role="achievement", outcome="change", has_quant=True),
    ])
    rows = CS.candidate_rows(facts, _verdict())
    assert len(rows) == 1, rows
    assert rows[0]["problems"] == ["无量化", "职责未成果"], rows[0]["problems"]
    assert rows[0]["codes"] == ["B1", "B4"]
    assert rows[0]["sid"] == "S01"


def test_candidates_dedupe_same_sentence():
    text = "负责门店日常运营管理，确保每日正常运转。"
    facts = BFacts(lines=[_line(text, id=1), _line(text, id=2)])
    assert len(CS.candidate_rows(facts, _verdict())) == 1


def test_seniority_only_is_excluded():
    facts = BFacts(lines=[_line("资深餐厅经理，10 年连锁餐饮管理经验。")])
    assert CS.candidate_rows(facts, _verdict()) == []


def test_weak_verb_and_long_sentence():
    facts = BFacts(lines=[
        _line("协助策划活动并执行，确保现场物料按时到位。", outcome="duty", has_quant=False,
              strength="weak", verb="协助"),
        _line("负责区域内所有门店的日常运营、人员排班、库存盘点与供应商对接工作，"
              "并协调总部各部门完成季度促销活动的落地执行，同时承担新店开业的培训与验收。"),
    ])
    rows = CS.candidate_rows(facts, _verdict())
    assert rows[0]["problems"][0].startswith("弱动词"), rows[0]["problems"]
    assert "超长" in rows[1]["problems"], rows[1]["problems"]


def test_limit_and_roi_order():
    facts = BFacts(lines=[
        _line("负责门店日常运营管理，确保每日正常运转。"),
        _line("负责区域内所有门店的日常运营、人员排班、库存盘点与供应商对接工作，并协调总部各部门完成季度促销活动的落地执行。"),
    ])
    rows = CS.candidate_rows(facts, _verdict(), limit=1)
    assert len(rows) == 1
    assert "无量化" in rows[0]["problems"]      # B1 回报高于 B5，先列


def test_result_words_are_not_action_verbs():
    assert CS.is_action_verb("控制")
    assert CS.is_action_verb("培训")
    assert not CS.is_action_verb("增加")
    assert not CS.is_action_verb("提升")


def test_row_kind_splits_fact_verb_and_drop():
    fact = {"problems": ["无量化"], "verb": ""}
    verb = {"problems": ["弱动词「负责」"], "verb": "负责", "text": "负责门店日常运营管理。"}
    context_verb = {"problems": ["弱动词「控制」"], "verb": "控制",
                    "text": "通过控制加班，将成本减少 7%。"}
    result_word = {"problems": ["弱动词「增加」"], "verb": "增加",
                   "text": "通过促销来增加顾客，使顾客增加了 19%。"}
    long_only = {"problems": ["超长"], "verb": ""}
    assert CS.row_kind(fact) == "fact"
    assert CS.row_kind(verb) == "verb"
    assert CS.row_kind(context_verb) == "drop"      # A-lite：语境词不出卡
    assert CS.row_kind(result_word) == "drop"
    assert CS.row_kind(long_only) == "drop"


def test_verb_card_requires_leading_duty_verb():
    assert CS.verb_card_eligible({"verb": "负责", "text": "负责门店日常运营管理。"})
    assert CS.verb_card_eligible({"verb": "协助", "text": "协助策划门店促销活动。"})
    assert not CS.verb_card_eligible({"verb": "控制", "text": "通过控制加班，将成本减少 7%。"})
    assert not CS.verb_card_eligible({"verb": "培训", "text": "通过培训前台员工的追加销售技巧。"})
    assert not CS.verb_card_eligible({"verb": "负责", "text": "通过负责区域运营。"})  # 非句首


def test_verb_candidates_are_single_verbs_and_keep_numbers():
    text = "通过控制加班、提高运营效率和减少浪费，将成本减少 7%。"
    good = CS.clean_verb_candidates([
        {"verb": "压缩", "sentence": "通过压缩加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "管控", "sentence": "通过管控加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "控制", "sentence": "通过控制加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "设计并实施", "sentence": "通过设计并实施加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "提高2%", "sentence": "通过提高2%加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "1", "sentence": "通过1加班、提高运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "压降", "sentence": "通过压降加班、优化运营效率和减少浪费，将成本减少 7%。"},
        {"verb": "减少", "sentence": "通过减少加班、提高运营效率和减少浪费，将成本减少 7%。"},
        "压降",
    ], "控制", text)
    assert good == ["压缩", "管控"], good
    assert CS.clean_verb_candidates([], "控制", text) == []


def test_verb_candidate_sentence_tolerates_whitespace_only():
    text = "通过控制加班，将成本减少 7%。"
    sent = "通过 压缩加班，将成本减少7%。"          # 空白差异不算改动
    assert CS.clean_verb_candidates([{"verb": "压缩", "sentence": sent}], "控制", text) == ["压缩"]


def test_why_rejects_invented_numbers_and_long_text():
    text = "通过控制加班、提高运营效率和减少浪费，将成本减少 7%。"
    assert CS.clean_why("结果「减少 7%」与「控制加班」因果最弱", text) == "结果「减少 7%」与「控制加班」因果最弱"
    assert CS.clean_why("成本降了 15%", text) == ""            # 原句没有 15%
    assert CS.clean_why("结果最弱在控制加班，值得优先改写，" + "很" * 30, text) == ""
    assert CS.clean_why("", text) == ""


def test_select_cards_facts_first_and_drop_without_candidates():
    rows = [
        {"sid": "S01", "line_id": "L7", "text": "负责门店日常运营与人员排班。",
         "verb": "负责", "problems": ["弱动词「负责」"], "direction": "", "numbers": []},
        {"sid": "S02", "line_id": "L11", "text": "通过促销来增加顾客，使顾客增加了 19%。",
         "verb": "增加", "problems": ["弱动词「增加」"], "direction": "", "numbers": ["19"]},
        {"sid": "S03", "line_id": "L6", "text": "负责门店运营。",
         "verb": "", "problems": ["无量化"], "direction": "补一句结果", "numbers": []},
    ]
    items = CS.select_cards(rows, {"L7": {"verbs": ["牵头", "统筹"], "why": "结果最弱在「负责」"}})
    assert [x["kind"] for x in items] == ["fact", "verb"], items
    assert [x["sid"] for x in items] == ["S01", "S02"]
    assert items[1]["candidates"] == ["牵头", "统筹"]
    assert items[1]["verb"] == "负责"
    assert items[1]["why"] == "结果最弱在「负责」"
    assert CS.select_cards(rows, {"L7": {"verbs": [], "why": "x"}})[0]["kind"] == "fact"


def test_direction_never_carries_invented_numbers():
    original = "负责门店日常运营管理。"
    assert CS.safe_direction("将月营业额提升到 105 万", original) == ""
    assert CS.safe_direction("用主动动词开头，补充门店规模", original) != ""
    assert CS.safe_direction("负责 30 人门店的日常运营", "带 30 人门店做运营") != ""


def test_company_head_heuristic():
    assert CS.looks_like_company_head("餐厅经理 | 康托索烧烤酒吧 | 2016 年 9 月至今", "contact")
    assert CS.looks_like_company_head("产品经理 · 某某科技 · 2020 年 3 月", "work")
    assert not CS.looks_like_company_head("通过控制加班，将成本减少 7%。", "work")
    assert CS.looks_like_company_head("某某公司", "company")


def test_date_line_detection():
    assert CS.is_date_line("2011 至今")
    assert CS.is_date_line("2016 年 9 月至今")
    assert CS.is_date_line("2013 年 6 月 – 2016 年 8 月")
    assert not CS.is_date_line("2016 年完成 3 个项目")
    assert not CS.is_date_line("通过控制加班，将成本减少 7%。")


def test_split_company_head_is_merged():
    source = [
        {"id": "L1", "text": "规章事务经理", "kind": "work"},
        {"id": "L2", "text": "contoso pharmaceuticals & cosmetics, metropolis", "kind": "work"},
        {"id": "L3", "text": "2011 至今", "kind": "work"},
        {"id": "L4", "text": "合同复查和协商，提出合规建议。", "kind": "work"},
    ]
    items = [{"line_id": "L4"}]
    CS.attach_context(items, source)
    assert items[0]["block"] == "规章事务经理 · contoso pharmaceuticals & cosmetics, metropolis · 2011 至今", items[0]
    assert items[0]["prev"] == "", "日期行已在出处里，不再重复为前后文"
    assert items[0]["next"] == ""


def test_attach_context_block_prev_next():
    source = [
        {"id": "L1", "text": "谢媛", "kind": "work"},
        {"id": "L2", "text": "餐厅经理 | 康托索烧烤酒吧 | 2016 年 9 月至今", "kind": "contact"},
        {"id": "L3", "text": "负责门店日常运营管理。", "kind": "work"},
        {"id": "L4", "text": "通过控制加班，将成本减少 7%。", "kind": "work"},
        {"id": "L5", "text": "教育背景", "kind": "heading"},
        {"id": "L6", "text": "产品经理 | 下一家公司 | 2020 年 3 月", "kind": "work"},
    ]
    items = [{"line_id": "L3"}, {"line_id": "L4"}, {"line_id": "L6"}]
    CS.attach_context(items, source)
    assert items[0]["block"].startswith("餐厅经理"), items[0]
    assert items[0]["prev"] == "", "prev 与出处同一行时不重复"
    assert items[0]["next"].startswith("通过控制"), items[0]
    assert items[1]["prev"].startswith("负责门店"), items[1]
    assert items[1]["next"] == "", "下一行是标题时不给前后文"
    assert items[2]["next"] == "" and items[2]["block"] == ""


def test_render_html_is_single_file_and_closes_tags():
    data = {"batch": "Q20261120-ABCD", "generated": "2026-11-20 16:00",
            "items": [{"sid": "S01", "line_id": "L6", "text": "恶意 </script><b>x</b>",
                       "problems": ["无量化"], "codes": ["B1"], "direction": "", "numbers": [],
                       "block": "", "prev": "", "next": ""}],
            "source": [{"id": "L6", "text": "恶意 </script><b>x</b>", "kind": "work"}]}
    html = CS.render_html("简历改写确认单", data)
    for tag in ("<html", "</html>", "<body", "</body>", "<script", "</script>"):
        assert tag in html, tag
    assert html.count("</script>") == 1, "简历正文里的 </script> 必须被转义"
    assert "__DATA__" not in html
    assert "Q20261120-ABCD" in html


def test_batch_id_is_deterministic_and_date_stamped():
    a = CS.batch_id("简历正文", datetime(2026, 11, 20, 10, 0))
    b = CS.batch_id("简历正文", datetime(2026, 11, 20, 18, 0))
    assert a == b
    assert a.startswith("Q20261120-") and len(a) == len("Q20261120-") + 4
    assert CS.batch_id("另一份", datetime(2026, 11, 20, 10, 0)) != a
