#!/usr/bin/env python3
"""render_report.py — 把 7 模块 JSON 渲染成「凯文人才」格式的推荐报告 docx。

用法:
    python3 render_report.py --json report.json --out 推荐报告.docx
    python3 render_report.py < report.json   # 从 stdin 读

格式（严格复刻模板 万华冬-...-20261207.docx）:
    宋体 10.5pt 正文；14pt 加粗深蓝(366091)小标题；16pt 加粗深蓝大标题；「待核实」标红(C00000)。
    基本信息 = 6 行 × 3 列：左两列为 12 项字段，右列纵向合并为「照片」格（右上方贴照片）；
    其下 3 个整行：职称证书 / 求职动机 / 其他。
    个人总结按「一、二、三…」编号；待核实事项、综合匹配度小结接在其后（五、六…动态编号）。
"""
import json
import sys
import argparse
import os
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

HEADING_COLOR = RGBColor(0x36, 0x60, 0x91)   # 366091 深蓝
RED = RGBColor(0xC0, 0x00, 0x00)             # C00000 待核实标红
BODY_SIZE = Pt(10.5)
TITLE_SIZE = Pt(16)
HEAD_SIZE = Pt(14)
FONT = "宋体"

# 模板列宽（twips）→ cm
COL_W = [Cm(5.43), Cm(5.39), Cm(4.33)]
PHOTO_W = Cm(3.8)   # 照片宽（高按比例）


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


def _fill_cell(cell, text, bold=False):
    """写单元格：首段写 label：value，文本里的换行拆成多个段落。"""
    lines = str(text).split("\n")
    _add_text_runs(cell.paragraphs[0], lines[0], bold=bold)
    for line in lines[1:]:
        _add_text_runs(cell.add_paragraph(), line, bold=bold)


def render_basic_info(doc, info):
    """基本信息表。

    info 支持两种形式：
      dict: {"photo": "<图片路径>", "fields": [{"label","value"}×12 或任意个],
             "extra": [{"label","value"}×3]}  —— 模板版式（6行×3列 + 照片格 + 整行）
      list: [{"label","value"}...]                 —— 旧版式（3列平铺，无照片）
    """
    if isinstance(info, list):
        # 旧版式：3 列平铺（向后兼容）
        table = doc.add_table(rows=0, cols=3)
        table.style = "Table Grid"
        short = [it for it in info if len(it.get("value", "")) < 30]
        long = [it for it in info if len(it.get("value", "")) >= 30]
        row = None
        for i, it in enumerate(short):
            if i % 3 == 0:
                row = table.add_row()
            _add_text_runs(row.cells[i % 3].paragraphs[0], f"{it.get('label', '')}：{it.get('value', '')}")
        for it in long:
            row = table.add_row()
            cell = row.cells[0].merge(row.cells[1]).merge(row.cells[2])
            _add_text_runs(cell.paragraphs[0], f"{it.get('label', '')}：{it.get('value', '')}")
        return

    photo = info.get("photo") or ""
    fields = info.get("fields", [])
    extra = info.get("extra", [])

    nrows = max(6, (len(fields) + 1) // 2)
    table = doc.add_table(rows=nrows, cols=3)
    table.style = "Table Grid"
    table.autofit = False
    for r in table.rows:
        for ci, w in enumerate(COL_W):
            r.cells[ci].width = w

    # 左两列：字段，每行 2 个
    for i, it in enumerate(fields):
        r, c = divmod(i, 2)
        cell = table.cell(r, c)
        _fill_cell(cell, f"{it.get('label', '')}：{it.get('value', '')}")

    # 右列：纵向合并 = 照片格
    photo_cell = table.cell(0, 2).merge(table.cell(nrows - 1, 2))
    if photo and os.path.exists(photo):
        p = photo_cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(photo, width=PHOTO_W)
    # 没有照片时留空（贴照片位）

    # 整行：职称证书 / 求职动机 / 其他
    for it in extra:
        row = table.add_row()
        cell = row.cells[0].merge(row.cells[1]).merge(row.cells[2])
        _fill_cell(cell, f"{it.get('label', '')}：{it.get('value', '')}")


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
    render_basic_info(doc, d.get("basic_info", {}))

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

    # 模块 5 个人总结（一、二、三…）—— 待核实事项 / 匹配度小结接续编号（模板版式）
    add_heading(doc, "个人总结")
    k = 0
    for s in d.get("summary", []):
        k += 1
        title = s.get("title", "")
        if not _starts_cn_num(title):
            title = f"{_cn(k)}、{title}"
        add_para(doc, title, bold=True)
        for pt in s.get("points", []):
            add_para(doc, pt)

    # 模块 6 待核实事项
    pending = d.get("pending_verification", [])
    if pending:
        k += 1
        add_para(doc, f"{_cn(k)}、待核实事项", bold=True)
        for pv in pending:
            add_para(doc, pv)

    # 模块 7 匹配度小结
    mc = d.get("match_conclusion", {})
    if mc:
        k += 1
        add_para(doc, f"{_cn(k)}、与本岗位的综合匹配度小结", bold=True)
        add_para(doc, f"1. 匹配：{'；'.join(mc.get('matched', []))}")
        add_para(doc, f"2. 加分：{'；'.join(mc.get('bonus', []))}")
        add_para(doc, f"3. 待确认：{'；'.join(mc.get('pending', []))}")


_CN = "一二三四五六七八九十"


def _cn(i):
    """1→一, 2→二 …（>10 直接返回数字）。"""
    return _CN[i - 1] if 1 <= i <= 10 else str(i)


def _starts_cn_num(text):
    return any(text.startswith(c + "、") for c in _CN)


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