"""行级区块角色（v3.5）：给 full_text 每行标注「是否有资格参评成果表达」。

起因（2026-11-13 自查）：证书行「PMP（项目管理专业人士） PMI-ACP（敏捷认证）」
「系统集成项目管理工程师 AI训练师（二级）」被当成工作经历 bullet，判「无量化」并
催「补数字：规模/增长/效率/金额」。根因不是判定规则写错，而是解析层只输出扁平全文，
`work_bullets` 按长度猜 bullet，引擎不知道「教育背景 & 证书」是一个独立区块。

设计约束：
- 只在 `full_text` 上派生，保证与 `work_bullets` 的行切分严格一一对应；PDF（行块）
  与 DOCX（段落/表格/文本框）两条解析路径自动覆盖，不需要各写一遍。
- 这是「结构信号派生」，不是主观评分：只回答「这行是不是工作/项目成果条目」，
  不回答「这行写得好不好」。解析层「忠实提取」的约束不被破坏。
- 保守优先：拿不准归 work。作用域排除只在明确的区块标题之后生效；正文里的
  「第三方认证。建议和协调第三方认证…」这类长句不会被证书词表误伤。
- 计分分母与逐条 findings 共用同一份分类结果，杜绝「显示层过滤、计分照旧」的漂移。
"""
from __future__ import annotations

import re
import unicodedata

WORK = "work"                  # 工作 / 项目成果条目（唯一可参评 B1/B2/B4/B5 的类型）
CERTIFICATE = "certificate"    # 证书 / 资质 / 认证
EDUCATION = "education"        # 教育 / 学历
SKILL = "skill"                # 技能 / 工具清单 / 兴趣
COMPANY = "company"            # 公司信息 / 职位头行
CONTACT = "contact"            # 联系方式 / 日期区间 / 求职标签
HEADING = "heading"            # 区块标题行本身
SUMMARY = "summary"            # 个人定位标签串（由 B7 评，不进 B1 分母）

NON_WORK = frozenset({
    CERTIFICATE, EDUCATION, SKILL, COMPANY, CONTACT, HEADING, SUMMARY,
})

# 「尾部元信息区块」：一旦进入，后续行默认不参评，直到遇到工作类标题切回。
# 个人信息 / 摘要是短暂区块，不能用同一力度传播：否则开头一句「个人信息」
# 会把后面整段工作成果全吞掉（实测三语料分母归零）。
_TAIL_SCOPES = frozenset({EDUCATION, CERTIFICATE, SKILL})

# 区块标题 → 作用域。顺序有意义：先匹配更具体的复合标题。
_HEADING_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(教育背景|教育经历|教育情况|学历背景|学历|Education)", re.IGNORECASE), EDUCATION),
    (re.compile(r"(专业认证|资质证书|资格证书|证书|认证|资质|资格|Certification)", re.IGNORECASE), CERTIFICATE),
    (re.compile(r"(技能和兴趣|专业技能|技能清单|核心能力|技能|专长|工具|兴趣爱好|"
                r"活动和兴趣|其他信息|Skills)", re.IGNORECASE), SKILL),
    (re.compile(r"(个人信息|联系方式|基本资料|基本信息)", re.IGNORECASE), CONTACT),
    (re.compile(r"(个人简介|个人总结|职业概述|自我评价|个人优势|个人定位|关于我|"
                r"Summary|Profile)", re.IGNORECASE), SUMMARY),
    # v3.6.12：补「工作经验」「工作业绩」「工作内容」「主要业绩」「项目业绩」——漏掉「工作经验」时，
    # 前面的「教育背景」作用域会一路传到文末，整份工作经历被判成教育（柯志霖语料 0 条成果条目）
    (re.compile(r"(工作经历|工作经验|工作履历|职业经历|项目经历|项目经验|核心项目|早期经历|"
                r"实习经历|工作业绩|主要业绩|项目业绩|工作内容|Experience|Employment)", re.IGNORECASE), WORK),
]

# 联系方式 / 日期区间 / 求职标签（与 layer_b._NOT_BULLET_RE 同源，另补年份区间）
_CONTACT_RE = re.compile(
    r"(20\d{2}\s*[./\-年]\s*\d{1,2}\s*[—–\-~至]|"
    r"(?:19|20)\d{2}\s*年?\s*[—–\-~至]\s*(?:19|20)\d{2}|"
    r"(?:19|20)\d{2}\s*年\s*\d{1,2}\s*月?\s*(?:至今|现在|Present)|"
    r"\d{11}|[\w.+-]+@[\w-]+\.\w+|[📍💼💰🎓]|"
    r"期望薪资|到岗|求职意向|https?://|www\.|linkedin|github)", re.IGNORECASE)

# 纯拉丁联系信息（v3.5.1）：地址 / 美式区号电话 / 城市州邮编。
# 为什么另立一条：_CONTACT_RE 只认中文语境下的邮箱、11 位手机号、年份区间，
# 英文简历开头的「4567 Main Street」「(716) 555 - 0100」
# 「Metropolis, New York 98052」三条全漏判，其中第三条真进了 B1 分母
# （法务语料 13 条成果条目里混了 1 条地址）。
# 适用条件刻意收紧在 classify_line 的 short_plain 分支里：≤60 字、无句末标点、
# 整行无中文。完整英文成果句带句号或超长，天然被挡在外面；实测构造的
# 「Increased 200 000 5000 orders…」「Managed 300 Main Street office relocation…」
# 均不被误伤，因此不会误杀纯英文简历。
_LATIN_CONTACT_RE = re.compile(
    r"(?:\b\d{2,5}\s+[A-Za-z][A-Za-z\s]{0,30}\b"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|"
    r"Way|Court|Ct|Place|Pl)\b"
    r"|\(?\d{3}\)?\s*[-.\s]\s*\d{3}\s*[-.\s]\s*\d{4}\b"
    r"|,\s*[A-Za-z\s]{1,25}\s+\d{5}\s*$)", re.IGNORECASE)
# v3.6.4：个人信息字段行（规格 §三bis）。匹配跑在「去空白」文本上：PDF 常排成「籍 贯：」。
_FIELD_RE = re.compile(
    r"(籍贯|政治面貌|民族|性别|出生年月|出生日期|生日|年龄|婚姻状况|婚姻|婚育|户口所在地|户口|"
    r"户籍地|户籍|身高|现居住地|现居地址|现居|居住地|国籍|姓名|工作年限|学历|所学专业|专业|"
    r"毕业学校|毕业院校|求职意向|期望薪资|期望月薪|期望城市|到岗时间|月薪|年薪)[:：]")
# v3.6.4：薪资写法（区间薪资 / ×13薪），只在短行生效
_SALARY_RE = re.compile(r"(\d+(?:\.\d+)?\s*[-~–至]\s*\d+(?:\.\d+)?\s*[kK千万]|[×xX*]\s*\d{2}\s*薪)")


_EDU_FIELD_RE = re.compile(r"(学历|所学专业|专业|毕业学校|毕业院校)[:：]")


def _is_field_line(ns: str) -> bool:
    """「字段名：值」式的个人信息 / 求职意向行（含只有字段名的空标签）。

    只认短行、不含逗号与句末标点：字段值是短词，「专业：负责集团税务申报，覆盖 4 个国家…」
    这种以字段词开头的成果句不归 contact。
    """
    if len(ns) > 60 or _SENT_END.search(ns) or re.search(r"[,，]", ns):
        return False
    return bool(_FIELD_RE.search(re.sub(r"\s+", "", ns)))


_HAS_CJK_RE = re.compile(r"[\u3400-\u9fff]")

# \u62db\u8058\u5e73\u53f0\u5bfc\u51fa\u6a21\u677f\u884c\uff08v3.6.1\uff0c\u89c4\u683c \u00a7\u4e09bis\uff09\uff1a\u730e\u8058\u7b49\u5e73\u53f0\u5bfc\u51fa\u6863\u5f00\u5934\u7684\u514d\u8d23\u58f0\u660e\u3001
# \u64cd\u4f5c\u8bb0\u5f55\u3001\u9875\u7709\u7b80\u5386\u7f16\u53f7\u3002\u5b83\u4eec\u5e26\u53e5\u53f7\u6216\u8d85\u957f\uff0c\u8d70\u4e0d\u5230 short_plain \u5206\u652f\uff0c
# \u5b9e\u6d4b\u88ab\u5f53\u6210\u5de5\u4f5c\u6761\u76ee\u5224\u300c\u65e0\u91cf\u5316\u300d\u3002\u951a\u5b9a\u5728\u6a21\u677f\u56fa\u5b9a\u63aa\u8f9e\u4e0a\uff0c\u4e0d\u5bf9\u4e00\u822c\u300c\u58f0\u660e\u300d\u300c\u7f16\u53f7\u300d\u751f\u6548\u3002
# \u53ea\u6539\u884c\u7ea7\u89d2\u8272\uff0c\u4e0d\u5220\u5168\u6587\uff1aA1 \u4ecd\u6309\u5168\u6587\u68c0\u6d4b\u5e73\u53f0\u6c34\u5370\u4e0e\u5bfc\u51fa\u65f6\u95f4\u6233\u3002
_PLATFORM_TEMPLATE_RE = re.compile(
    r"(^\u58f0\u660e\s*[:\uff1a].{0,30}(\u4eba\u9009\u4fe1\u606f|\u62db\u8058\u4f7f\u7528)|"
    r"\u64cd\u4f5c\u65f6\u95f4\s*[:\uff1a].{0,40}\u64cd\u4f5c\u4eba\s*[:\uff1a]|"
    r"^\u7b80\u5386\u7f16\u53f7\s*[:\uff1a])")

_CERT_RE = re.compile(
    r"(PMP|PMI-?ACP|\bACP\b|\bCFA\b|\bCPA\b|\bACCA\b|\bFRM\b|软考|"
    r"系统集成项目管理工程师|信息系统项目管理师|项目管理工程师|"
    r"人工智能训练师|AI\s*训练师|建造师|教师资格|司法考试|律师资格|"
    r"执业资格|资格证|职业资格|证书|认证)", re.IGNORECASE)

_EDU_RE = re.compile(
    r"(本科|硕士|博士|大专|学士|研究生|大学|学院|学历|GPA|"
    r"理学学士|文学士|艺术副学士|法学博士)", re.IGNORECASE)

_SKILL_RE = re.compile(
    r"(精通|熟练|熟悉|掌握|技能|POS\s*系统|Axure|UML|Photoshop|"
    r"\bOffice\b|\bPython\b|\bJava\b|\bSQL\b|Westlaw|Lexis)", re.IGNORECASE)

_COMPANY_RE = re.compile(
    r"(有限公司|股份有限公司|上市公司|民营企业|国企|事务所|公司|研究所|"
    r"\d+\s*[-–]\s*\d+\s*人)", re.IGNORECASE)

_SENT_END = re.compile(r"[。；！？.!?]")
_MARK = "·•-*▪◦‣ "


def _heading_scope(line: str) -> str | None:
    """短行 + 无句末标点 + 命中标题词表才认作区块标题。

    长句里的「第三方认证」「通过 XX 认证」不会被当成标题，避免切错作用域。
    """
    s = line.strip().lstrip(_MARK).strip()
    if not s:
        return None
    ns = unicodedata.normalize("NFKC", s)   # PDF 字体映射会吐 CJK 部首变体（⼯/⼤/⼈/⽬）
    if len(ns) > 24 or _SENT_END.search(ns):
        return None
    # v3.7.13：「工具：Git / Docker」「语言：Python」是带值的字段行，不是区块标题
    # （冒号后有内容）。「专业技能：」这种冒号后为空的仍算标题。
    if re.search(r"[:：]\s*\S", ns):
        return None
    for pat, scope in _HEADING_RULES:
        if pat.search(ns):
            return scope
    return None


def _is_tag_line(ns: str) -> bool:
    """由分隔符串起来的个人定位 / 能力标签行（不是句子、数字密度低）。

    反例保护：「多租户/计费/IAM 5万+ 80万条 94% 超12亿」数字密度高，
    是成果指标汇总行，保留为 work，不误剔。
    """
    if len(ns) > 60 or _SENT_END.search(ns):
        return False
    seps = sum(ns.count(c) for c in ("·", "•", "/", "|"))
    if seps < 2:
        return False
    digits = len(re.findall(r"\d", ns))
    return digits / max(len(ns), 1) < 0.15


def classify_line(line: str, scope: str = WORK) -> str:
    """给单行判区块角色；返回 ``heading:<scope>`` 表示这是标题并应切换作用域。

    所有正则都跑在 NFKC 归一化文本上：实测 pdfplumber 对这份简历吐出的是
    CJK 兼容/部首变体（「⼯作经历」「⼤专」「⼈」「⽬」），不归一化会让
    标题词表与证书词表集体失效。
    """
    raw = line.strip().lstrip(_MARK).strip()
    if not raw:
        return WORK
    s = unicodedata.normalize("NFKC", raw)

    # v3.6.4：字段行先于标题判定——「学历：专科」不是教育区块标题，不得切作用域
    if _is_field_line(s):
        return CONTACT
    h = _heading_scope(s)
    if h is not None:
        return f"heading:{h}"
    if _CONTACT_RE.search(s) or _PLATFORM_TEMPLATE_RE.search(s):
        return CONTACT

    # 元信息词表只对「短、无句末标点」的行生效；成果长句一律不碰。
    short_plain = len(s) <= 60 and not _SENT_END.search(s)
    if short_plain:
        # v3.5.1：语种无关联系信息。必须「整行无中文」，中英混排的成果句不碰。
        if _LATIN_CONTACT_RE.search(s) and not _HAS_CJK_RE.search(s):
            return CONTACT
        if _SALARY_RE.search(s):
            return CONTACT
        if _CERT_RE.search(s):
            return CERTIFICATE
        if _EDU_RE.search(s):
            return EDUCATION
        if _SKILL_RE.search(s):
            return SKILL
        # v3.6.3：带分号的不是公司名行。NFKC 会把全角「；」压成半角「;」，
        # 句末标点表认不出，「…监控公司税务风险；」这类成果句曾因含「公司」判成 company。
        # 只收窄这一条：分号串起的行业/标签行（「互联网;基金/证券」）仍走标签判定。
        if _COMPANY_RE.search(s) and ";" not in s:
            return COMPANY
        if _is_tag_line(s):
            return SUMMARY

    # 尾部元信息区块（教育/证书/技能）整段不参评；其余作用域一律恢复 work。
    # 个人信息/摘要只靠联系方式词表与标签串硬特征排除具体行，不整段传播：
    # 否则「主导订单系统重构，将日均处理量从 2 万单提升到 8 万单」这类
    # 不带句号的短成果句会被开头一句「个人信息」连坐吞掉。
    if scope in _TAIL_SCOPES:
        return scope
    return WORK


# v3.6.13：版式标题识别（规格 §三bis）。思路参考 easycv-parser（AGPL，未拷贝代码）：
# 先挑「独占一行、短、版式醒目」的候选行，按样式签名分组，词表只给组投票。
# 词表为本项目自行整理：完整命中记 1 票，尾缀命中记 0.5 票。
_TITLE_WORDS = re.compile(
    r"^(个人信息|基本信息|基本情况|联系方式|个人简介|个人总结|个人优势|优势亮点|核心优势|核心能力|"
    r"职业概述|职业概况|自我评价|个人评价|求职意向|教育背景|教育经历|学习经历|工作经历|工作经验|"
    r"职业经历|实习经历|实习经验|项目经历|项目经验|核心项目|校园经历|社团经历|科研经历|"
    r"专业技能|技能标签|职业技能|技能特长|技能|资格证书|证书|奖项证书|荣誉奖项|获奖经历|"
    r"培训经历|语言能力|兴趣爱好|其他信息|相关经历|金融相关经历|早期经历)$")
_TITLE_TAIL = re.compile(r"(经历|经验|技能|背景|优势|评价|证书|能力|项目|简介|信息|概况|概述|亮点|奖项|荣誉)$")
_TITLE_STRIP = re.compile(r"[\s:：|｜■●◆▶►▌█【】\[\]·•/、一二三四五六七八九十\d.．）)（(]+")
_TITLE_ASCII = re.compile(r"[A-Za-z ]+$")


def _title_key(text: str) -> str:
    """去掉装饰符、序号与英文副标题（「工作经历 / Experience」「一、工作经历」）。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = re.split(r"\s*/\s*[A-Za-z]", t)[0]
    return _TITLE_STRIP.sub("", t)


def layout_headings(blocks: list[dict]) -> dict[int, str]:
    """按版式识别区块标题，返回 {行号: 作用域}；无版式信息时返回空 dict。

    1. 候选：独占一行、去装饰后 2–10 个汉字、无逗号句号、无日期与数字串、不是字段行；
    2. 醒目：字号 ≥ 正文 1.05 倍，或粗体字符占比 > 60%；
    3. 按「字号比（0.05 档）+ 是否粗体」分组；组得票 = 完整命中词表 1 + 尾缀命中 0.5；
       取得票最高的组（同票取字号大的），且该组至少有 1 个完整命中——整组判标题；
    4. 其余醒目候选里完整命中词表的，也判标题（个别标题换了颜色或字号）。
    每个标题的作用域由词表推断，推断不出的按工作类处理（标题之后通常是经历内容）。
    """
    if not blocks or "size" not in blocks[0]:
        return {}
    sizes = sorted(b["size"] for b in blocks if b.get("size"))
    if not sizes:
        return {}
    body = sizes[len(sizes) // 2]
    cands: dict[int, tuple] = {}
    for i, b in enumerate(blocks):
        raw = (b.get("text") or "").strip()
        key = _title_key(raw)
        if not (2 <= len(key) <= 10) or not _HAS_CJK_RE.search(key):
            continue
        if re.search(r"[，。；,;@]|\d{2,}", raw) or _is_field_line(unicodedata.normalize("NFKC", raw)):
            continue
        ratio = (b.get("size") or 0) / body if body else 0
        bold = (b.get("bold") or 0) > 0.6
        if not (ratio >= 1.05 or bold):
            continue
        cands[i] = (round(ratio * 20) / 20, bold, key)
    groups: dict[tuple, list[int]] = {}
    for i, (r_, bd, _k) in cands.items():
        groups.setdefault((r_, bd), []).append(i)
    best, best_vote = None, 0.0
    for sig, idx in groups.items():
        full = sum(1 for i in idx if _TITLE_WORDS.match(cands[i][2]))
        vote = full + 0.5 * sum(1 for i in idx if not _TITLE_WORDS.match(cands[i][2])
                                and _TITLE_TAIL.search(cands[i][2]))
        if full and (vote > best_vote or (vote == best_vote and best and sig[0] > best[0])):
            best, best_vote = sig, vote
    picked = set(groups.get(best, [])) if best else set()
    picked |= {i for i, c in cands.items() if _TITLE_WORDS.match(c[2])}
    out: dict[int, str] = {}
    for i in picked:
        sc = _heading_scope(cands[i][2])
        if sc is None:
            # 词表外但同样式的标题：按尾缀推作用域，推不出按工作类
            k = cands[i][2]
            sc = (EDUCATION if re.search(r"(教育|学习)", k) else
                  CERTIFICATE if re.search(r"(证书|奖项|荣誉)", k) else
                  SKILL if re.search(r"(技能|能力|语言|兴趣)", k) else
                  SUMMARY if re.search(r"(简介|评价|优势|亮点|概况|概述|总结)", k) else
                  CONTACT if re.search(r"(信息|联系|情况)", k) else WORK)
        out[i] = sc
    return out


def classify_lines(full_text: str, layout: dict[int, str] | None = None) -> list[str]:
    """返回与 ``full_text.split("\\n")`` 严格等长的角色列表，作用域随标题传播。

    教育/证书/技能是尾部区块，传播到文末或被工作类标题切回；
    个人信息/摘要只标标题行、不传播作用域，避免开头一句「个人信息」把
    后面的工作成果整段吞光（实测第一版曾让三语料分母归零）。
    """
    out: list[str] = []
    scope = WORK
    for i, line in enumerate(full_text.split("\n")):
        if layout and i in layout:          # v3.6.13：版式认定的标题优先于词表
            scope = layout[i]
            out.append(HEADING)
            continue
        k = classify_line(line, scope)
        if k.startswith("heading:"):
            scope = k.split(":", 1)[1]
            out.append(HEADING)
        else:
            out.append(k)
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def fragment_kind(text: str, full_text: str = "", kinds: list[str] | None = None) -> str:
    """给 LLM 返回的条目片段判区块（不依赖行号，供语义判定侧复用同一口径）。

    优先用 ``full_text`` 里该片段所在行的角色（作用域证据更硬）；
    找不到时退回片段自身特征。模型把硬折行重组成完整句时也不会漏判。
    """
    n = _norm(text)
    if n and full_text and kinds:
        for i, line in enumerate(full_text.split("\n")):
            if i >= len(kinds):
                break
            if n in _norm(line):
                # v3.6.3：找到所在行就用该行角色（含 work）；旧实现只采纳非 work，
                # work 行反而退回片段特征判定，分号收尾的成果句被判成 company 作废
                k = kinds[i]
                return HEADING if k.startswith("heading:") else k
    k = classify_line(text)
    return HEADING if k.startswith("heading:") else k


def education_certificate_rows(full_text: str) -> list[str]:
    """教育/证书区块里「可归责于呈现取舍」的行（v3.6，供 B10 专用）。

    只认两类硬证据：
    1. 区块标题行 ``heading:education`` / ``heading:certificate``——包括
       「证书1 资格认证」这类被标题词表命中的短证书条目行；短条目被判 heading
       是标题词表的既有行为，line_kinds 会把它们压平成 HEADING，B10 若只数
       EDUCATION/CERTIFICATE 角色行就会漏统计（契约夹具实测 11 行→0 行）。
    2. 行自身角色为 education / certificate 的条目行。

    刻意**不按作用域整段传播**统计：v3.5 让教育/证书尾部区块整段传播，
    餐厅经理语料里「熟练使用 POS 系统」「幽默风趣、精力充沛」等技能/自评行
    会被连坐成 education，法务语料尾部地址行同理。若据此判「教育与证书堆砌」，
    是把解析层连坐副作用凭空变成扣分。

    与 ``classify_lines`` 同源（都走 ``classify_line``），只是不传作用域，
    因此不受传播影响。B1/B2/B4/B5 的 ``work_bullets`` 分母仍用 ``line_kinds``，
    两者互不干扰：B10 关心「这一区块写了多少行」，B1 关心「哪些行是成果」。
    """
    out: list[str] = []
    for line in full_text.split("\n"):
        k = classify_line(line)
        if k.startswith("heading:"):
            if k.split(":", 1)[1] in (EDUCATION, CERTIFICATE) and line.strip():
                out.append(line.strip())
        elif k in (EDUCATION, CERTIFICATE) and line.strip():
            out.append(line.strip())
        elif k == CONTACT and _EDU_FIELD_RE.search(re.sub(r"\s+", "", line)):
            # v3.6.4：「学历：专科」「毕业学校：…」字段行归 contact 后仍是教育硬证据
            out.append(line.strip())
    return out


_PROJECT_RE = re.compile(r"(项目经历|项目经验|核心项目|项目业绩|项目成果)")


def project_section_stats(full_text: str, layout: dict[int, str] | None = None) -> dict:
    """项目经验区块：有没有、区块内非空行数。

    与 classify_lines 同一套作用域规则，但额外区分「项目」标题与普通工作标题。
    2026-11-18 用户拍板：项目经验不计分，只作诊断提示（国内平台常单列此栏）。
    """
    present, n = False, 0
    _scope, in_project = WORK, False
    for i, line in enumerate(full_text.split("\n")):
        ns = unicodedata.normalize("NFKC", line.strip())
        if layout and i in layout:
            h = layout[i]
            present = present or (h == WORK and _PROJECT_RE.search(ns))
            in_project, _scope = bool(h == WORK and _PROJECT_RE.search(ns)), h
            continue
        k = _heading_scope(line)
        if k is not None:
            hit = bool(_PROJECT_RE.search(unicodedata.normalize("NFKC", line)))
            present = present or (k == WORK and hit)
            in_project, _scope = (k == WORK and hit), k
            continue
        if in_project and line.strip():
            n += 1
    return {"present": present, "lines": n}


def is_work(kind: str) -> bool:
    return kind == WORK
