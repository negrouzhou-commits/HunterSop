"""区块标签层（P0）的构造用例：标题词表、子标签、作用域传播、无标题兜底。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scorer import blocks as BK


def _line(i, text, rule="work"):
    return {"id": f"L{i}", "text": text, "rule": rule}


def test_date_line_excludes_title_plus_date():
    assert BK.is_date_line("2020-09 至 2020-11")
    assert BK.is_date_line("2021.05-至今 (2年2个月)")
    assert not BK.is_date_line("副总裁 2018-03 至 2020-02"), "职位+日期不是纯日期行"


def test_heading_words_and_sublabels():
    assert BK.heading_block("基本信息") == BK.BASIC
    assert BK.heading_block("｜ 工作经历") == BK.WORK
    assert BK.heading_block("项目经历 /Experience") == BK.PROJECT
    assert BK.heading_block("工作内容：") is None
    assert BK.heading_block("职责业绩：") is None
    assert BK.heading_block("项目业绩：") is None
    assert BK.heading_block("海关AEO高级认证") is None


def test_pre_heading_inference():
    assert BK.infer_pre_block("⻩勇") == BK.BASIC
    assert BK.infer_pre_block("男") == BK.BASIC
    assert BK.infer_pre_block("求职意向：市场二部部门经理 居住地：广东 深圳") == BK.INTENT
    assert BK.infer_pre_block("手机 13800138000 邮箱 a@b.com") == BK.CONTACT
    assert BK.infer_pre_block("声明：该人选信息仅供公司招聘使用") == BK.PLATFORM


def test_propagation_and_sublabel_stay_in_block():
    lines = [
        _line(1, "⻩勇", "work"), _line(2, "男", "work"),
        _line(3, "求职意向：市场二部部门经理", "contact"),
        _line(4, "手机 13800138000 邮箱 a@b.com", "contact"),
        _line(5, "基本信息", "heading"), _line(6, "生日 1990-06-05 民族 汉族", "work"),
        _line(7, "自我评价", "heading"), _line(8, "本人工作认真主动……", "work"),
        _line(9, "教育背景", "heading"),
        _line(10, "湖南交通工程学院 2009-09 至 2012-06", "contact"),
        _line(11, "专科", "education"),
        _line(12, "工作经历", "heading"),
        _line(13, "深圳明心创业投资有限公司", "company"),
        _line(14, "副总裁 2018-03 至 2020-02", "contact"),
        _line(15, "工作内容：", "heading"),
        _line(16, "1、围绕企业投融资需求提供服务；", "work"),
    ]
    rows = {r.id: r for r in BK.annotate(lines)}
    assert [rows[f"L{i}"].block for i in range(1, 5)] == [BK.BASIC, BK.BASIC, BK.INTENT, BK.CONTACT]
    assert rows["L6"].block == BK.BASIC
    assert rows["L8"].block == BK.SUMMARY
    assert [rows[f"L{i}"].block for i in (9, 10, 11)] == [BK.EDUCATION] * 3
    assert rows["L14"].block == BK.WORK and not rows["L14"].date, "职位+日期不算纯日期"
    assert rows["L15"].block == BK.WORK and rows["L15"].sublabel and not rows["L15"].heading


def test_project_block_keeps_fields_and_names():
    lines = [
        _line(1, "项目经历", "heading"),
        _line(2, "海关AEO高级认证", "heading"),
        _line(3, "2017.10-2018.03 (5个月)", "contact"),
        _line(4, "项目业绩：", "heading"),
        _line(5, "顺利通过拱北海关审核", "work"),
        _line(6, "｜ 教育经历", "heading"),
    ]
    rows = {r.id: r for r in BK.annotate(lines)}
    assert rows["L2"].block == BK.PROJECT and not rows["L2"].heading, "项目名不切块"
    assert rows["L3"].block == BK.PROJECT and rows["L3"].date
    assert rows["L4"].block == BK.PROJECT and rows["L4"].sublabel and not rows["L4"].heading
    assert rows["L6"].block == BK.EDUCATION


def test_no_headings_falls_back_to_llm_roles():
    lines = [_line(1, "某公司", "work"), _line(2, "做过一些事", "work"),
             _line(3, "某大学 本科", "education")]
    roles = {"L1": "company", "L2": "duty", "L3": "education"}
    rows = {r.id: r for r in BK.annotate(lines, roles)}
    assert rows["L1"].block == BK.WORK
    assert rows["L2"].block == BK.WORK
    assert rows["L3"].block == BK.EDUCATION


def test_normalize_meta_roles_for_sublabels_and_project_heads():
    from scorer.layer_b_lines import normalize_meta_roles
    lines = [
        _line(1, "项目经历", "heading"),
        _line(2, "华秋电子", "work"),
        _line(3, "项目业绩：", "heading"),
        _line(4, "促成项目与银行合作", "work"),
        _line(5, "工作经历", "heading"),
        _line(6, "副总经理", "work"),
    ]
    rows = {
        "L1": {"text": "项目经历", "role": "heading"},
        "L2": {"text": "华秋电子", "role": "company"},
        "L3": {"text": "项目业绩：", "role": "heading"},
        "L4": {"text": "促成项目与银行合作", "role": "achievement"},
        "L5": {"text": "工作经历", "role": "heading"},
        "L6": {"text": "副总经理", "role": "company"},
    }
    normalize_meta_roles(rows, lines)
    assert rows["L1"]["role"] == "heading", "项目经历标题本身仍是 heading"
    assert rows["L2"]["role"] == "other", "项目块内的项目名/公司头归 other"
    assert rows["L3"]["role"] == "other", "子标签不是区块标题"
    assert rows["L4"]["role"] == "achievement", "项目成果不动"
    assert rows["L6"]["role"] == "company", "工作块里的职位头不动"


def test_fix_date_roles_corrects_company_to_other():
    from scorer.layer_b_lines import fix_date_roles
    rows = {
        "L38": {"text": "2020-09 至 2020-11", "role": "company"},
        "L14": {"text": "2014-05 至 2018-02", "role": "company"},
        "L140": {"text": "2006.09-2010.07", "role": "education"},
        "L7": {"text": "通过 2018 年的流程改造将成本减少 7%。", "role": "achievement"},
        "L19": {"text": "深圳市俊华祥投资担保有限公司", "role": "company"},
        "L3": {"text": "出生年月：1986/3/12", "role": "personal"},
    }
    fix_date_roles(rows)
    assert rows["L38"]["role"] == "other"
    assert rows["L14"]["role"] == "other"
    assert rows["L140"]["role"] == "education", "教育块日期保留 education"
    assert rows["L7"]["role"] == "achievement", "含日期但仍是成果句，不改"
    assert rows["L19"]["role"] == "company", "非日期公司头不改"
    assert rows["L3"]["role"] == "personal", "出生日期属于基本信息，不改"
