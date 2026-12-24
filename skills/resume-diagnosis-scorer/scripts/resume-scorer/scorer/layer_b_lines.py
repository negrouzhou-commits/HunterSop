"""B 层 LLM 判定 v3.7.0：规则接行 + LLM 逐行标注（规格 §三bis v3.7.0）。

与 v3.1 的区别：
    旧：模型自己从全文挑条目、拼折行、返回整句 → 过保序闸门。两个分母（B5 用规则切分），
        拼出的整句常过不了闸门，整轮作废（苏辉 3 轮全退化）。
    新：规则先接行（PDF 字坐标）并判出规则角色，逐行编号交给模型；模型按行号返回
        「先证据、后判定」。B1/B2/B4/B5 共用一份分母。模型只标事实，分数由规则算。

确定性：
    1. 多轮独立标注，逐行多数票；平票取从严（has_quant=false、weak、duty）。
    2. 校验：evidence 必须是该行原文子串；行号越界 / 重复作废；规则判为 contact 的行不采纳。
    3. 一轮作废行 > max(2, 15%·n) 视为异常剔除；全轮异常取最严一轮并降级 llm_partial。
    4. 缓存：同一份接行结果 → 同一提示词 → 命中缓存，重跑逐位一致。
"""
from __future__ import annotations

import os
import re
import unicodedata
from collections import Counter

from . import llm_client, sections
from .blocks import PROJECT, is_date_line, is_sublabel
from .blocks import annotate as block_annotate
from .facts import BFacts, LineFacts
from .layer_b import (
    LayerBResult,
    _merge_soft_wraps,
    evaluate_layer_b_offline,
    invented_numbers,
)
from .parser import ParsedResume
from .score_b import score_b

VOTES = max(1, int(os.environ.get("RESUME_LLM_VOTES", "3")))
BAND_GUARD = 0.05
B1_EDGES = [0.15, 0.30, 0.50]      # B1 分档线：<0.15 0 分 / ≤0.30 3 分 / ≤0.50 6 分 / >0.50 10 分
# 18 字下限原是规则侧防「把短标题 / 公司名当 bullet」的保险。模型已逐行判出角色，
# 短的成果句（「释放暂缓退税额约人民币3000万。」17 字）是真成果，不该被字数门槛滤掉。
MIN_BULLET = 8
SECTION_KINDS = {"work", "project", "education", "skill", "summary", "contact", "other"}
ROLES = ("achievement", "duty", "personal", "education", "certificate", "skill",
         "company", "heading", "summary", "other")
WORK_ROLES = {"achievement", "duty"}
_RULE_ROLE_HINT = {
    sections.WORK: "work", sections.CONTACT: "contact", sections.EDUCATION: "education",
    sections.CERTIFICATE: "certificate", sections.SKILL: "skill", sections.COMPANY: "company",
    sections.HEADING: "heading", sections.SUMMARY: "summary",
}

SYSTEM = (
    "你是中文简历的事实标注员。只做标注，不打分、不评价、不改写原文。"
    "只输出 JSON，不要解释，不要 Markdown 代码块。evidence 必须逐字复制该行原文的一段。"
)

USER = """下面是一份简历，已按行编号（L1、L2…）。每行后面的 [规则:xxx] 是规则引擎的初判，仅供参考，你可以不同意。

请对**每一个编号行**输出一条标注，字段顺序必须是：先 evidence，再 role，再其余字段。
- evidence：从该行原文里逐字复制、最能支撑你判定的一段（≤30 字）。
- role：achievement（写了做成什么 / 带来什么变化的工作或项目条目）、duty（只写职责或做了什么的工作或项目条目）、
  personal（姓名、联系方式、籍贯、求职意向、期望薪资等个人信息）、education（学校、学历、专业、在校经历）、
  certificate（证书、资质、认证）、skill（技能、工具、语言、兴趣清单）、company（公司名 / 职位 / 任职起止的头行）、
  heading（区块标题，如「工作经历」）、summary（个人简介、自我评价、定位标签）、other（以上都不是）。
  资历陈述（「拥有 10 年经验」）放在摘要或自评区时算 summary，不算 achievement。
- 仅当 role 是 heading 时，再给 section（这个区块属于哪一类事实）：
  work=工作经历 / 工作经验 / 实习经历、project=项目经历 / 项目经验、education=教育背景 / 学历、
  skill=技能 / 工具 / 语言、summary=个人简介 / 自我评价、contact=个人信息 / 联系方式、other=以上都不是。
- 仅当 role 是 achievement 或 duty 时，再给：
  has_quant（是否含可验证的量化结果：百分比、金额、人数、次数、倍数、时长、排名、中文数字或约数、「从 X 到 Y」；
             纯资源规模如「管理 10 人团队」也算；年限资历不算）、
  strength（strong=主导/搭建/重构/推动/落地/牵头/设计/创建等；weak=负责/参与/协助/配合/跟进/处理/支持/完成/维护等）、
  outcome（change=写清了带来的变化或结果；duty=只写做了什么）、
  verb（开头 1–3 个字的动词，没有就写 ""）、
  rewrite（仅当 outcome=duty 或 has_quant=false 时给，≤40 字改写方向，保留原业务动作，缺结果用「XX」占位，禁止编造数字）。

- 任何行（不限成果行）若有**明确的错别字**，再给 typo：{"wrong":"原文里写错的字或词","right":"正确写法"}，
  wrong 必须逐字来自该行，各 ≤4 字；拿不准就不给。标点、全半角、英文大小写不算错别字。

另外：
- idioms：简历中无事实支撑的套话（如「吃苦耐劳」「抗压能力强」），逐字复制，最多 5 条。
- summary：present（是否有摘要区块）、identity（写清身份或职位）、scale（写清量级，如年限、团队规模、业务规模）、
  direction（写清行业方向）、lines（摘要占几行）。

输出结构（严格照此，lines 必须覆盖全部编号行）：
{"lines":[{"evidence":"...","id":"L1","role":"heading","section":"work"},
          {"evidence":"...","id":"L5","role":"achievement","has_quant":true,"strength":"strong","outcome":"change","verb":"主导","rewrite":null}],
 "idioms":["..."],
 "summary":{"present":true,"identity":true,"scale":true,"direction":true,"lines":3}}

简历：
---
{numbered}
---
"""


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def build_lines(r: ParsedResume) -> list[dict]:
    """规则接行 + 规则角色，去空行后编号。B 层唯一的行集合。"""
    raw = [x.strip() for x in r.full_text.split("\n")]
    kinds = r.line_kinds
    if len(kinds) != len(raw):
        kinds = [sections.WORK] * len(raw)
    merged, mk, _coord = _merge_soft_wraps(raw, kinds, r.pdf_continuations)
    out = []
    for text, k in zip(merged, mk):
        t = text.strip()
        if not t:
            continue
        out.append({"id": f"L{len(out) + 1}", "text": t, "rule": k})
    return out


def _numbered(lines: list[dict]) -> str:
    return "\n".join(f"{x['id']} [规则:{_RULE_ROLE_HINT.get(x['rule'], 'other')}] {x['text']}"
                     for x in lines)


BATCH = 50     # 每次请求最多标注的行数：财税专家 149 行一次发送，输出过长触发网关 504


def _lines_shape_ok(obj: dict) -> bool:
    """v3.7.5 结构校验：lines 为非空列表、每项是含 id/role 的对象，summary（若有）为对象。

    不合格视同截断（llm_client 不缓存、加倍额度重试）。不检查覆盖率——漏标由 degraded 机制处理。
    """
    lines = obj.get("lines")
    if not isinstance(lines, list) or not lines:
        return False
    if not all(isinstance(x, dict) and x.get("id") and x.get("role") for x in lines):
        return False
    return "summary" not in obj or isinstance(obj.get("summary"), dict)


def _call_batched(lines: list[dict], nonce: str) -> dict:
    """按 BATCH 分批请求再合并。第一批带完整上下文说明，摘要判断只取第一批（摘要在简历开头）。"""
    if len(lines) <= BATCH:
        return llm_client.chat_json(SYSTEM, USER.replace("{numbered}", _numbered(lines)) + nonce,
                                    max_tokens=16000, check=_lines_shape_ok)
    merged: dict = {"lines": [], "idioms": [], "summary": {}}
    for k in range(0, len(lines), BATCH):
        part = lines[k:k + BATCH]
        out = llm_client.chat_json(SYSTEM, USER.replace("{numbered}", _numbered(part)) + nonce,
                                   max_tokens=16000, check=_lines_shape_ok)
        merged["lines"].extend(out.get("lines") or [])
        merged["idioms"].extend(out.get("idioms") or [])
        if k == 0 and isinstance(out.get("summary"), dict):
            merged["summary"] = out["summary"]
    return merged


def _annotate_once(lines: list[dict], nonce: str = "") -> dict:
    """一轮标注 + 校验。返回 {rows: {id: 标注}, idioms, summary, problems, degraded, conflicts}。"""
    by_id = {x["id"]: x for x in lines}
    out = _call_batched(lines, nonce)
    rows: dict[str, dict] = {}
    problems: list[str] = []
    conflicts = 0
    for row in (out.get("lines") or []):
        if not isinstance(row, dict):
            continue
        lid = str(row.get("id") or "").strip()
        if lid not in by_id:
            problems.append(f"行号越界已作废：{lid[:8]}")
            continue
        if lid in rows:
            problems.append(f"行号重复已作废：{lid}")
            continue
        src = by_id[lid]
        ev = str(row.get("evidence") or "").strip()
        if not ev or _norm(ev) not in _norm(src["text"]):
            problems.append(f"{lid} 证据非该行原文已作废：{ev[:16]}…")
            continue
        role = str(row.get("role") or "other").strip()
        if role not in ROLES:
            role = "other"
        if role in WORK_ROLES and src["rule"] == sections.CONTACT:
            # 硬格式以正则为准（项目原则 3）
            problems.append(f"{lid} 规则判为联系信息 / 日期区间，不采纳为成果")
            role = "personal"
        # 只统计「影响分母」的冲突：模型判成果、规则判非成果，且该行够长、会进分母。
        # 规则的 work 是兜底默认值（凡不认识的都归 work），模型把「所在部门：」「公司名」
        # 判成 other / company 是模型更准，不是需要人工复核的分歧（财税专家实测 60 行这类）。
        if role in WORK_ROLES and not sections.is_work(src["rule"]) and len(src["text"]) >= MIN_BULLET:
            conflicts += 1
        sec = str(row.get("section") or "").strip()
        rec = {**row, "role": role, "evidence": ev,
               "section": sec if (role == "heading" and sec in SECTION_KINDS) else ""}
        # v3.7.5 改写方向数字闸门：rewrite 只许「XX」占位，出现该行原文没有的数值即作废
        rw = str(row.get("rewrite") or "").strip()
        if rw:
            bad = invented_numbers(rw, src["text"])
            if bad:
                shown = "、".join(f"{x:g}" for x in sorted(bad)[:3])
                problems.append(f"{lid} 改写方向含原文没有的数字（{shown}），已作废")
                rec["rewrite"] = ""
        # v3.7.9 疑似错字（只提示、不计分）：wrong 须为该行原文子串、与 right 不同、各 ≤4 字
        ty = row.get("typo")
        rec["typo"] = None
        if isinstance(ty, dict):
            w, r_ = str(ty.get("wrong") or "").strip(), str(ty.get("right") or "").strip()
            if w and r_ and w != r_ and len(w) <= 4 and len(r_) <= 4 and _norm(w) in _norm(src["text"]):
                rec["typo"] = (w, r_)
            elif w or r_:
                problems.append(f"{lid} 疑似错字不在原文或格式不符，已丢弃：{w[:6]}→{r_[:6]}")
        rows[lid] = rec
    # 异常计数每行只算一次：证据不合格的行已体现在 missing（没有有效标注），
    # 这里只另计行号越界 / 重复这类「多出来的坏标注」
    hard = sum(1 for p in problems if "越界" in p or "重复" in p)
    n = len(lines)
    summary = out.get("summary") if isinstance(out.get("summary"), dict) else {}
    full_text = "\n".join(x["text"] for x in lines)
    idioms = []
    for ph in (out.get("idioms") or [])[:5]:
        ph = str(ph or "").strip()
        if len(ph) >= 3 and _norm(ph) in _norm(full_text):
            idioms.append(ph)
        elif ph:
            problems.append(f"套话非原文已作废：{ph[:12]}…")
    missing = n - len(rows)
    return {
        "rows": rows, "idioms": idioms, "summary": summary, "problems": problems,
        "conflicts": conflicts, "missing": missing,
        "degraded": hard + missing > max(2, 0.15 * n),
    }


def _vote(vals: list, strict):
    """多数票；平票取 strict（从严值）。"""
    vals = [v for v in vals if v is not None]
    if not vals:
        return strict
    c = Counter(vals).most_common()
    top = [v for v, k in c if k == c[0][1]]
    return strict if (len(top) > 1 and strict in top) else top[0]


def _merge_rounds(lines: list[dict], runs: list[dict]) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for x in lines:
        lid = x["id"]
        got = [r["rows"][lid] for r in runs if lid in r["rows"]]
        if not got:
            continue
        role = _vote([g["role"] for g in got], "other")
        rec = {"role": role, "text": x["text"],
               "section": (_vote([g.get("section") or "" for g in got], "") if role == "heading" else ""),
               "evidence": next((g["evidence"] for g in got if g["role"] == role), got[0]["evidence"])}
        # v3.7.9：疑似错字须在过半轮次里给出同一「原字→改字」才采信，压低误报
        tys = Counter(g.get("typo") for g in got if g.get("typo"))
        top_ty = tys.most_common(1)[0] if tys else None
        rec["typo"] = top_ty[0] if top_ty and top_ty[1] * 2 > len(runs) else None
        if role in WORK_ROLES:
            facts = [g for g in got if g["role"] in WORK_ROLES] or got
            rec["has_quant"] = _vote([bool(g.get("has_quant")) for g in facts], False)
            rec["strength"] = _vote([g.get("strength") if g.get("strength") in ("strong", "weak") else None
                                     for g in facts], "weak")
            rec["outcome"] = _vote([g.get("outcome") if g.get("outcome") in ("change", "duty") else None
                                    for g in facts], "duty")
            rec["verb"] = next((str(g.get("verb") or "") for g in facts if g.get("verb")), "")
            rec["rewrite"] = next((str(g.get("rewrite") or "") for g in facts if g.get("rewrite")), "")
        merged[lid] = rec
    return merged


_DATE_ROLE_KEEP = {"education", "heading", "contact", "other", "personal"}


def fix_date_roles(rows: dict) -> dict:
    """纯日期行不该被判成 company / 成果 / 职责 / 技能 / 证书 / 个人信息。

    2026-11-23 抽查（黄勇 L38、财税 L14 等）：LLM 把「2020-09 至 2020-11」判成 company。
    日期行不进任何评分项，所以这里做确定性纠正为 other；不改提示词、不重新判定、不影响分数。
    教育块里的日期（如毕业时间）保留 education。
    """
    for rec in rows.values():
        if rec.get("role") not in _DATE_ROLE_KEEP and is_date_line(rec.get("text", "")):
            rec["role"] = "other"
    return rows


_META_ROLES = {"company", "heading", "certificate", "other"}


def normalize_meta_roles(rows: dict, lines: list[dict]) -> dict:
    """字段/子标签与项目块头部不是「区块标题/公司头/证书」，统一纠正为 other。

    2026-11-23 抽查：黄勇 L15「工作内容：」、财税「职责业绩：/项目描述：/项目业绩：」
    被判 heading；项目名/字段被判 company/certificate。它们都不进评分项，纠正为 other
    可让最终角色与区块语义一致；只改非工作角色，不动 achievement/duty，分数不变。
    """
    block_map = {r.id: r for r in block_annotate(lines)}
    for lid, rec in rows.items():
        text = rec.get("text", "")
        if is_sublabel(text):
            rec["role"] = "other"
            continue
        b = block_map.get(lid)
        if b and b.block == PROJECT and not b.heading and rec.get("role") in _META_ROLES:
            rec["role"] = "other"
    return rows


def annotate(lines: list[dict]) -> BFacts:
    """多轮标注 + 逐行投票。全部失败才抛 LLMError（由上层直接报错，不回落离线）。"""
    from concurrent.futures import ThreadPoolExecutor

    runs, fails = [], []

    def _one(i: int) -> dict:
        # 每轮固定标记：各轮提示词不同（避免三轮命中同一缓存、等于只跑一轮），
        # 但同一轮每次重跑提示词相同 → 全部命中缓存，重跑逐位一致（v3.7.1，旧实现用随机 uuid，
        # 第 2、3 轮永远不命中缓存，重跑结果随轮次成败漂移）
        nonce = "" if i == 0 else f"\n\n<!-- round{i} -->"
        return _annotate_once(lines, nonce)

    with ThreadPoolExecutor(max_workers=VOTES) as ex:
        for fu in [ex.submit(_one, i) for i in range(VOTES)]:
            try:
                runs.append(fu.result())
            except llm_client.LLMError as e:
                fails.append(str(e))
            except Exception as e:  # noqa: BLE001
                fails.append(f"{type(e).__name__}: {e}")
    if not runs:
        raise llm_client.LLMError(fails[0] if fails else "无有效判定轮次")

    usable = [r for r in runs if not r["degraded"]]
    dropped = [r for r in runs if r["degraded"]]
    all_degraded = not usable
    if all_degraded:
        # v3.6.9 口径：全轮异常取最严一轮（成果行中含量化最少；并列取覆盖行更多的一轮）
        def _q(r):
            return sum(1 for v in r["rows"].values() if v["role"] in WORK_ROLES and v.get("has_quant"))
        usable = sorted(dropped, key=lambda r: (_q(r), -len(r["rows"])))[:1]
    rows = _merge_rounds(lines, usable)
    fix_date_roles(rows)
    normalize_meta_roles(rows, lines)
    rep = usable[0]
    return BFacts(
        lines=[LineFacts(id=lid, text=x["text"], role=x["role"], evidence=x.get("evidence", ""),
                         has_quant=bool(x.get("has_quant")), strength=x.get("strength", ""),
                         outcome=x.get("outcome", ""), verb=x.get("verb", ""),
                         rewrite=x.get("rewrite", ""), typo=x.get("typo"),
                         section=x.get("section", ""))
               for lid, x in rows.items()],
        idioms=max((r["idioms"] for r in usable), key=len, default=[]),
        summary=next((r["summary"] for r in usable if r["summary"]), {}),
        problems=rep["problems"],
        conflicts=rep["conflicts"],
        votes=len(usable),
        degraded_rounds=len(dropped),
        all_degraded=all_degraded,
        round_quant=[sum(1 for v in r["rows"].values() if v["role"] in WORK_ROLES and v.get("has_quant"))
                     for r in runs],
    )


def _band(value: float, edges: list[float]) -> int:
    idx = sum(1 for e in edges if value >= e)
    nearest = min(edges, key=lambda e: abs(value - e))
    if abs(value - nearest) < BAND_GUARD and value >= nearest:
        return max(0, idx - 1)
    return idx


def judge_b_lines(r: ParsedResume) -> LayerBResult:
    """B 层 LLM 判定入口：取事实（逐行标注）→ 交给纯函数 score_b 算分。

    非语义项（B6/B8/B9/B10/B11）仍由规则判定，作为 base_items 传入。"""
    base = evaluate_layer_b_offline(r)
    facts = annotate(build_lines(r))
    base.facts = facts
    return score_b(facts, base.items)
