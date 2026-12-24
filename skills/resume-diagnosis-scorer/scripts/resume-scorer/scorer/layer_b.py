"""B 层判定：内容质量 43 分，LLM 逐项判定（JSON 结构化输出）+ 人工复核位。

D-20261109-04 修正 incorporated：
- 漂移控制：温度 0 + 判定锚定示例 + 每项独立 prompt
- 复核位：B1/B2/B4 三项输出"改写前后对照"，标记 needs_review=True 的项必须人工复核
- 离线启发式：只在 --offline 链路调试时使用；交付口径的 B 层语义判定走 layer_b_lines（LLM 不可用即报错）
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import registry as _reg
from .items import ratio_passed
from .parser import ParsedResume

WEAK_VERBS = ["负责", "参与", "协助", "配合", "跟进", "参加了", "处理"]
BUZZWORDS = [
    "吃苦耐劳", "团队合作能力强", "抗压能力强", "执行力强",
    "沟通能力强", "学习能力强的", "责任心强", "踏实肯干", "性格开朗",
]
QUANT_RE = re.compile(
    r"(\d+(\.\d+)?\s*[%％]|[一二三四五六七八九十百千\d]+\s*"
    r"(万|k|K|人|次|倍|天|周|月|年|个|家|单|款|w|W|名|位|份|台|间|篇|元|美元|小时|分钟|秒|项|场|字))"
)

# v3.6.5 资历陈述（只用于绿标呈现，不动计分）：「招行14年的工作经历」「5 年以上管理经验」
# 「从业 10 年」说的是「我有多少年」，不是「我做成了什么」，不该打 ✓ 量化达标。
_SENIORITY_RE = re.compile(
    r"([一二三四五六七八九十\d]+\s*年(?:以上|多)?\s*(?:的)?\s*"
    r"(?:[一-鿿]{0,6})?(?:经验|经历|工作经历|从业经历)"
    r"|(?:从业|工作|任职|深耕|就职)\s*(?:了)?\s*[一二三四五六七八九十\d]+\s*年(?:以上|多)?)")


def is_seniority_only(text: str) -> bool:
    """句中的数量词是否全是资历年限（去掉资历短语后不再含量化）。"""
    if not _SENIORITY_RE.search(text):
        return False
    return not QUANT_RE.search(_SENIORITY_RE.sub("", text))


_CLIP_CUT = "；;。，,、！？!?）)」』】"
_PAIRS = {"「": "」", "『": "』", "【": "】", "（": "）", "(": ")", "“": "”"}


def clip_phrase(text: str, limit: int = 40) -> str:
    """改写方向截断（v3.6.7）：只在完整短语边界截，不切断引号/括号。

    旧实现硬截 [:40]，苏辉多张卡停在「回答「」，引号里的内容整个丢了。
    做法：不超长原样返回；超长时在 limit 内找最后一个分隔符截断，
    截断处不能落在未闭合的引号/括号里；找不到合格边界时退到未闭合引号之前。
    """
    t = (text or "").strip()
    if len(t) <= limit:
        return t

    def _open_at(i: int) -> int:
        """t[:i] 中最后一个未闭合开引号的位置，没有返回 -1。"""
        stack: list[int] = []
        for j, ch in enumerate(t[:i]):
            if ch in _PAIRS:
                stack.append(j)
            elif stack and ch == _PAIRS[t[stack[-1]]]:
                stack.pop()
        return stack[0] if stack else -1

    for i in range(limit, 0, -1):
        if t[i - 1] in _CLIP_CUT and _open_at(i) < 0:
            return t[:i].rstrip("；;，,、") + "…"
    o = _open_at(limit)
    cut = o if o > 0 else limit
    return t[:cut].rstrip("；;，,、 ") + "…"


# v3.7.5 改写方向数字闸门（规格 §三bis v3.7.5，项目原则 2「不编数字」）
_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_BIG = {"万": 10_000, "亿": 100_000_000}
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?|[零〇一二两三四五六七八九十百千万亿]+")


def _cn_to_num(t: str) -> float | None:
    """中文数字转数值：「三十」30、「两百」200、「一万五千」15000；纯单位（「万」）返回 None。"""
    if not any(ch in _CN_DIGIT or ch in _CN_UNIT for ch in t):
        return None
    total, section, num = 0, 0, 0
    for ch in t:
        if ch in _CN_DIGIT:
            num = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            section += (num or 1) * _CN_UNIT[ch]
            num = 0
        elif ch in _CN_BIG:
            total += (section + num) * _CN_BIG[ch]
            section, num = 0, 0
    return float(total + section + num)


def numbers_in(text: str) -> set[float]:
    """抽出文本里的全部数值（阿拉伯 / 中文；「3万」按 30000、「1.5亿」按 150000000 规范化）。"""
    import unicodedata as _ud
    t = _ud.normalize("NFKC", text or "")
    out: set[float] = set()
    for m in _NUM_RE.finditer(t):
        tok = m.group(0)
        if tok[0].isdigit():
            try:
                val = float(tok.replace(",", ""))
            except ValueError:
                continue
            nxt = t[m.end():m.end() + 3].lstrip()[:1]     # 「2 万」「3,000 万元」：单位前可有空格
            if nxt and nxt in _CN_BIG:
                out.add(val * _CN_BIG[nxt])
            out.add(val)
        else:
            val = _cn_to_num(tok)
            if val is not None:
                out.add(val)
    return out


_NEGATION_RE = re.compile(r"(无|不|未|没有|杜绝|避免)")


def invented_numbers(rewrite: str, source: str) -> set[float]:
    """改写里出现、原文里没有的数值（原文出现过的年份 / 序号等照常放行）。

    「零」单独处理：原文写了否定（「确保不逾期」「在任期间无坏账」），改写成「零逾期」是同义复述，放行；
    原文没有否定却写「零差错」「零补税」，是凭空断言结果，按编造处理（v3.7.5 真实语料实测 6 例）。
    """
    bad = numbers_in(rewrite) - numbers_in(source)
    if 0.0 in bad and _NEGATION_RE.search(source or ""):
        bad.discard(0.0)
    return bad


def b5_length_score(lengths: list[int]) -> tuple[int, str]:
    """B5 bullet 长度（v3.7.7，用户拍板）：超长（>60）或过短（<20）占比分档。

    ≤10% → 3、≤25% → 2、≤50% → 1、>50% → 0。返回 (分, 判定依据)。
    旧实现「每条超长扣 1」让条目多的简历吃亏：44 条里 6 条超长就 0 分。
    """
    n = len(lengths)
    if not n:
        return 0, "未检测到成果条目，长度判定未测"
    long_n = sum(1 for x in lengths if x > 60)
    short_n = sum(1 for x in lengths if x < 20)
    ratio = (long_n + short_n) / n
    score = 3 if ratio <= 0.10 else (2 if ratio <= 0.25 else (1 if ratio <= 0.50 else 0))
    return score, (f"{long_n} 条超过 60 字、{short_n} 条不足 20 字，"
                   f"共占 {long_n + short_n}/{n} 条（{ratio:.0%}）")


def skill_grouping(r: ParsedResume) -> tuple[int, str]:
    """B8 技能分组（v3.7.13，用户拍板）：技能区块内 ≥2 行 → 2；1 行 → 1；无技能区块 → 0。

    技能区块 = 作用域为 skill 的区块标题（PDF 用 v3.6.13 版式标题识别）之后、到下一个标题之前的非空行。
    旧实现只认正文「技能：」字样，12 份语料全部判 1 分，分组的拿不到 2、没写的白拿 1。
    """
    from . import sections as SEC
    lines = r.full_text.split("\n")
    kinds = r.line_kinds
    layout = {}
    if r.pdf_blocks and len(r.pdf_blocks) == len(lines):
        layout = SEC.layout_headings(r.pdf_blocks)
    best_title, best_body = "", []
    i = 0
    while i < len(lines):
        if kinds[i] == SEC.HEADING:
            scope = layout.get(i) if i in layout else SEC._heading_scope(lines[i])
            if scope == SEC.SKILL:
                body = []
                j = i + 1
                while j < len(lines) and kinds[j] != SEC.HEADING:
                    if lines[j].strip():
                        body.append(lines[j].strip())
                    j += 1
                if len(body) > len(best_body):
                    best_title, best_body = lines[i].strip(), body
                i = j
                continue
        i += 1
    if not best_title:
        return 0, "未检测到技能区块"
    if len(best_body) >= 2:
        return 2, f"技能区块「{best_title[:12]}」分 {len(best_body)} 行呈现"
    if len(best_body) == 1:
        return 1, f"技能区块「{best_title[:12]}」只有一行长串"
    return 0, f"技能区块「{best_title[:12]}」下没有内容"


# 职级词表（原 map10.TITLE_LEVEL，v2.2 下沉至 L1 供 B11 使用）
TITLE_LEVEL: list[tuple[str, int]] = [
    (r"首席|CPO|CEO|CTO|COO|VP|副总裁", 9),
    (r"总监", 7),
    (r"负责人|Head", 6),
    (r"高级经理|高级产品经理|资深", 5),
    (r"经理", 4),
    (r"主管|组长|Team Lead", 3),
    (r"专员|助理|实习生", 2),
]
# 首屏「方向」要素的领域词表（原 map10.hook_score 的产品岗专用正则，v2.2 泛化）
DOMAIN_WORDS = [
    "AI", "大模型", "算法", "SaaS", "PaaS", "供应链", "电商", "金融", "医疗", "教育",
    "政务", "G端", "B端", "C端", "跨境", "出海", "增长", "私域", "制造", "物流",
    "游戏", "内容", "广告", "支付", "风控", "数据平台", "云",
]
ROLE_WORDS = ["经理", "总监", "负责人", "工程师", "专员", "主管", "设计师", "分析师", "架构师", "顾问"]


def _hook_elements(r: ParsedResume) -> tuple[int, str]:
    """首屏（前 3 段）是否写清「身份 + 量级 + 方向」三要素，返回 (命中数, 缺失说明)。"""
    head = "\n".join(r.paragraphs[:3]) or r.full_text[:200]
    has_id = any(w in head for w in ROLE_WORDS)
    has_scale = bool(re.search(r"\d{1,2}\s*年|\d+\s*人|\d+\s*亿|\d+\s*万|\d+\s*[%％]", head))
    has_dir = any(w in head for w in DOMAIN_WORDS)
    missing = [n for n, v in (("身份", has_id), ("量级", has_scale), ("方向", has_dir)) if not v]
    return sum([has_id, has_scale, has_dir]), ("缺" + "、".join(missing) if missing else "三要素齐备")


# B11 经历区间（v3.6.2，规格 §三bis）：起 YYYY[.年/-]MM? → 止 YYYY[.年/-]MM? | 至今
# 月份允许 PDF 拆开的数字「1 0 月」
_YM = r"((?:19|20)\d{2})\s*(?:[./\-年]\s*(\d(?: ?\d)?)\s*月?)?\s*年?"
_RANGE_RE = re.compile(
    _YM + r"\s*[—–\-~至]+\s*(?:" + _YM + r"|(至今|现在|今|Present|Now))", re.IGNORECASE)


def _work_intervals(full_text: str, today: tuple[int, int]) -> list[tuple[int, int]]:
    """抽工作/项目经历区间，返回 [(起始月序, 结束月序)]，月序 = 年*12+(月-1)。

    教育区间不算：所在区块是教育，或同一行含学历词（本科/大学/…）。
    缺月份时起始取 1 月、结束取 12 月——宁可把间隔算小，不制造假空窗。
    """
    from . import sections as SEC
    scope = SEC.WORK
    out: list[tuple[int, int]] = []
    import unicodedata
    for raw in full_text.split("\n"):
        # PDF 字体映射会吐 CJK 部首变体（「⾄今」≠「至今」），与 sections 同样先 NFKC
        line = unicodedata.normalize("NFKC", raw)
        h = SEC._heading_scope(line)
        # 只有纯标题行才切作用域：双栏 PDF 侧栏的「学历：专科」会被认成教育标题，
        # 把后面整段工作经历连坐成教育（实测邹旺泉语料漏掉 2014–2018 一段，造出 4 年假空窗）
        if h is not None and not re.search(r"[:：]\s*\S", line):
            scope = h
            continue
        if scope == SEC.EDUCATION or SEC._EDU_RE.search(line):
            continue
        for m in _RANGE_RE.finditer(line):
            sy, sm, ey, em, now = m.groups()
            sm = sm.replace(" ", "") if sm else sm
            em = em.replace(" ", "") if em else em
            # 月序 = 年*12 + (月-1)，整除 12 即回到年份
            start = int(sy) * 12 + (int(sm) - 1 if sm and 1 <= int(sm) <= 12 else 0)
            if now:
                end = today[0] * 12 + today[1] - 1
            else:
                end = int(ey) * 12 + (int(em) - 1 if em and 1 <= int(em) <= 12 else 11)
            if end >= start:
                out.append((start, end))
    return out


def _merged_gaps(intervals: list[tuple[int, int]]) -> list[int]:
    """区间并集后，相邻两段「上一段结束 → 下一段开始」的间隔月数（重叠/并行不算空窗）。"""
    merged: list[list[int]] = []
    for s, e in sorted(intervals):
        if merged and s <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [merged[i + 1][0] - merged[i][1] - 1 for i in range(len(merged) - 1)]


def _b11_career_signal(r: ParsedResume, today: tuple[int, int] | None = None) -> BItem:
    """履历信号：空窗 / 职级走势 / 经历覆盖，各 1 分。

    这三项衡量的是「履历事实本身」，与「文档是否可被机器解析」无关，
    因此归入内容质量层（B），不再占据 A 层可解析性的分值。

    未测项一律记 None 而非 1：v2.2 之前「识别不到头衔」会给满分，
    等于「没证据也算过关」，实测出现「0 段头衔 → 职级叙事 10/10」的假阳性。
    未测项不计分、不做等比折算，map10 里显示「未测」，由人工补判。
    """
    text, notes = r.full_text, []
    subs: dict[str, int | None] = {}
    if today is None:
        import datetime as _dt
        _t = _dt.date.today()
        today = (_t.year, _t.month)
    intervals = _work_intervals(text, today)

    # 1) 空窗（v3.6.2）：区间并集后「上一段结束 → 下一段开始」≥24 个月。
    #    旧实现对全文年份去重后求差，连续在职 2015–2019 / 2019–至今 也被判空窗 4 年，
    #    且教育年份混入。
    gaps = _merged_gaps(intervals)
    if not intervals:
        subs["gap"] = None                             # 没有可解析的经历区间 → 无从判空窗
        notes.append("未提取到经历起止区间，空窗未测")
    elif any(g >= 24 for g in gaps):
        subs["gap"] = 0
        notes.append(f"疑似空窗 {max(gaps) / 12:.1f} 年（上一段结束到下一段开始）")
    else:
        subs["gap"] = 1
        notes.append(f"未见明显空窗（{len(intervals)} 段经历区间）")

    # 2) 职级走势：按「头衔所在行的起始时间」排序后比较，不依赖文档顺序
    #    v2.2 修正：原实现按文档出现顺序比较，遇到非倒序简历（A9 会同时报「未按倒序」）
    #    就会把「早期高职位排在后面」误判成职级回落，12 份同名简历全部误报 0 分。
    seq: list[tuple[str, int, tuple[int, int] | None]] = []
    for p_ in r.paragraphs[:160]:
        if len(p_) >= 60:
            continue
        level = next((lv for pat, lv in TITLE_LEVEL if re.search(pat, p_)), None)
        if level is None:
            continue
        m_date = re.search(r"(20\d{2})\s*[.\-/年]\s*(\d{1,2})", p_)
        when = (int(m_date.group(1)), int(m_date.group(2))) if m_date else None
        seq.append((p_.strip()[:16], level, when))
    dated = [x for x in seq if x[2]]
    if len(dated) >= 2:
        ordered = sorted(dated, key=lambda x: x[2], reverse=True)   # 近 → 远
        basis_note = "按起始时间排序"
    else:
        ordered = seq
        basis_note = "无起始时间，按文档顺序"
    dedup: list[tuple[str, int, tuple[int, int] | None]] = []
    for x in ordered:
        if not dedup or dedup[-1][1] != x[1]:
            dedup.append(x)
    drops = [
        f"「{dedup[i-1][0]}」→「{dedup[i][0]}」"
        for i in range(1, len(dedup))
        if dedup[i - 1][1] < dedup[i][1] - 1          # 越往后越早，级别反而更高
    ]
    if len(dedup) < 2:
        subs["ladder"] = None                          # 无法判定 → 未测，不许按满分计
        notes.append(f"仅识别到 {len(dedup)} 段头衔，职级走势未测")
    elif drops:
        subs["ladder"] = 0
        notes.append(f"职级回落（{basis_note}）：" + "；".join(drops[:2]))
    else:
        subs["ladder"] = 1
        notes.append(f"职级无回落（{basis_note}）")

    # 3) 经历覆盖：自称 N 年 vs 最早经历年份
    m = re.search(r"(\d{1,2})\s*年(?:以上)?(?:产品|工作|从业|互联网|运营|研发|设计)?经验", text)
    if not m or not intervals:
        subs["coverage"] = None                        # 无自称年限或无经历区间 → 无从比对，未测
        notes.append("未识别年限自称，覆盖度未测" if not m else "未提取到经历起止区间，覆盖度未测")
    else:
        # v3.6.2：最早工作区间起始年 → 诊断当年（原写死 2026，且混入教育年份）
        earliest = min(s for s, _ in intervals) // 12
        claim, span = int(m.group(1)), today[0] - earliest
        if span / max(claim, 1) >= 0.75:
            subs["coverage"] = 1
            notes.append(f"自称 {claim} 年，最早 {earliest}，覆盖完整")
        else:
            subs["coverage"] = 0
            notes.append(f"自称 {claim} 年，最早 {earliest}（仅覆盖 {span} 年，前段偏薄）")

    measured = [v for v in subs.values() if v is not None]
    # 未测项不计分（宁可少给，不伪造满分）；也不等比折算——只测出 1 项时折算等于
    # 让这一个信号扛三倍权重，实测会重新造出「一项通过 = 满分」的假阳性。
    score = sum(measured)
    if len(measured) < 3:
        notes.append(f"（{len(measured)}/3 项可测，未测项不计分，需人工补判）")
    fix = ""
    if score < 3:
        fix = "空窗期补一句在做什么；早期经历至少写到年份与职位；职级回落时用一句话说明是主动选择（转岗/深耕）"
    return BItem("B11", "履历信号", score, 3, "；".join(notes), fix,
                 needs_review=True, subs=subs)


@dataclass
class BItem:
    code: str
    name: str
    score: int
    max_score: int
    evidence: str        # 命中原文
    suggestion: str      # 整改建议
    before_after: str = ""   # B1/B2/B4：改写对照
    needs_review: bool = False  # 人工复核标记
    subs: dict = field(default_factory=dict)  # 复合项的子信号得分（如 B11 的 gap/ladder/coverage）

    @property
    def passed(self) -> bool:            # 统一读接口（scorer/items.py）
        return ratio_passed(self.score, self.max_score)


# ---------------------------------------------------------------- 分值契约
# 三层分值契约：A 32 + B 43 + C 25 = 100。
# B 层 10 项之和必须恒等于 43，改任何一项 max 都必须同步重配其余项。
# 下方 assert 在 import 时校验，避免「标称 40、实测 45」的口径漂移复发。
def b4_score(duty: int) -> int:
    """B4 档位（v3.7.17 吸收 B2）：满分 10，每条「只写职责且无量化」扣 2，≥5 条即 0。"""
    return 10 if duty == 0 else max(0, 10 - 2 * min(duty, 5))


B_MAX_TOTAL = 43

# 分值与名称来源：scorer/registry.py（唯一声明处）
B_SPEC: list[dict] = [{"code": d.code, "name": d.name, "max": d.max} for d in _reg.layer("B")]

_SPEC_SUM = sum(s["max"] for s in B_SPEC)
assert _SPEC_SUM == B_MAX_TOTAL, (
    f"B 层分值口径错误：{len(B_SPEC)} 项之和 {_SPEC_SUM} ≠ 标称 {B_MAX_TOTAL}。"
    f"改单项 max 时必须同步调整其余项，保持总和 43（A32+B43+C25=100）。"
)

# 与全局口径快照交叉校验：防止「改了本文件、忘了 version.py」造成两处标称不同步
from . import version as _v

assert _v.B_MAX_TOTAL == B_MAX_TOTAL and _v.B_ITEM_COUNT == len(B_SPEC), (
    f"B 层与 version.py 口径不一致：本文件 {B_MAX_TOTAL}/{len(B_SPEC)} 项，"
    f"version.py {_v.B_MAX_TOTAL}/{_v.B_ITEM_COUNT} 项"
)


@dataclass
class Finding:
    """逐条批注结论：稿件中心呈现的最小单元。

    text 必须是简历原文的保序子序列（允许空白差异），批注稿靠它把药丸挂回原句；
    挂不回原句的结论不允许悄悄丢失，由呈现层兜底收进「整页批注」。
    """
    text: str
    pills: list[str] = field(default_factory=list)  # 病名（红/黄药丸）
    fix: str = ""          # 改写方向（一行）
    rewrite: str = ""      # 改写示范（LLM 模式才有）
    good: bool = False     # 达标条目（绿标：含可验证量化且非弱动词开头）


@dataclass
class LayerBResult:
    items: list[BItem] = field(default_factory=list)
    total: int = 0
    max_total: int = B_MAX_TOTAL
    judge_mode: str = "offline_heuristic"   # llm / offline_heuristic
    findings: list[Finding] = field(default_factory=list)  # 逐条批注（稿件中心呈现用）
    project_hint: str = ""   # 「项目经验」栏诊断提示（不计分，2026-11-18 用户拍板）
    facts: object = None     # BFacts（LLM 判定时才有；离线为 None）

    @property
    def review_items(self) -> list[BItem]:
        return [i for i in self.items if i.needs_review]


# ---------------------------------------------------------------- prompt 链
# v3.7.12：旧「每项一个 prompt、模型直接打分」的 B_ANCHORS / build_b_prompt / call_llm_judge 已删除
# （违反项目原则 3；v3.7.0 起语义判定在 layer_b_lines，按行号标事实、规则算分）。


# ---------------------------------------------------------------- 离线启发式兜底
_BULLET_MARK = ("·", "•", "-", "*", "▪", "◦", "‣")
_NOT_BULLET_RE = re.compile(
    r"(20\d{2}\s*[./\-年]\s*\d{1,2}\s*[—–\-~至]|"      # 日期区间行：2021/11 — 至今
    r"\d{11}|[\w.+-]+@[\w-]+\.\w+|"                     # 手机号 / 邮箱
    r"[📍💼💰🎓]|期望薪资|到岗|求职意向)"                # 求职标签行
)


_WRAP_END_RE = re.compile(r"[。；！？.!?;]\s*$")
_ITEM_START_RE = re.compile(r"^\s*(?:[•·▪◦‣\-*●○■□➢►]|\d{1,2}\s*[.．、)）])")


def _disp_width(s: str) -> int:
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s.strip())


def _merge_soft_wraps(lines: list[str], kinds: list[str],
                      cont: list[bool] | None = None) -> tuple[list[str], list[str], list[bool]]:
    """把 PDF 版面硬折行接回一条（v3.6.6，规格 §三bis）。

    只在「两行都是 work + 上一行排满且没句末标点 + 下一行不是新条目」时接，最多 3 行。
    排满 = 显示宽度 ≥ 本份最宽行的 85%：没排满的行是作者自己断的，不接。
    返回 (行, 角色, 是否按坐标接回)，合并后变短，只供 work_bullets 内部使用。
    有字坐标时不设 3 行 / 160 字上限（v3.6.11）：上限只是宽度推断的保险。
    """
    from . import sections
    widths = [_disp_width(x) for x in lines]
    # 排满一行：既要接近本份最宽行，也要有绝对宽度（≥60，约 30 个汉字）——
    # 短行版式里各行宽度相近，只看相对宽度会把独立短句串成一条（契约夹具实测）
    full = max(max(widths, default=0) * 0.85, 60)
    # 标题与联系/日期行永远不参与合并；其余角色允许作为折行的一段——
    # 被折断的上半句常因含「熟悉」「公司」等词被单行判成 skill/company（苏辉实测）
    hard = lambda k: k.startswith("heading") or k == sections.CONTACT
    out_l: list[str] = []
    out_k: list[str] = []
    out_c: list[bool] = []          # 是否按字坐标接回的整条（work_bullets 豁免 160 字上限）
    i = 0
    while i < len(lines):
        cur, n = lines[i], 1
        # v3.6.11：有字坐标时整条接回，不设行数 / 字数上限——上限是宽度推断的保险，
        # 坐标判定可靠时反而会把一条 7 行的经历从句中切成三截（余婷语料，用户核对发现）
        max_n = 12 if cont is not None else 3
        while (n < max_n and i + n < len(lines) and not hard(kinds[i])
               and not hard(kinds[i + n]) and lines[i + n].strip()
               and (cont[i + n] if cont is not None else (
                   widths[i + n - 1] >= full and not _WRAP_END_RE.search(lines[i + n - 1])
                   and not _ITEM_START_RE.match(lines[i + n])))
               and any(sections.is_work(kinds[j]) for j in range(i, i + n + 1))
               and (cont is not None or len(cur.strip()) + len(lines[i + n].strip()) <= 160)):
            # 接完超过 bullet 上限（160 字）的是成段叙述，不是被折断的一条，不接
            cur = cur.rstrip() + lines[i + n].strip()
            n += 1
        k = kinds[i]
        if n > 1:
            # 接成整句后重新判角色：句子变长、带句末标点，元信息词表不再误命中
            k = sections.classify_line(cur, sections.WORK)
            k = sections.HEADING if k.startswith("heading:") else k
        out_l.append(cur)
        out_k.append(k)
        out_c.append(n > 1 and cont is not None)
        i += n
    return out_l, out_k, out_c


def work_bullets(r: ParsedResume, *, scope_filter: bool = True) -> list[str]:
    """取「工作/项目成果条目」，两种判定模式共用同一份分母。

    为什么要从 full_text 按行切而不是只用 paragraphs：
    - docx 有时整份简历排在一个大表格里（实测法务简历 6 个段落全是姓名/地址，
      工作内容全在 1 个表格单元格内、以 \\n 分行），只看 paragraphs 会得到 0 条 bullet；
    - PDF 流式解析的段落本身就是折行块，行切法与段落等价。
    full_text 由解析层按阅读顺序拼接，行覆盖三种来源，是唯一稳定入口。

    v3.5 区块作用域：默认按 ``ParsedResume.line_kinds`` 只留 work 行，
    证书/教育/技能/公司信息/联系方式/区块标题/个人定位标签一律不进分母。
    计分（B1/B2/B4/B5）与逐条 findings 共用本函数结果，杜绝
    「显示层过滤、计分照旧」的口径漂移。``scope_filter=False`` 保留旧口径，
    仅供 A/B 对照与契约回归使用，不参与出分。

    清洗只剔肉眼可辨的非 bullet 行（日期区间、联系方式、求职标签），不做语义判断。
    """
    from . import sections

    lines = [x.strip() for x in r.full_text.split("\n")]
    kinds = r.line_kinds if scope_filter else [sections.WORK] * len(lines)
    if len(kinds) != len(lines):          # 防御：分类结果异常时不静默错行
        kinds = [sections.WORK] * len(lines)
        r.parse_warnings.append("line_kinds 与 full_text 行数不齐，已退回不过滤口径")
    # v3.6.10：PDF 有字坐标时按坐标判续行；docx / 无坐标时退回宽度推断
    cont = r.pdf_continuations if scope_filter else None
    lines, kinds, coord = _merge_soft_wraps(lines, kinds, cont)
    out: list[str] = []
    for p, kind, by_coord in zip(lines, kinds, coord):
        if scope_filter and not sections.is_work(kind):
            continue
        if not p:
            continue
        body = p.lstrip("".join(_BULLET_MARK) + " ").strip()
        # v3.6.11：按字坐标接回的整条是一条真实经历，超长也留在分母，由 B5 提示拆分
        if len(body) < 18 or (len(body) > 160 and not by_coord):
            continue
        if _NOT_BULLET_RE.search(body):
            continue
        if body in out:
            continue
        out.append(body)
    return out


def _heuristic_bullets(r: ParsedResume) -> list[str]:
    return work_bullets(r)


def _ba(before: str, after: str, limit: int = 50) -> str:
    """改写对照统一格式：before 贴简历原句（截断），after 为改写目标模板。"""
    b = before.strip()
    if len(b) > limit:
        b = b[:limit] + "…"
    return f"「{b}」→「{after}」"


def evaluate_layer_b_offline(r: ParsedResume) -> LayerBResult:
    """无 LLM 时的链路调试判定。⚠️ 交付口径：仅调试用，正式报告必须走 LLM 判定。"""
    res = LayerBResult(judge_mode="offline_heuristic", project_hint=_project_hint(r))
    bullets = _heuristic_bullets(r)
    text = r.full_text
    scope_excluded = len(work_bullets(r, scope_filter=False)) - len(bullets)

    quant_bullets = [b for b in bullets if QUANT_RE.search(b)]
    ratio = len(quant_bullets) / max(len(bullets), 1)
    score = 10 if ratio >= 0.5 else (6 if ratio >= 0.3 else (3 if ratio >= 0.15 else 0))
    scope_note = (f"；已按区块剔除 {scope_excluded} 条证书/教育/技能/公司信息行"
                  if scope_excluded > 0 else "")
    # 优先挑一条无数字的 bullet 贴原句作改写对照
    no_quant = [b for b in bullets if not QUANT_RE.search(b)]
    res.items.append(BItem(
        "B1", "量化成果比例", score, 10,
        f"检测到 {len(quant_bullets)}/{len(bullets)} 条成果条目含数字（比例 {ratio:.0%}{scope_note}）",
        "把工作成果改写为含数字的表述（规模/增长/效率/金额）",
        before_after=(_ba(no_quant[0], "主导 XX 项目，3 个月新增用户 8000+")
                      if no_quant else ""),
        needs_review=True,
    ))

    # 未测不兜底：没有 bullet 结构（整段叙述式简历）时，B4/B5 不能因「无坏样本」白给满分，
    # 记 0 分并强制人工复核，由复核员按整段叙述的实际表达质量补判。
    hits = [w for w in BUZZWORDS if w in text]
    res.items.append(BItem("B3", "套话填充", 5 if not hits else max(0, 5 - 2 * len(hits)), 5,
                           ("命中套话：" + "、".join(hits)) if hits else "未命中套话清单",
                           "删除无证据空话，替换为具体事实"))

    if not bullets:
        res.items.append(BItem("B4", "职责vs成果导向", 0, 10,
                               "未检测到 bullet 结构（整段叙述式简历），职责/成果判定未测",
                               "改为 bullet 列表后每条回答「带来了什么变化」",
                               needs_review=True))
    else:
        resp_only = [b for b in bullets if b.startswith(tuple(WEAK_VERBS)) and not QUANT_RE.search(b)]
        score = b4_score(len(resp_only))
        res.items.append(BItem("B4", "职责vs成果导向", score, 10,
                               f"{len(resp_only)} 条 bullet 只写职责未写成果",
                               "每条 bullet 回答「带来了什么变化」",
                               before_after=(_ba(resp_only[0], "重构工单流程，响应时长 4h→40min") if resp_only else ""),
                               needs_review=True))

    if not bullets:
        res.items.append(BItem("B5", "bullet长度", 0, 3,
                               "未检测到 bullet 结构（整段叙述式简历），长度判定未测",
                               "改为 bullet 列表，每条 20–60 字",
                               needs_review=True))
    else:
        b5, b5_note = b5_length_score([len(b) for b in bullets])
        res.items.append(BItem("B5", "bullet长度", b5, 3, b5_note,
                               "一条 bullet 只讲一个成果，20–60 字（两行以内）；超过 60 字拆成两条，不足 20 字说明只有动作没有结果"))

    pronouns = re.findall(r"(?:^|\n)\s*(我|本人|笔者)", text)
    res.items.append(BItem("B6", "主语与人称", 2 if not pronouns else 0, 2,
                           f"发现 {len(pronouns)} 处「我/本人」开头",
                           "删除第一人称主语，动词直接开头"))

    # B7 摘要质量（4）= 摘要存在性 2 + 首屏三要素钩子 2
    # 钩子判定原为 map10.hook_score / intro_len（L2 现场判定），v2.2 下沉至此处。
    has_summary = bool(re.search(r"(个人简介|个人总结|职业概述|个人优势|关于我)", text))
    if has_summary:
        n, hook_note = _hook_elements(r)
        hook_pts = {3: 2, 2: 1, 1: 0}.get(n, 0)
        res.items.append(BItem("B7", "摘要质量", 2 + hook_pts, 4,
                               f"检测到摘要区块；首屏三要素（身份/量级/方向）命中 {n}/3：{hook_note}",
                               "摘要压到 3 行内，第一句就写清「我是谁 + 做了多少年 + 主攻什么方向」",
                               needs_review=True))
    else:
        res.items.append(BItem("B7", "摘要质量", 0, 4, "未检测到摘要区块",   # v3.7.6：无摘要 0 分
                               "增加 3 行内摘要：身份 + 核心能力 + 目标方向",
                               needs_review=True))

    b8, b8_note = skill_grouping(r)     # v3.7.13 三档（用户拍板）
    res.items.append(BItem("B8", "技能分组", b8, 2, b8_note,
                           "" if b8 == 2 else "技能按「语言 / 框架 / 工具」等类别分行呈现"))

    wc = r.word_count
    res.items.append(BItem("B9", "信息密度", 2 if 600 <= wc <= 1200 else 1, 2,
                           f"全文字数 {wc}（目标 600–1200）", ""))

    # B10 教育与证书呈现（2）—— v3.6：改用区块角色定位，不再用全文 5 词正则。
    # 旧版只要正文出现「教育行业客户」就判「教育信息完整」（构造假简历实测 2/2），
    # 三语料恒定 2/2。规格写的是「呈现取舍」，实现的却是「词语出现」。
    # 本项只管呈现、不管量化，同一区块也不进 B1/B2/B4/B5 分母（见规格 §三bis）。
    from . import sections
    # 用「硬证据行数」而非 line_kinds 角色计数：短证书条目会被判 heading，
    # 尾部作用域连坐的技能行不该算进教育/证书呈现（详见 sections 该函数注释）。
    ec_rows = sections.education_certificate_rows(text)
    n_ec = len(ec_rows)
    if n_ec == 0:
        ec_score, ec_ev, ec_fix = 1, "未检测到教育/证书区块", "补充教育背景（学校/学历/年份）"
    elif n_ec <= 8:
        ec_score, ec_ev, ec_fix = 2, f"教育/证书区块 {n_ec} 行，呈现简洁", ""
    else:
        ec_score, ec_ev = 1, f"教育/证书区块 {n_ec} 行，偏堆砌"
        ec_fix = "按相关度取舍证书，GPA 不突出则不写，压到 8 行内"
    res.items.append(BItem("B10", "教育与证书呈现", ec_score, 2, ec_ev, ec_fix))

    # B11 履历信号（3）= 空窗 1 + 职级走势 1 + 经历覆盖 1
    # 三项原本各自散在 A9（空窗）与 map10.title_ladder/coverage（职级、覆盖度），
    # v2.2 起统一归入内容质量层——它们测的都是「履历事实」而非「文档能否被解析」。
    res.items.append(_b11_career_signal(r))

    for it in res.items:
        it.score = max(0, min(it.score, it.max_score))
    res.total = sum(i.score for i in res.items)

    # —— 逐条批注导出（稿件中心呈现用）：每条 text 必须能挂回原文
    # 同一句可能同时踩多个病（弱动词 + 无量化 + 超长），按句合并药丸。
    # 头行/地址/链接不是成果句，呈现级再过滤一层（v3.5 起计分分母同样按区块过滤，
    # 两者共用 work_bullets 的结果，不再有「显示层过滤、计分照旧」的口径漂移）。
    _meta_re = re.compile(r"(https?://|www\.|linkedin\.com|github\.com|@\w+\.)", re.IGNORECASE)
    _year_re = re.compile(r"\d{4}\s*年|至今")
    merged: dict[str, Finding] = {}

    def _is_meta_line(b: str) -> bool:
        return bool(
            _meta_re.search(b)
            or not re.search(r"[\u4e00-\u9fff]", b)   # 纯外文行（地址/公司名）不是中文成果句
            or ("|" in b and _year_re.search(b))      # 「职位 | 公司 | 日期」式头行
        )

    def _add(t: str, pill: str, fix: str, good: bool = False) -> None:
        t = t.strip()
        if not t:
            return
        f = merged.setdefault(t, Finding(text=t))
        if good:
            f.good = True
        if pill and pill not in f.pills:
            f.pills.append(pill)
        if fix and fix not in f.fix:
            f.fix = f"{f.fix}；{fix}" if f.fix else fix

    for b in bullets:
        if _is_meta_line(b):
            continue
        weak_v = next((w for w in WEAK_VERBS if b.startswith(w)), None)
        if weak_v:
            _add(b, f"弱动词「{weak_v}」", "改用「主导/搭建/重构/推动」等动词开头")
        if not QUANT_RE.search(b):
            _add(b, "无量化", "补数字：规模/增长/效率/金额")
        if weak_v:   # v3.7.11 绿标边界 B：弱动词开头即提示，不再要求无数量词（只动呈现）
            _add(b, "职责未成果", "回答「带来了什么变化」")
        if len(b) > 60:
            _add(b, "超长", "拆分到 20–60 字")
        if QUANT_RE.search(b) and not weak_v and not is_seniority_only(b):
            _add(b, "", "", good=True)
    for w in hits:
        line = next((ln.strip() for ln in text.splitlines() if w in ln), w)
        _add(line[:80], f"套话「{w}」", "删除空话，替换为具体事实")
    for m in re.finditer(r"(?:^|\n)\s*((?:我|本人|笔者)[^\n]{0,100})", text):
        _add(m.group(1)[:80], "第一人称", "删除主语，动词直接开头")
    res.findings = list(merged.values())
    return res


class LLMRequiredError(RuntimeError):
    """LLM 未配置或调用失败：v3.7.0 起直接报错，不出报告（项目原则 1）。"""


def _project_hint(r: ParsedResume) -> str:
    """项目经验栏的不计分提示：有没有、几条；不计入任何分项。"""
    from . import sections
    st = sections.project_section_stats(r.full_text, getattr(r, "layout_headings", None))
    if st["present"]:
        return ("检测到「项目经验」区块。项目条目与经历条目共用成果判定；"
                "建议每个项目三行：背景 / 你的角色 / 量化结果")
    return ("未检测到「项目经验」区块：国内平台（BOSS / 猎聘）常单独要项目栏；"
            "有项目建议补 3–5 条，每条写背景、你的角色、量化结果")


def evaluate_layer_b(r: ParsedResume, resume_md: str = "", jd_text: str = "",
                     *, offline: bool = False) -> LayerBResult:
    """主入口（v3.7.0）：B 层语义判定只走 LLM 逐行标注（layer_b_lines），分值由规则算。

    - LLM 未配置或调用失败 → 抛 LLMRequiredError，由 CLI 报错退出，不回落离线、不出报告。
    - ``offline=True`` 只给契约测试与链路调试用，报告标「链路调试模式，不得交付」。
    """
    if offline:
        res = evaluate_layer_b_offline(r)
        res.project_hint = _project_hint(r)
        return res
    from . import llm_client  # 延迟导入，未配置时不产生任何开销

    if not llm_client.is_enabled():
        raise LLMRequiredError("未配置 LLM（~/.resume_llm.env），B 层语义判定无法进行")
    from .layer_b_lines import judge_b_lines

    try:
        res = judge_b_lines(r)
        res.project_hint = _project_hint(r)
        return res
    except llm_client.LLMError as e:
        raise LLMRequiredError(f"LLM 判定失败：{e}") from e
