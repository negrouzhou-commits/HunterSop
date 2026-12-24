"""金标集准备：把待标注的经历行导出成盲标页面，模型判定另存一份（标注页里看不到）。

  python3 gold_prepare.py <输出目录>

产出：
  标注.html      盲标页面（只有原文，不含引擎任何判定）
  _engine.json   引擎对同一批行的逐行判定与整份分档（gold_compare.py 读它，标注时不要打开）

选行口径：规则判成经历行，或模型判成成果 / 职责行，两者取并集。两边都没当成经历的行不出现（如实边界）。
模型判定走 LLM 缓存（与回归同一批 nonce），不新增调用；缓存缺失时会真调网关。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))

from check_regression import CORPUS
from scorer import sections
from scorer.axes import compute_axes
from scorer.layer_a import evaluate_layer_a
from scorer.layer_b import evaluate_layer_b
from scorer.layer_b_lines import WORK_ROLES, annotate, build_lines
from scorer.parser import parse_file

# 4 份、4 种版式：docx 整表排版、docx 分栏、PDF 悬挂缩进、PDF 双栏侧栏。
# 不选本人简历（标自己的简历有利益冲突，结论不可信）。
PICK = ["法务部经理简历.docx", "餐厅经理简历.docx", "余婷-简历.pdf", "邹旺泉-简历.pdf"]
ALIAS = {"法务部经理简历.docx": "法务", "餐厅经理简历.docx": "餐厅", "余婷-简历.pdf": "余婷", "邹旺泉-简历.pdf": "邹旺泉"}
RECHECK = "法务"   # 第 2 轮复标这一份，算自我一致性


def _prepare(path: Path) -> tuple[dict, dict]:
    r = parse_file(str(path))
    lines = build_lines(r)
    facts = annotate(lines)
    rows = {x.id: {"role": x.role, "has_quant": x.has_quant, "strength": x.strength,
                    "outcome": x.outcome}
            for x in facts.lines}
    pick = [x for x in lines
            if x["rule"] == sections.WORK or rows.get(x["id"], {}).get("role") in WORK_ROLES]
    eng_lines = {}
    for x in pick:
        v = rows.get(x["id"], {})
        work = v.get("role") in WORK_ROLES
        eng_lines[x["id"]] = {
            "work": work,
            "outcome": v.get("outcome") if work else None,     # change / duty
            "has_quant": v.get("has_quant") if work else None,
            "strength": v.get("strength") if work else None,   # strong / weak
        }
    b = evaluate_layer_b(r, r.full_text)
    headings = [x.section for x in b.facts.lines if x.role == "heading"] if b.facts else None
    v = compute_axes(evaluate_layer_a(r, headings), b, None)   # 与 run.py 同序：A2 用模型判定的标题区块
    alias = ALIAS[path.name]
    task = {"name": alias, "lines": [{"id": x["id"], "text": x["text"]} for x in pick]}
    eng = {"grade": v.grade, "score": v.normalized, "lines": eng_lines}
    return task, eng


def main() -> None:
    out = Path(sys.argv[1]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    tasks, engine = [], {}
    for p in CORPUS:
        if p.name in PICK and p.exists():
            t, e = _prepare(p)
            tasks.append(t)
            engine[t["name"]] = e
    tasks.sort(key=lambda t: list(ALIAS.values()).index(t["name"]))
    (out / "_engine.json").write_text(json.dumps(engine, ensure_ascii=False, indent=1), encoding="utf-8")
    page = (SCR / "gold_label.html").read_text(encoding="utf-8")
    seed = {}
    if len(sys.argv) > 2:                     # 可选：把上一轮的答案作为第 1 轮基线
        seed = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["labels"]["r1"]
    data = json.dumps({"tasks": tasks, "recheck": RECHECK, "seed_r1": seed}, ensure_ascii=False)
    # 数据以 JSON 内联进 <script>；转义 "</" 防止简历原文里的字符串提前闭合脚本
    page = page.replace("/*__DATA__*/null", data.replace("</", "<\\/"))
    (out / "标注.html").write_text(page, encoding="utf-8-sig")   # BOM：防止浏览器按本地编码误判
    n = sum(len(t["lines"]) for t in tasks)
    print(f"{len(tasks)} 份、{n} 行 → {out / '标注.html'}")


if __name__ == "__main__":
    main()
