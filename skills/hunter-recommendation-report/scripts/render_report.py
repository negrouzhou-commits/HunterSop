#!/usr/bin/env python3
"""render_report.py — 把 7 模块 JSON 渲染成「凯文人才」格式的推荐报告 docx。

用法:
    python3 render_report.py --json report.json --out 推荐报告.docx
    python3 render_report.py < report.json   # 从 stdin 读

格式（严格复刻模板）:
    宋体 10.5pt 正文；14pt 加粗深蓝(366091)小标题；16pt 加粗深蓝大标题；「待核实」标红(C00000)。
"""
import json
import sys
import argparse
from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

HEADING_COLOR = RGBColor(0x36, 0x60, 0x91)   # 366091 深蓝
RED = RGBColor(0xC0, 0x00, 0x00)             # C00000 待核实标红
BODY_SIZE = Pt(10.5)
TITLE_SIZE = Pt(16)
HEAD_SIZE = Pt(14)
FONT = "宋体"


def _set_run(run, size=BODY_SIZE, bold=False, color=None):
    run.font.name = FONT
    run.font.size = size
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), FONT)


def _add_text_runs(p, text, size=BODY_SIZE, bold=False, color=None):
    """写入文本，把「待核实」子串自动标红。"""
    if not text:
        return
    parts = str(text).split("待核实")
    for i, part in enumerate(parts):
        if part:
            _set_run(p.add_run(part), size, bold, color)
        if i < len(parts) - 1:
            _set_run(p.add_run("待核实"), size, bold, RED)


def add_para(doc, text="", size=BODY_SIZE, bold=False, color=None, align=None):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    _add_text_runs(p, text, size, bold, color)
    return p


def add_heading(doc, text):
    return add_para(doc, text, size=HEAD_SIZE, bold=True, color=HEADING_COLOR)


def render_basic_info(doc, items):
    """基本信息：3 列表格，每格「标签：值」，短字段 3 个一行，长字段整行。"""
    table = doc.add_table(rows=0, cols=3)
    table.style = "Table Grid"
    short = [it for it in items if len(it.get("value", "")) < 30]
    long = [it for it in items if len(it.get("value", "")) >= 30]
    row = None
    for i, it in enumerate(short):
        if i % 3 == 0:
            row = table.add_row()
        p = row.cells[i % 3].paragraphs[0]
        _add_text_runs(p, f"{it.get('label', '')}：{it.get('value', '')}")
    for it in long:
        row = table.add_row()
        cell = row.cells[0].merge(row.cells[1]).merge(row.cells[2])
        _add_text_runs(cell.paragraphs[0], f"{it.get('label', '')}：{it.get('value', '')}")


def render_projects(doc, projects):
    """项目经历：5 列表格。"""
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    headers = ["项目名称", "项目职务", "项目成果", "所在公司", "时间"]
    for i, h in enumerate(headers):
        _add_text_runs(table.rows[0].cells[i].paragraphs[0], h, bold=True)
    for pr in projects:
        row = table.add_row()
        for i, key in enumerate(["name", "role", "result", "company", "time"]):
            _add_text_runs(row.cells[i].paragraphs[0], pr.get(key, ""))


def render(doc, d):
    # 标题
    add_para(doc, "候选人简历报告", size=TITLE_SIZE, bold=True,
             color=HEADING_COLOR, align=WD_ALIGN_PARAGRAPH.CENTER)
    # 头部
    h = d.get("header", {})
    add_para(doc, f"推荐部门/公司：{h.get('company', '')}")
    add_para(doc, f"推荐岗位（岗位全称）：{h.get('position', '')}")
    add_para(doc, f"推荐猎头（猎头简称）：{h.get('headhunter', '')}")

    # 模块 1 基本信息
    add_heading(doc, "基本信息")
    render_basic_info(doc, d.get("basic_info", []))

    # 模块 2 教育经历
    add_heading(doc, "教育经历")
    for e in d.get("education", []):
        add_para(doc, f"{e.get('period', '')}　{e.get('school', '')}　{e.get('major', '')}　｜　{e.get('degree', '')}")

    # 模块 3 主要工作经历汇总 + 工作经历
    add_heading(doc, "主要工作经历汇总")
    for w in d.get("work_summary", []):
        add_para(doc, f"{w.get('period', '')}　　{w.get('company', '')}　　{w.get('title', '')}")
    add_heading(doc, "工作经历")
    for w in d.get("work_experience", []):
        add_para(doc, f"{w.get('period', '')}　{w.get('company', '')}　{w.get('title', '')}", bold=True)
        if w.get("company_intro"):
            add_para(doc, f"公司简介：{w['company_intro']}")
        if w.get("location"):
            add_para(doc, f"工作地点：{w['location']}")
        if w.get("industry_salary"):
            add_para(doc, f"行业与薪资：{w['industry_salary']}")
        if w.get("duties"):
            add_para(doc, "职责业绩：")
            for i, duty in enumerate(w["duties"], 1):
                add_para(doc, f"{_cn(i)}、{duty}")
        if w.get("achievements"):
            add_para(doc, f"主要业绩：{'；'.join(w['achievements'])}")
        if w.get("leave_reason"):
            add_para(doc, f"离职原因：{w['leave_reason']}")

    # 模块 4 项目经历
    add_heading(doc, "项目经历")
    render_projects(doc, d.get("projects", []))

    # 模块 5 个人总结
    add_heading(doc, "个人总结")
    for s in d.get("summary", []):
        add_para(doc, s.get("title", ""), bold=True)
        for pt in s.get("points", []):
            add_para(doc, pt)

    # 模块 6 待核实事项
    add_heading(doc, "待核实事项")
    for pv in d.get("pending_verification", []):
        add_para(doc, pv)

    # 模块 7 匹配度小结
    add_heading(doc, "与本岗位的综合匹配度小结")
    mc = d.get("match_conclusion", {})
    add_para(doc, f"1. 匹配：{'；'.join(mc.get('matched', []))}")
    add_para(doc, f"2. 加分：{'；'.join(mc.get('bonus', []))}")
    add_para(doc, f"3. 待确认：{'；'.join(mc.get('pending', []))}")


_CN = "一二三四五六七八九十"


def _cn(i):
    """1→一, 2→二 …（>10 直接返回数字）。"""
    return _CN[i - 1] if 1 <= i <= 10 else str(i)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="JSON 文件路径（缺省从 stdin 读）")
    ap.add_argument("--out", default="推荐报告.docx")
    args = ap.parse_args()

    if args.json:
        data = json.load(open(args.json, encoding="utf-8"))
    else:
        data = json.load(sys.stdin)

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = BODY_SIZE
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    render(doc, data)
    doc.save(args.out)
    print(f"已生成：{args.out}")


if __name__ == "__main__":
    main()
