"""改写工作台（M2.5 第 2 段，2026-11-23 用户拍板 md 形态）。

  python3 rewrite_workbench.py <简历.pdf|docx> --receipt 回执.txt [--jd jd.txt] [--out 表.md]
  python3 rewrite_workbench.py --check 表.md            # 校验顾问已填写的对照表

做三件事：
  1. 跑一次诊断（LLM，缓存命中即可），复现确认单同一套 SID；
  2. 读买家回执（`S03|改|verb=压缩`），生成「原句 / 问题 / 方向 / 买家事实 / 改写句」对照表；
     只换动词卡直接预填「替换后的整句」（仅动词变化，数字与其余字符锁定）；
     补事实卡留空，由顾问按买家事实填写。
  3. `--check` 读回填好的表，复用数字闸门（`rewrite_compare.diff_numbers`）：
     改写句里的数字必须来自原句或买家事实；另提示「弱动词→强动词但无买家事实」的升级。

不做的事：不生成改写成品句、不判断「改得好不好」（原则 2：事实只能来自买家）。
判定只走 LLM；未配置或失败直接报错，不回落离线。
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))

import confirm_sheet as CS
from rewrite_compare import diff_numbers, load_verdict

DEFAULT_LIMIT = CS.DEFAULT_LIMIT
LEN_MIN, LEN_MAX = 20, 60      # 与 B5 同一口径（layer_b.b5_length_score）

# 动词升级提示用的强动词样例（与 layer_b_lines 提示词同源；只做提示，不判死刑）
STRONG_VERBS = ("主导", "搭建", "重构", "推动", "落地", "牵头", "设计", "创建")


def receipt_matches(receipt_batch: str, current: str) -> tuple[bool, bool]:
    """回执是否属于同一份简历：只比内容哈希（批次号末段），日期不同只提示不拒绝。

    返回（是否同一简历, 是否需要提示「日期不同」）。买家隔几天才回执是常态，
    批次号里的日期不该让回执失效；真正的防错是内容哈希。
    """
    rb = (receipt_batch or "").strip()
    same_hash = rb.split("-")[-1] == current.split("-")[-1]
    return same_hash, same_hash and rb != current


def parse_receipt(text: str) -> tuple[str, dict[str, dict]]:
    """解析确认回执：首行批次，其余 `SID|改/不改|payload`。空行忽略。"""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        raise ValueError("回执为空")
    batch = lines[0]
    rows: dict[str, dict] = {}
    for ln in lines[1:]:
        parts = ln.split("|")
        if len(parts) < 2 or not parts[0].startswith("S"):
            raise ValueError(f"回执行格式不对：{ln[:60]}")
        sid = parts[0].strip()
        decision = parts[1].strip()
        if decision not in ("改", "不改"):
            raise ValueError(f"回执决定只能是「改/不改」：{ln[:60]}")
        rows[sid] = {"decision": decision,
                     "payload": parts[2].strip() if len(parts) > 2 else ""}
    return batch, rows


def build_items(items: list[dict], receipt: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """把确认单条目 + 回执合成待改写行；返回（待改写, 跳过）。"""
    todo: list[dict] = []
    skipped: list[dict] = []
    for it in items:
        rec = receipt.get(it["sid"])
        if not rec:
            skipped.append({**it, "reason": "未回执"})
            continue
        if rec["decision"] == "不改":
            skipped.append({**it, "reason": "买家选择不改"})
            continue
        if it["kind"] == "verb":
            m = re.fullmatch(r"verb=(\S+)", rec["payload"] or "")
            choice = m.group(1) if m else ""
            if choice not in (it.get("candidates") or []):
                skipped.append({**it, "reason": f"回执动词「{choice or '空'}」不在候选里"})
                continue
            todo.append({
                "sid": it["sid"], "line_id": it.get("line_id", ""), "kind": "verb", "text": it["text"],
                "problems": it["problems"], "direction": f"只换动词：{it['verb']}→{choice}（数字与事实不变）",
                "fact": "", "verb": it["verb"], "verb_choice": choice,
                "rewritten": it["text"].replace(it["verb"], choice, 1),
                "block": it.get("block", ""), "why": it.get("why", ""),
            })
        else:
            todo.append({
                "sid": it["sid"], "line_id": it.get("line_id", ""), "kind": "fact", "text": it["text"],
                "problems": it["problems"], "direction": it.get("direction", ""),
                "fact": rec["payload"], "verb": "", "verb_choice": "",
                "rewritten": "", "block": it.get("block", ""), "why": "",
            })
    return todo, skipped


def _cell(s: str) -> str:
    return str(s or "").replace("|", "｜").replace("\n", " ").strip()


def render_md(name: str, batch: str, todo: list[dict], skipped: list[dict],
              now: datetime | None = None) -> str:
    now = now or datetime.now()
    n_skip = sum(1 for x in skipped if x["reason"] == "买家选择不改")
    n_none = sum(1 for x in skipped if x["reason"] == "未回执")
    L = [f"# 改写对照表：{name}", "",
         (f"> 批次 {batch} ｜ 生成 {now:%Y-%m-%d %H:%M} ｜ 要改 {len(todo)} 条 / "
         f"买家不改 {n_skip} 条 / 未回执 {n_none} 条"), ">",
         ("> **填写规则**：①改写句里的数字只能来自「原句」或「买家事实」；"
         "②不得把「负责 / 参与 / 协助」写成「主导 / 牵头 / 搭建」等买家没做过的事；"
         "③不新增原句没有的动作、对象或因果。"), "",
         "| 编号 | 行号 | 类型 | 出处 | 原句 | 问题 | 改写方向 | 买家事实 | 改写句 |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in todo:
        kind = "只换动词" if r["kind"] == "verb" else "补事实"
        L.append("| " + " | ".join([
            _cell(r["sid"]), _cell(r.get("line_id", "")), kind, _cell(r.get("block")), _cell(r["text"]),
            _cell("、".join(r["problems"])) + ("｜为什么是这个词：" + _cell(r.get("why", ""))
                                                 if r.get("why") else ""),
            _cell(r["direction"]), _cell(r["fact"]), _cell(r["rewritten"]),
        ]) + " |")
    if skipped:
        L += ["", "## 未进入改写的条目", "",
              "| 编号 | 原句 | 原因 |", "|---|---|---|"]
        for r in skipped:
            L.append("| " + " | ".join([_cell(r["sid"]), _cell(r["text"]),
                                         _cell(r["reason"])]) + " |")
    L += ["", "## 下一步", "",
          "1. 顾问按「买家事实」填写「改写句」；只换动词的行已预填，可直接用。",
          ("2. 填好后跑 `python3 rewrite_workbench.py --check 本表.md`，"
          "数字与动词升级提示清零再交付。"),
          "3. 改写后简历另存为原件，再用 `rewrite_compare.py` 跑前后复测。"]
    return "\n".join(L) + "\n"


def parse_table(md: str) -> list[dict]:
    """从对照表 md 解析数据行（按表头列名取字段，不依赖列序）。"""
    lines = md.splitlines()
    hi = next((i for i, ln in enumerate(lines)
               if ln.lstrip().startswith("|") and "原句" in ln and "改写句" in ln), None)
    if hi is None:
        raise ValueError("表里找不到「原句 / 改写句」表头")
    heads = [c.strip() for c in lines[hi].strip().strip("|").split("|")]
    rows: list[dict] = []
    for ln in lines[hi + 1:]:
        if not ln.lstrip().startswith("|"):
            break
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue                                    # 分隔行
        if len(cells) != len(heads):
            raise ValueError(f"列数不匹配：{ln[:60]}")
        rows.append({h: v for h, v in zip(heads, cells)})
    return rows


def check_table(md: str) -> list[tuple[str, str]]:
    """校验已填写的对照表：数字闸门（硬）+ 动词升级提示（软）。返回 [(编号, 问题)]。"""
    issues: list[tuple[str, str]] = []
    for r in parse_table(md):
        sid = r.get("编号", "?")
        orig = r.get("原句", "")
        fact = r.get("买家事实", "")
        rewritten = r.get("改写句", "").strip()
        if not rewritten:
            issues.append((sid, "改写句未填写"))
            continue
        _allowed, need = diff_numbers(rewritten, orig, fact)
        if need:
            nums = "、".join(f"{x:g}" for x in need)
            issues.append((sid, f"改写句引入了原句/买家事实之外的数字：{nums}"))
        n = len(rewritten)
        if n > LEN_MAX:
            issues.append((sid, f"改写句 {n} 字，超过 {LEN_MAX}（B5 会扣分）"))
        elif n < LEN_MIN:
            issues.append((sid, f"改写句 {n} 字，不足 {LEN_MIN}（B5 会扣分）"))
        if not fact.strip() and any(v in rewritten for v in STRONG_VERBS):
            issues.append((sid, "改写句用了「主导/搭建」等强动词，但买家没补事实——人工核对是否越权"))
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="改名对照表工作台（md）")
    ap.add_argument("resume", nargs="?", help="简历文件（生成模式必填）")
    ap.add_argument("--receipt", help="买家确认回执 txt（生成模式必填）")
    ap.add_argument("--jd", help="目标岗位 JD 文本文件")
    ap.add_argument("--out", help="输出 md 路径（默认 改写对照表_<简历名>.md）")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--check", metavar="MD", help="校验已填写的对照表，失败退出码 1")
    args = ap.parse_args()

    if args.check:
        try:
            md = Path(args.check).read_text(encoding="utf-8")
            issues = check_table(md)
        except (OSError, ValueError) as e:
            print(f"❌ 读取/解析失败：{e}", file=sys.stderr)
            return 2
        if issues:
            for sid, msg in issues:
                print(f"❌ {sid}：{msg}")
            print(f"\n共 {len(issues)} 项待处理")
            return 1
        print("✅ 对照表通过：数字全部可追溯、无未填行、无越权动词提示")
        return 0

    if not args.resume or not args.receipt:
        print("❌ 生成模式需要 <简历> 与 --receipt 回执文件", file=sys.stderr)
        return 2
    receipt_path = Path(args.receipt)
    try:
        batch, receipt = parse_receipt(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"❌ 回执读取失败：{e}", file=sys.stderr)
        return 2

    jd = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    r, b, v = load_verdict(args.resume, jd)
    if b.facts is None:
        print("❌ 中止：B 层没有逐行事实（离线判定不出工作台）。", file=sys.stderr)
        return 3
    if str(v.judge_mode) not in ("llm", "llm_partial"):
        print(f"❌ 中止：判定模式 {v.judge_mode}，工作台只走 LLM 判定。", file=sys.stderr)
        return 3
    if str(v.judge_mode) == "llm_partial":
        print("⚠️ 判定轮次异常（llm_partial）：写入前请先人工核对 B1/B4 候选句。",
              file=sys.stderr)
    current = CS.batch_id(r.full_text)
    matched, dated = receipt_matches(batch, current)
    if not matched:
        print(f"❌ 回执批次 {batch} 与本简历内容哈希（{current}）不一致："
              "回执可能来自另一份简历或已过期。", file=sys.stderr)
        return 2
    if dated:
        print(f"⚠️ 回执批次日期 {batch} 与当前 {current} 不同；内容哈希一致，按同一简历处理。",
              file=sys.stderr)

    rows = CS.candidate_rows(b.facts, v, args.limit)
    source = CS.build_source(r)
    CS.attach_context(rows, source)
    verb_map = CS.llm_verb_candidates([x for x in rows if CS.row_kind(x) == "verb"])
    items = CS.select_cards(rows, verb_map)
    for it in items:
        if it["kind"] == "verb":
            it["why"] = (verb_map.get(it["line_id"]) or {}).get("why", "")
    todo, skipped = build_items(items, receipt)

    name = Path(args.resume).stem
    md = render_md(name, batch, todo, skipped)
    out = Path(args.out or f"改写对照表_{name}.md")
    out.write_text(md, encoding="utf-8")
    print(f"✅ 对照表已生成：{out}（要改 {len(todo)} 条 / 不改 "
          f"{sum(1 for x in skipped if x['reason'] == '买家选择不改')} 条 / 未回执 "
          f"{sum(1 for x in skipped if x['reason'] == '未回执')} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
