#!/usr/bin/env python3
"""render_report.py — 把 7 模块 JSON 渲染成「凯文人才」格式的推荐报告 docx。

用法:
    python3 render_report.py --json report.json --out 推荐报告.docx
    python3 render_report.py < report.json   # 从 stdin 读

格式（严格复刻模板）:
    宋体 10.5pt 正文；14pt 加粗深蓝(366091)小标题；16pt 加粗深蓝大标题；「待核实」标红(C00000)。
"""
import argparse
import json
import sys

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

HEADING_COLOR = RGBColor(0x36, 0x60, 0x91)   # 366091 深蓝（标题体系）
WHITE = RGBColor(0xFF, 0xFF, 0xFF)           # 表头白字
RED = RGBColor(0xC0, 0x00, 0x00)             # C00000 待核实标红
TBL_LINE = "1F5C4D"                          # 数据表框线深绿（样式 F 金融绿）
TBL_HEADER_FILL = "1F5C4D"                   # 表头底纹深绿
TBL_ZEBRA = "E8F1ED"                         # 斑马纹浅绿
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


def _add_text_runs(p, text, size=BODY_SIZE, bold=False, color=None, enable_red=True):
    """写入文本；支持 '\\n' 换行（渲染为 w:br，对齐模板多行字段）；
    enable_red 时把「待核实」子串自动标红（标题等场景关闭）。"""
    if not text:
        return
    lines = str(text).split("\n")
    for li, line in enumerate(lines):
        if li > 0:  # 行间插入软换行
            br = p.add_run()
            _set_run(br, size, bold, color)
            br.add_break()
        if line == "":
            continue
        parts = line.split("待核实") if enable_red else [line]
        for i, part in enumerate(parts):
            if part:
                _set_run(p.add_run(part), size, bold, color)
            if enable_red and i < len(parts) - 1:
                _set_run(p.add_run("待核实"), size, bold, RED)


def add_para(doc, text="", size=BODY_SIZE, bold=False, color=None, align=None,
             enable_red=True):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    _add_text_runs(p, text, size, bold, color, enable_red=enable_red)
    return p


def add_label_para(doc, label, value, value_bold=False):
    """标签加粗 + 正文常规（对齐模板：公司简介/主要业绩/离职原因）。"""
    p = doc.add_paragraph()
    _add_text_runs(p, label, bold=True)
    if value:
        _add_text_runs(p, value, bold=value_bold)
    return p


def _join_cn(items):
    """列表拼接为「；」分隔的单行，去掉条目尾部已有的「；/;」防双分号。"""
    return "；".join(str(x).rstrip("；;") for x in items if str(x).strip())


def add_heading(doc, text):
    return add_para(doc, text, size=HEAD_SIZE, bold=True, color=HEADING_COLOR)


def render_basic_info(doc, items):
    """基本信息：3 列表格，保持原始顺序；短字段 2 个一行，
    第三列跨所有短字段行纵向合并为照片位（对齐模板）；
    长字段（≥30 字符）或固定字段（职称证书/求职动机/其他）整行合并。"""
    FORCE_FULL = {"职称证书", "求职动机", "其他"}
    table = doc.add_table(rows=0, cols=3)
    table.style = "Table Grid"
    open_row = None      # 已写入左格、等待右格的行
    pair_rows = []       # 短字段行（第三列合并成照片位）

    def _write(cell, it):
        label = it.get("label", "")
        value = it.get("value", "")
        if "\n" in value:
            # 总-分结构（对齐模板「其他」字段）：标签独占一行，
            # 首行为总定位句（加粗），其余行为分条明细。
            _add_text_runs(cell.paragraphs[0], f"{label}：")
            p = cell.add_paragraph()
            lines = value.split("\n")
            _add_text_runs(p, lines[0], bold=True)
            for line in lines[1:]:
                br = p.add_run()
                _set_run(br)
                br.add_break()
                _add_text_runs(p, line)
        else:
            _add_text_runs(cell.paragraphs[0], f"{label}：{value}")

    def _full_row(it):
        row = table.add_row()
        _write(row.cells[0].merge(row.cells[1]).merge(row.cells[2]), it)

    for it in items:
        is_full = (it.get("label", "") in FORCE_FULL
                   or len(it.get("value", "")) >= 30)
        if is_full:
            _full_row(it)
        elif open_row is not None:
            _write(open_row.cells[1], it)
            open_row = None
        else:
            open_row = table.add_row()
            pair_rows.append(open_row)
            _write(open_row.cells[0], it)

    # 第三列跨短字段行纵向合并 → 照片位（贴候选人照片）
    if len(pair_rows) >= 2:
        photo = pair_rows[0].cells[2]
        for r in pair_rows[1:]:
            photo = photo.merge(r.cells[2])
        photo.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def _grid_table(doc, headers):
    """数据表格（样式 F 金融绿）：深绿(1F5C4D)实底表头 + 白色加粗表头字。"""
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for i, h in enumerate(headers):
        _add_text_runs(table.rows[0].cells[i].paragraphs[0], h,
                       bold=True, color=WHITE, enable_red=False)
    return table


def _style_data_table(table, widths=None):
    """表格美化（样式 F 金融绿）：深绿实底表头白字 + 无框线（仅上下深绿线）
    + 隔行浅绿斑马纹(E8F1ED) + 列宽 + 垂直居中 + 表头跨页重复 + 行禁拆。"""
    tbl_pr = table._tbl.tblPr
    tbl_pr.append(parse_xml(
        '<w:tblBorders {}>'
        '<w:top w:val="single" w:sz="8" w:color="{}"/>'
        '<w:bottom w:val="single" w:sz="8" w:color="{}"/>'
        '<w:left w:val="none" w:sz="0" w:space="0"/>'
        '<w:right w:val="none" w:sz="0" w:space="0"/>'
        '<w:insideH w:val="none" w:sz="0" w:space="0"/>'
        '<w:insideV w:val="none" w:sz="0" w:space="0"/>'
        '</w:tblBorders>'.format(nsdecls('w'), TBL_LINE, TBL_LINE)))
    for cell in table.rows[0].cells:
        cell._element.get_or_add_tcPr().append(parse_xml(
            r'<w:shd {} w:val="clear" w:fill="{}"/>'.format(nsdecls('w'), TBL_HEADER_FILL)))
    # 隔行斑马纹（第 2、4、… 数据行浅绿底）
    for ri in range(2, len(table.rows), 2):
        for cell in table.rows[ri].cells:
            cell._element.get_or_add_tcPr().append(parse_xml(
                r'<w:shd {} w:val="clear" w:fill="{}"/>'.format(nsdecls('w'), TBL_ZEBRA)))
    # 表头跨页重复（表格被分页截断时下页自动带表头）
    table.rows[0]._tr.get_or_add_trPr().append(
        parse_xml('<w:tblHeader {}/>'.format(nsdecls('w'))))
    # 行内禁止跨页拆行
    for row in table.rows:
        row._tr.get_or_add_trPr().append(
            parse_xml('<w:cantSplit {}/>'.format(nsdecls('w'))))
    if widths:
        table.autofit = False
        for row in table.rows:
            for i, w in enumerate(widths):
                if i < len(row.cells):
                    row.cells[i].width = Inches(w)
    for row in table.rows:
        for cell in row.cells:
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def render_education(doc, education):
    """教育经历：4 列表格（时间/学校/专业/学历）。
    比例字体下空格拼段无法列对齐，多学历场景必须用表格。"""
    if not education:
        return
    table = _grid_table(doc, ["时间", "学校", "专业", "学历"])
    for e in education:
        row = table.add_row()
        for i, key in enumerate(["period", "school", "major", "degree"]):
            _add_text_runs(row.cells[i].paragraphs[0], e.get(key, ""))
    _style_data_table(table, widths=[1.5, 1.85, 1.95, 1.2])


def render_work_summary(doc, work):
    """主要工作经历汇总：3 列表格（时间含时长/公司/职位）。"""
    if not work:
        return
    table = _grid_table(doc, ["时间", "公司", "职位"])
    for w in work:
        row = table.add_row()
        for i, key in enumerate(["period", "company", "title"]):
            _add_text_runs(row.cells[i].paragraphs[0], w.get(key, ""))
    _style_data_table(table, widths=[2.2, 2.6, 1.7])


def render_projects(doc, projects):
    """项目经历：5 列表格。"""
    table = _grid_table(doc, ["项目名称", "项目职务", "项目成果", "所在公司", "时间"])
    for pr in projects:
        row = table.add_row()
        for i, key in enumerate(["name", "role", "result", "company", "time"]):
            _add_text_runs(row.cells[i].paragraphs[0], pr.get(key, ""))
    _style_data_table(table, widths=[1.9, 1.3, 1.6, 0.9, 0.8])


def render(doc, d):
    # 标题
    add_para(doc, "候选人简历报告", size=TITLE_SIZE, bold=True,
             color=HEADING_COLOR, align=WD_ALIGN_PARAGRAPH.CENTER)
    # 头部
    h = d.get("header", {})
    add_para(doc, f"推荐部门/公司：{h.get('company', '')}", bold=True)
    add_para(doc, f"推荐岗位（岗位全称）：{h.get('position', '')}", bold=True)
    add_para(doc, f"推荐猎头（猎头简称）：{h.get('headhunter', '')}", bold=True)

    # 模块 1 基本信息
    add_heading(doc, "基本信息")
    render_basic_info(doc, d.get("basic_info", []))

    # 模块 2 教育经历（4 列表格，列对齐）
    add_heading(doc, "教育经历")
    render_education(doc, d.get("education", []))

    # 模块 3 主要工作经历汇总（3 列表格）+ 工作经历
    add_heading(doc, "主要工作经历汇总")
    render_work_summary(doc, d.get("work_summary", []))
    add_heading(doc, "工作经历")
    for w in d.get("work_experience", []):
        add_para(doc, f"{w.get('period', '')}　{w.get('company', '')}　{w.get('title', '')}", bold=True)
        if w.get("company_intro"):
            add_label_para(doc, "公司简介：", w["company_intro"])
        if w.get("location"):
            add_para(doc, f"工作地点：{w['location']}", bold=True)
        if w.get("industry_salary"):
            add_para(doc, f"行业与薪资：{w['industry_salary']}")
        if w.get("duties"):
            add_para(doc, "职责业绩：", bold=True)
            for i, duty in enumerate(w["duties"], 1):
                add_para(doc, f"{_cn(i)}、{duty}")
        if w.get("achievements"):
            add_label_para(doc, "主要业绩：", _join_cn(w["achievements"]))
        if w.get("leave_reason"):
            add_label_para(doc, "离职原因：", w["leave_reason"])

    # 模块 4 项目经历
    add_heading(doc, "项目经历")
    render_projects(doc, d.get("projects", []))

    # 模块 5 个人总结
    add_heading(doc, "个人总结")
    for s in d.get("summary", []):
        add_para(doc, s.get("title", ""), bold=True, enable_red=False)
        for pt in s.get("points", []):
            add_para(doc, _norm_point(pt))

    # 待核实事项（并入个人总结，作为续组；标题不标红，对齐模板）
    pv = d.get("pending_verification", [])
    if pv:
        idx = len(d.get("summary", [])) + 1
        add_para(doc, f"{_cn(idx)}、待核实事项", bold=True, enable_red=False)
        for item in pv:
            add_para(doc, _norm_point(item))

    # 匹配度小结（并入个人总结，作为续组）
    mc = d.get("match_conclusion", {})
    if mc:
        idx = len(d.get("summary", [])) + (2 if pv else 1)
        add_para(doc, f"{_cn(idx)}、与本岗位的综合匹配度小结", bold=True,
                 enable_red=False)
        add_para(doc, f"1.匹配：{_join_cn(mc.get('matched', []))}")
        add_para(doc, f"2.加分：{_join_cn(mc.get('bonus', []))}")
        add_para(doc, f"3.待确认：{_join_cn(mc.get('pending', []))}")


_CN = "一二三四五六七八九十"


def _cn(i):
    """1→一, 2→二 …（>10 直接返回数字）。"""
    return _CN[i - 1] if 1 <= i <= 10 else str(i)


def _norm_point(pt):
    """总结条目编号「1. 」→「1.」（对齐模板，编号后无空格）。"""
    import re
    return re.sub(r"^(\d+)\.\s+", r"\1.", str(pt))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="JSON 文件路径（缺省从 stdin 读）")
    ap.add_argument("--out", default="推荐报告.docx")
    args = ap.parse_args()

    if args.json:
        with open(args.json, encoding="utf-8") as _fh:
            data = json.load(_fh)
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
