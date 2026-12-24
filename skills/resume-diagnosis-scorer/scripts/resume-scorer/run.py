"""CLI 入口。

用法：
  python run.py diagnose <简历.docx|pdf> [--jd jd.txt] [--out 报告.md] [--html 报告.html]
                         [--comment 顾问总评] [--offline]
  python run.py deepdive <简历.docx|pdf> [--jd jd.txt] [--out 深挖报告.md]

主交付 = **交付版**（一条动线：P1 判决页 → 稿件长卷 → P.last 行动总账与依据层，
E 已拍板「一份文件一个 P1」）；批注版简历与维度报告保留为独立分册，
维度报告（Markdown 归档 + HTML 屏显/打印）管引擎口径与逐项依据。

LLM 配置（可选）：~/.resume_llm.env（RESUME_LLM_ENV_FILE 可改路径）或环境变量 RESUME_LLM_BASE_URL /
RESUME_LLM_API_KEY / RESUME_LLM_MODEL（旧名 LLM_API_BASE 等仍兼容）。
B 层语义判定只走 LLM（v3.7.0：规则接行 + 逐行标注，默认 3 轮投票）。
未配置或调用失败直接报错退出（退出码 3），不出报告；--offline 只做链路调试，报告标「不得交付」。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from scorer.axes import TAG_ITEMS, compute_axes
from scorer.deep_dive import render_deep_dive_report, run_deep_dive
from scorer.layer_a import evaluate_layer_a
from scorer.layer_b import evaluate_layer_b
from scorer.layer_c import evaluate_layer_c
from scorer.parser import parse_file
from scorer.report_markdown import build_report


def to_markdown(r) -> str:
    """把解析结果还原为文本供 LLM 判定（保持阅读顺序）。

    坑：docx 常把整份简历排进一个大表格，此时 paragraphs 几乎为空（法务简历
    只有 117 字，而 full_text 有 1021 字）。若直接拼 paragraphs，LLM 拿到的
    等于一份空简历，返回 0 条标注 → 整层判定失败。故段落覆盖不足时退回全文。
    """
    joined = "\n".join(r.paragraphs)
    if len(r.full_text) > len(joined) * 1.25:
        return r.full_text
    return joined


def cmd_diagnose(args):
    r = parse_file(args.resume)
    if r.parse_warnings:
        print("⚠️ 解析警告：", "; ".join(r.parse_warnings), file=sys.stderr)

    # 未测不兜底：文档打不开或正文为空时不允许出分（空文档会产出误导性整改建议）。
    if any("文档打开失败" in w for w in r.parse_warnings):
        print("❌ 评分中止：文档无法打开（可能是损坏文件或伪装后缀），请检查后重试。", file=sys.stderr)
        sys.exit(2)
    if not r.paragraphs and not r.tables:
        print("❌ 评分中止：未提取到任何正文内容（空文档或扫描件），无法诊断。", file=sys.stderr)
        sys.exit(2)

    if args.offline:
        os.environ.pop("RESUME_LLM_BASE_URL", None)
        os.environ["RESUME_LLM_ENV_FILE"] = "/dev/null"
        for k in ("LLM_API_BASE", "LLM_API_KEY", "LLM_MODEL"):
            os.environ.pop(k, None)

    jd_text = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    resume_md = to_markdown(r)
    # v3.7.0：LLM 不可用直接报错，不出报告（项目原则 1）。--offline 仅链路调试，报告不得交付。
    from scorer.layer_b import LLMRequiredError
    try:
        b = evaluate_layer_b(r, resume_md, jd_text, offline=bool(args.offline))
    except LLMRequiredError as e:
        print(f"❌ 评分中止：{e}。B 层语义判定只走 LLM，不出离线报告。"
              "请检查 ~/.resume_llm.env 与网关后重试；只做链路调试可加 --offline。", file=sys.stderr)
        sys.exit(3)
    # v3.7.16：A2「章节标题」以模型判定的标题区块为准，所以 A 层在 B 层之后算
    headings = [x.section for x in b.facts.lines if x.role == "heading"] if b.facts else None
    a = evaluate_layer_a(r, headings)
    c = evaluate_layer_c(r, jd_text) if jd_text else None

    # v3.0：总分评定唯一走 axes.compute_axes（4 轴聚合 + 归一化 + 门槛封顶）。
    # C3 职级对齐、B8 技能分组不计分；分母为 94（带 JD）/ 73（无 JD），禁止在此手工折算。
    v = compute_axes(a, b, c)

    report = build_report(r, v)
    # 2026-11-18 用户拍板方案 A：离线（链路调试）产物的文件名一律带「_调试版」，
    # 防止与正式交付版同名、被误发出去；正式交付只走 LLM 判定（未配置/失败直接报错）。
    suffix = "_调试版" if args.offline else ""
    out = Path(args.out or f"诊断报告_{Path(args.resume).stem}{suffix}.md")
    if args.offline and not out.stem.endswith(suffix):
        out = out.with_name(out.stem + suffix + out.suffix)
    out.write_text(report, encoding="utf-8")

    # 阶段 3：HTML 皮肤（屏显 + A4 打印）。始终产出，Markdown 保留作纯文本归档。
    html_out = None
    if not args.no_html:
        from scorer.report_html import build_html_file
        html_out = Path(args.html or out.with_suffix(".html"))
        build_html_file(r, v, str(html_out), args.comment or "")

    # 稿件中心分册：批注版简历（verdict 药丸打在原句上）。
    anno_out = None
    if not args.no_annotated:
        from scorer.report_annotated import render_annotated
        anno_out = out.with_name(out.stem + "_批注版.html")
        anno_out.write_text(render_annotated(r, v, b.findings), encoding="utf-8")

    # 一条动线主交付：交付版（P1 判决页 → 稿件长卷 → P.last 行动总账与依据层）。
    # 数字全部复用 v / b.findings，不另算分；无 CTA、C4 挂起、I 档 C 通道隔离。
    delivery_out = delivery_narrow = None
    if not args.no_delivery:
        from scorer.report_delivery import build_delivery_html_file
        delivery_out = out.with_name(out.stem + "_交付版.html")            # A4 附件
        build_delivery_html_file(r, v, b.findings, str(delivery_out), args.comment or "", layout="a4")
        delivery_narrow = out.with_name(out.stem + "_交付版_手机版.html")   # 窄页主交付（v3.7.4）
        build_delivery_html_file(r, v, b.findings, str(delivery_narrow), args.comment or "", layout="narrow")

    print(f"✅ {'深度' if c else '基础'}诊断完成：总分 {v.normalized}/100（{out}）")
    if delivery_narrow:
        print(f"   交付版·手机版（主交付，105mm 窄页）：{delivery_narrow}")
    if delivery_out:
        print(f"   交付版·A4 附件：{delivery_out}")
    if anno_out:
        print(f"   批注版简历（分册）：{anno_out}")
    if html_out:
        print(f"   HTML 维度附页（分册）：{html_out}")
    axis_line = " ｜ ".join(
        f"{ax.name} 未测" if ax.untested else f"{ax.name} {ax.score}/{ax.max_score}"
        for ax in v.axes
    )
    gate_note = "　⛔ 门槛封顶：机器可读 <60%" if v.gate_applied else ""
    print(f"   {axis_line}　→ 能力分 {v.raw}/{v.raw_max}{gate_note}")
    votes = os.environ.get("RESUME_LLM_VOTES", "3")
    judge = {"llm": f"LLM 逐行标注（{votes} 轮逐行投票）",
             "llm_partial": "LLM 部分判定（各轮输出均异常，取最严一轮，需人工复核 B1/B4）"}.get(
        b.judge_mode, f"离线启发式（{b.judge_mode}）")
    print(f"   B 层判定：{judge}")
    if c is not None:   # 降级留痕：C 层两处可回落的判定都要在 CLI 上看得到
        src = {"llm": "LLM 抽取", "dict": "⚠ 词典兜底（LLM 不可用或返回为空）"}.get(c.skills_source, c.skills_source)
        print(f"   C 层：JD 技能清单 {src}｜C4 {c.c4_mode}")
    for t in v.tag_items:
        print(f"   不计分（{TAG_ITEMS.get(t.code, '标签')}）：{t.name}——{t.evidence[:60]}")


def cmd_deepdive(args):
    r = parse_file(args.resume)
    jd_text = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    res = run_deep_dive(r, jd_text)
    out = Path(args.out or f"面试官深挖报告_{Path(args.resume).stem}.md")
    out.write_text(render_deep_dive_report(res), encoding="utf-8")
    print(f"✅ 深挖报告完成（{out}）：{res.weak_count} 条需补强 / {res.risk_count} 条编造风险")


def main():
    ap = argparse.ArgumentParser(description="闲鱼简历诊断评分工具（诊断 / 面试官深挖）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("diagnose", help="基础/深度诊断")
    d.add_argument("resume")
    d.add_argument("--jd", help="目标岗位 JD 文本文件（提供则启用 C 层）")
    d.add_argument("--out")
    d.add_argument("--offline", action="store_true",
                   help="链路调试：B 层用离线启发式，报告标链路调试模式、不得交付（不是 LLM 失败时的兜底）")
    d.add_argument("--html", help="HTML 报告输出路径（默认与 --out 同名 .html）")
    d.add_argument("--no-html", action="store_true", help="不产出 HTML 报告")
    d.add_argument("--no-annotated", action="store_true", help="不产出批注版简历（分册）")
    d.add_argument("--no-delivery", action="store_true",
                   help="不产出交付版（一条动线主件：P1 → 稿件长卷 → P.last）")
    d.add_argument("--comment", help="顾问总评（人工修正稿），写入报告签字位")
    d.set_defaults(func=cmd_diagnose)

    dd = sub.add_parser("deepdive", help="面试官深挖（后置触达）")
    dd.add_argument("resume")
    dd.add_argument("--jd")
    dd.add_argument("--out")
    dd.set_defaults(func=cmd_deepdive)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
