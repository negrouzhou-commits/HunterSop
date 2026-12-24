"""买家版「改写确认单」HTML 生成器（M2.5 第 1 段，2026-11-20 用户选 A）。

  python3 confirm_sheet.py <简历.pdf|docx> [--jd jd.txt] [--out 确认单.html] [--limit 12]

只做「确认 + 补数字」这一交互：买家在页面里逐条勾选「改 / 不改」，要改的句子补上
真实数字或事实；页面即时校验、显示进度与终态，并导出可粘贴回聊天的「确认回执」。
改写仍由顾问做（不越过「服务顾问」的边界，D-20261109-03）。

买家核对所需：页面带「完整原文」折叠面板（候选句高亮、点句子跳回卡片），每条卡片
标注出处（公司 / 职位头行）与可展开的前后文。原文是解析层重建文本，版式以原件为准。

候选分两类（2026-11-23 用户拍板）：
  - 补事实：缺数字 / 职责未成果 → 给方向 + 事实输入框；
  - 只换动词：已有数字、只是动词偏弱 → 高亮原动词，LLM 按句语义给 2–3 个可原样替换的
    单个动词（≤4 字，数字与句子其余部分锁定），买家逐条点选或保留原动词；
    结果词（增加 / 提升 / 减少 …）不算动作动词，不生成动词卡；找不到忠实候选则保留原句、
    不进确认单。动词候选按语义生成，不维护长期词表。
    搭配校验（2026-11-23）：每个候选必须附「替换后的整句」，且与原句逐字相同、只差该动词
    （`clean_verb_candidates` 机械比对；搭配是否自然由模型判断，读不通就不给）。
    因果提示（2026-11-23）：同一批调用顺带给一句 ≤40 字的「最强结果在哪、哪个动作因果最弱」，
    只能引用原句已有数字；引入新数字或超长则丢弃，不影响动词卡本身。
    出卡资格（2026-11-24 用户拍板 A-lite）：只有「句首职责词」的弱动词出卡（负责 / 参与 /
    协助 / 配合 / 跟进 / 处理 / 支持 / 完成 / 维护）。控制 / 培训 / 管理 / 优化 这类语境词
    强弱随语境与提示词翻转，不出卡、保留原句，由顾问在复查时处理——买家侧只买「让这句话
    不像岗位说明书」，不承诺「更强」。

原则 2「不编数字」：
  - 候选只取 B 层逐行事实里「无量化 / 职责未成果 / 弱动词 / 超长」的句子；
  - 改写方向默认只给定性提示；LLM 给的改写句若引入原句没有的数字，一律不显示；
  - 买家填的事实原样保留，页面不做换算、不代填。

输出是单文件 HTML：无外链、无服务端、无上传，买家本地打开即可（数据不出设备）。
B 层语义判定只走 LLM；未配置或失败直接报错（退出码 3），不出确认单。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))

from rewrite_compare import fmt_num, load_verdict
from scorer import sections
from scorer.blocks import is_date_line
from scorer.layer_b import is_seniority_only, numbers_in
from scorer.layer_b_lines import MIN_BULLET, WORK_ROLES, build_lines
from scorer.registry import COST_MIN

DEFAULT_LIMIT = 12
TEMPLATE = SCR / "scorer" / "templates" / "confirm_sheet.html"

GENERIC = {
    "无量化": "补一句可验证结果：规模 / 增长 / 效率 / 金额（数字请填你自己的）",
    "职责未成果": "补一句「带来的变化」：指标前→后，或规模 / 金额的变化幅度",
    "弱动词": "用主动性动词开头：写你做了什么、带来什么变化",
    "超长": "拆成两条，每条只讲一个成果，控制在 20–60 字",
}

# 只有「句首职责词」的弱动词出卡（2026-11-24 A-lite）：语境词强弱会随提示词翻转，
# 不给买家出卡；这里只是出卡资格，不做评分，也不做长期词表。
VERB_CARD_OPENERS = {
    "负责", "参与", "协助", "配合", "跟进", "处理", "支持", "完成", "维护",
}

# 结果词不是「动作动词」：被标注成这些词时不做动词替换（2026-11-23 用户拍板）
RESULT_WORDS = {
    "增加", "提升", "提高", "减少", "降低", "增长", "下降", "达到", "超过",
    "改善", "节约", "节省", "扩大", "缩小", "实现",
}


def is_action_verb(verb: str) -> bool:
    return bool(verb) and verb not in RESULT_WORDS


def _roi(code: str, items: dict) -> float:
    """评分项的回报分（可补分 ÷ 修复耗时），用于候选排序；满分项回报为 0。"""
    it = items.get(code)
    if it is None:
        return 0.0
    gain = it.max_score - it.score
    return gain / max(COST_MIN.get(code, 999), 1) if gain > 0 else 0.0


def safe_direction(rewrite: str, original: str) -> str:
    """LLM 改写句只有在不引入原句之外数字时才作为方向展示（原则 2）。"""
    rw = (rewrite or "").strip()
    if not rw:
        return ""
    if numbers_in(rw) - numbers_in(original):
        return ""
    return rw[:90]


def _direction(problems: list[str], rewrite: str, original: str) -> str:
    safe = safe_direction(rewrite, original)
    if safe:
        return safe
    for p in problems:
        key = "弱动词" if p.startswith("弱动词") else p
        if key in GENERIC:
            return GENERIC[key]
    return ""


_YEAR_RE = re.compile(r"(?:19|20)\d{2}\s*年")


def looks_like_company_head(text: str, kind: str) -> bool:
    """判断一行是否「公司 / 职位头行」，用作候选句的出处。

    规则已把它判成 company 的直接认；判成 contact/work 的（日期区间让规则改成
    contact，或长职位名让规则归 work）再用版式特征兜：短行 + 年份 + 竖线分隔。
    「通过…7%」这类成果句带句号，不认。
    """
    t = (text or "").strip()
    if not t:
        return False
    if kind == sections.COMPANY:
        return True
    return (len(t) <= 80 and bool(_YEAR_RE.search(t))
            and any(sep in t for sep in ("|", "｜", "·"))
            and not t.endswith("。"))


def build_source(r) -> list[dict]:
    """原文按阅读顺序拼成行，给买家核对全文用（id 与 B 层行号一致）。"""
    return [{"id": x["id"], "text": x["text"], "kind": x["rule"]} for x in build_lines(r)]


def attach_context(items: list[dict], source: list[dict]) -> None:
    """给每条候选补出处与前后文（原地修改）。

    - block：本条上方最近的公司 / 职位头行
    - prev / next：相邻行；prev 若就是 block 不再重复，next 是标题行则省略
    """
    idx = {x["id"]: i for i, x in enumerate(source)}
    for it in items:
        i = idx.get(it.get("line_id", ""))
        if i is None:
            it.setdefault("block", "")
            it.setdefault("prev", "")
            it.setdefault("next", "")
            continue
        block = ""
        for j in range(i - 1, -1, -1):
            if source[j]["kind"] == sections.HEADING:
                break            # 跨过区块标题就不属于上一段经历
            if is_date_line(source[j]["text"]):
                # 日期单独一行时，职位 / 公司常在它上面：最多再往上收两行短行
                parts = [source[j]["text"].strip()]
                k = j - 1
                while k >= 0 and len(parts) < 3:
                    t = source[k]["text"].strip()
                    if (source[k]["kind"] == sections.HEADING or len(t) > 60
                            or t.endswith("。") or is_date_line(t)
                            or looks_like_company_head(t, source[k]["kind"])):
                        break
                    parts.insert(0, t)
                    k -= 1
                block = " · ".join(parts)
                break
            if looks_like_company_head(source[j]["text"], source[j]["kind"]):
                block = source[j]["text"]
                break
        prev = ""
        if i > 0 and source[i - 1]["text"] != block:
            cand = source[i - 1]["text"]
            if not (is_date_line(cand) and cand.strip() in block):
                prev = cand
        nxt = ""
        if i + 1 < len(source):
            n = source[i + 1]
            if (n["kind"] != sections.HEADING and not is_date_line(n["text"])
                    and not looks_like_company_head(n["text"], n["kind"])):
                nxt = n["text"]
        it["block"] = block.strip()[:80]
        it["prev"] = prev.strip()[:100]
        it["next"] = nxt.strip()[:100]


def candidate_rows(facts, verdict, limit: int = DEFAULT_LIMIT) -> list[dict]:
    """从 B 层逐行事实里取可改写的句子，按「可补分 ÷ 耗时」排序并限量。

    纯函数：不读文件、不调 LLM。同一句只出一条，问题合并。
    """
    items = {it.code: it for ax in verdict.axes for it in ax.items}
    rows: list[dict] = []
    seen: set[str] = set()
    for order, line in enumerate(facts.lines):
        text = (line.text or "").strip()
        if line.role not in WORK_ROLES or len(text) < MIN_BULLET or text in seen:
            continue
        if is_seniority_only(text):
            continue
        problems: list[str] = []
        codes: set[str] = set()
        if line.strength == "weak" and line.verb:
            problems.append(f"弱动词「{line.verb[:6]}」")
            codes.add("B4")
        if not line.has_quant:
            problems.append("无量化")
            codes.add("B1")
        if line.outcome == "duty" and (not line.has_quant or line.strength == "weak"):
            problems.append("职责未成果")
            codes.add("B4")
        if len(text) > 60:
            problems.append("超长")
            codes.add("B5")
        if not problems:
            continue
        seen.add(text)
        rows.append({
            "line_id": line.id,
            "text": text,
            "verb": line.verb if (line.strength == "weak" and line.verb) else "",
            "problems": problems,
            "codes": sorted(codes),
            "direction": _direction(problems, getattr(line, "rewrite", ""), text),
            "numbers": [fmt_num(n) for n in sorted(numbers_in(text))],
            "_order": order,
            "_rank": max(_roi(c, items) for c in codes),
        })
    rows.sort(key=lambda x: (-x["_rank"], x["_order"]))
    if limit and limit > 0:
        rows = rows[:limit]
    out = []
    for i, row in enumerate(rows, 1):
        out.append({
            "sid": f"S{i:02d}",
            "line_id": row["line_id"],
            "text": row["text"],
            "verb": row["verb"],
            "problems": row["problems"],
            "codes": row["codes"],
            "direction": row["direction"],
            "numbers": row["numbers"],
        })
    return out


def verb_card_eligible(row: dict) -> bool:
    """句首且是职责词的弱动词才出卡（A-lite）；「通过控制…」这类语境词不出。"""
    v = row.get("verb") or ""
    return bool(v) and v in VERB_CARD_OPENERS and (row.get("text") or "").startswith(v)


def row_kind(row: dict) -> str:
    """候选的处理类型：补事实 / 只换动词 / 丢弃（保留原句，交顾问）。"""
    if "无量化" in row["problems"] or "职责未成果" in row["problems"]:
        return "fact"
    if row.get("verb") and is_action_verb(row["verb"]) and verb_card_eligible(row):
        return "verb"
    return "drop"


def clean_verb_candidates(cands: list, verb: str, text: str) -> list[str]:
    """只收「原样替换后句子其余部分与数字都不变」的单个动词（≤4 字）。

    每个候选必须带「替换后整句」（dict: {"verb","sentence"}）：模型写出应用后的句子，
    相当于对「动词+原句宾语」搭配做了一次自证；再用本地替换结果逐字比对，只认
    「句子其余字符完全没变」的候选。纯字符串候选（没写整句）一律不收。
    """
    out: list[str] = []
    base = numbers_in(text)
    norm = lambda s: re.sub(r"\s+", "", str(s or ""))
    for item in cands or []:
        if not isinstance(item, dict):
            continue
        c = str(item.get("verb") or "").strip()
        sent = item.get("sentence")
        if not c or c == verb or len(c) > 4 or numbers_in(c) or not is_action_verb(c):
            continue                      # 结果词（提升/增加/减少…）不是动作动词，不做候选
        if not re.fullmatch(r"[A-Za-z一-鿿]+", c):
            continue
        new = text.replace(verb, c, 1)
        if new == text or numbers_in(new) != base:
            continue
        if not sent or norm(sent) != norm(new):
            continue                      # 搭配自证没通过（或模型改动了别的字）
        if c not in out:
            out.append(c)
    return out[:3]


def clean_why(why: str, text: str) -> str:
    """因果提示只收「不引入原句之外数字、≤40 字」的短句；不合格就丢弃（不挡动词卡）。"""
    why = re.sub(r"\s+", " ", str(why or "")).strip()
    if not why or len(why) > 40:
        return ""
    if numbers_in(why) - numbers_in(text):
        return ""
    return why


def llm_verb_candidates(rows: list[dict]) -> dict[str, dict]:
    """按句语义生成动词候选（不做长期词表）。失败或无忠实候选 → 该条保留原句。

    返回 {"L7": {"verbs": [...], "why": "..."}}；why 是因果提示，可为空。
    """
    from scorer import llm_client

    if not rows or not llm_client.is_enabled():
        return {}
    system = ("你是中文简历动词语义顾问。只输出 JSON，不输出解释。"
              "为每条句子中被标记的弱动词给出 2–3 个能在该句中【原样替换】的动词候选。"
              "每个候选必须：①是单个动词（≤4 字），不含数字或标点；"
              "②与原句宾语搭配成立、读起来自然——例如「控制加班」可换成「压缩加班」，"
              "换成读不通的词就不要给；③只换该动词本身，句子其余字词、数字、对象、"
              "责任归属、因果关系都不能变。"
              "每个候选必须同时写出替换后的整句 sentence：必须与原句逐字相同、只差该动词。"
              "每条句子再给一句 why（≤40 字）：本句最强的结果在哪、哪个动作与它的因果最弱；"
              "why 只能引用原句已有的数字，没有结果就返回空字符串。"
              "找不到忠实候选就返回空数组。")
    lines = "\n".join(f"{r['line_id']} | 动词：{r['verb']} | 原句：{r['text']}" for r in rows)
    user = ('按 id 返回：{"items":[{"id":"L7","why":"结果「减少 7%」与「控制加班」因果最弱",'
            '"verbs":[{"verb":"压缩","sentence":"通过压缩加班、提高运营效率和减少浪费，将成本减少 7%。"}]}]}'
            '\n\n' + lines)

    def _shape(d) -> bool:
        return (isinstance(d, dict) and isinstance(d.get("items"), list)
                and all(isinstance(x, dict) and x.get("id") and isinstance(x.get("verbs"), list)
                        for x in d["items"]))

    try:
        out = llm_client.chat_json(system, user, max_tokens=4000, check=_shape)
    except Exception as e:                      # noqa: BLE001  失败即保留原句，不编候选
        print(f"⚠️ 动词候选生成失败，相关句子保留原句：{type(e).__name__}: {e}", file=sys.stderr)
        return {}
    by_id = {r["line_id"]: r for r in rows}
    picked: dict[str, dict] = {}
    for x in out.get("items", []):
        row = by_id.get(str(x.get("id") or ""))
        if not row:
            continue
        cands = clean_verb_candidates(x.get("verbs") or [], row["verb"], row["text"])
        if cands:
            picked[row["line_id"]] = {"verbs": cands,
                                      "why": clean_why(x.get("why"), row["text"])}
    return picked


def select_cards(rows: list[dict], verb_map: dict[str, dict]) -> list[dict]:
    """分成「补事实」与「只换动词」两组；无忠实候选的句子留在原文、不上单。"""
    facts = [r for r in rows if row_kind(r) == "fact"]
    verbs = [r for r in rows if row_kind(r) == "verb"
             and (verb_map.get(r["line_id"]) or {}).get("verbs")]
    out: list[dict] = []
    for i, r in enumerate(facts + verbs, 1):
        item = {k: r.get(k, "") for k in ("line_id", "text", "problems", "codes", "direction",
                                          "numbers", "block", "prev", "next")}
        item.update({"sid": f"S{i:02d}", "kind": "fact" if r in facts else "verb"})
        if r in facts:
            item["direction"] = r["direction"]
        else:
            info = verb_map[r["line_id"]]
            item["verb"] = r["verb"]
            item["candidates"] = info["verbs"]
            item["why"] = info.get("why", "")
            item["direction"] = ""
        out.append(item)
    return out


def batch_id(full_text: str, now: datetime | None = None) -> str:
    now = now or datetime.now()
    digest = hashlib.sha256((full_text or "").encode("utf-8")).hexdigest()[:4]
    return f"Q{now:%Y%m%d}-{digest}"


def render_html(title: str, data: dict) -> str:
    """把数据嵌进单文件模板。

    JSON 里的 < 一律转成 \\u003c：防止简历正文出现 </script> 提前闭合脚本，
    也避开 HTML 注释开闭序列；JS 对象字面量里 \\u003c 解析后仍是原字符。
    """
    payload = (json.dumps(data, ensure_ascii=False, indent=1)
               .replace("<", "\\u003c")
               .replace("\u2028", "\\u2028")
               .replace("\u2029", "\\u2029"))
    tpl = TEMPLATE.read_text(encoding="utf-8")
    return tpl.replace("__TITLE__", title).replace("__DATA__", payload)


def main() -> int:
    ap = argparse.ArgumentParser(description="生成买家版改写确认单（单文件 HTML）")
    ap.add_argument("resume")
    ap.add_argument("--jd", help="目标岗位 JD 文本文件（提供则 C 层一起诊断）")
    ap.add_argument("--out", help="输出 HTML 路径（默认 确认单_<简历名>.html）")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                    help=f"最多列几条（默认 {DEFAULT_LIMIT}，0 = 不限）")
    ap.add_argument("--no-llm-verbs", action="store_true",
                    help="不调用 LLM 生成动词候选：弱动词句一律保留原句，只出补事实项")
    args = ap.parse_args()

    jd = Path(args.jd).read_text(encoding="utf-8") if args.jd and Path(args.jd).exists() else ""
    r, b, v = load_verdict(args.resume, jd)
    if b.facts is None:
        print("❌ 中止：B 层没有逐行事实（离线判定不出确认单）。", file=sys.stderr)
        return 3
    if str(v.judge_mode) not in ("llm", "llm_partial"):
        print(f"❌ 中止：判定模式 {v.judge_mode}，确认单只走 LLM 判定。", file=sys.stderr)
        return 3
    if str(v.judge_mode) == "llm_partial":
        print("⚠️ 判定轮次异常（llm_partial）：发送前请先人工核对 B1/B4 候选句。",
              file=sys.stderr)

    rows = candidate_rows(b.facts, v, args.limit)
    source = build_source(r)
    attach_context(rows, source)
    verb_rows = [x for x in rows if row_kind(x) == "verb"]
    verb_map = {} if args.no_llm_verbs else llm_verb_candidates(verb_rows)
    items = select_cards(rows, verb_map)
    kept = len(rows) - len(items)
    batch = batch_id(r.full_text)
    data = {
        "batch": batch,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": items,
        "source": source,
    }
    out = Path(args.out or f"确认单_{Path(args.resume).stem}.html")
    out.write_text(render_html("简历改写确认单", data), encoding="utf-8")
    if items:
        facts_n = sum(1 for x in items if x["kind"] == "fact")
        verb_n = len(items) - facts_n
        print(f"✅ 确认单已生成：{out}（补事实 {facts_n} 条 / 换动词 {verb_n} 条"
              f"{f' / 保留原句 {kept} 条' if kept else ''}，批次 {batch}）")
    else:
        print(f"✅ 确认单已生成：{out}（没有需要买家确认的句子；弱动词句均保留原句）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
