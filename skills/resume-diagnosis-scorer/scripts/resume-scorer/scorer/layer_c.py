"""C 层判定：岗位匹配 25 分（需客户补 JD，闲鱼加价 SKU）。

Jobscan 口径本土化 + D-20261109-04 修正：
- C1 硬技能命中率以可数的 x/y 呈现（买家最直观的加价感知点）
- 命中率 >85% 不鼓励继续堆词（Jobscan 官方：堆砌反被扣分）
- C4 经验对齐为语义判定项：v3.6 起接主网关做职责域对齐标注，
  未配置 / 调用失败 / 证据作废时回落字符 bigram 并标 judge_mode，
  两种口径都标 needs_review，主交付可见。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


@dataclass
class CFacts:
    """C 层事实：JD 与简历的比对结果，不含分数与文案。"""
    skills: list = field(default_factory=list)
    skills_source: str = ""
    hits: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    hit_ratio: float = 0.0
    skill_groups: list = field(default_factory=list)   # C1 并列可选组（满足任一即可）
    c1_units: int = 0                                  # C1 分母：组数；0 = 旧口径（按技能数）
    c1_met: int = 0
    c1_dropped: int = 0                                # 语义命中但佐证在原文找不到、不采信的条数
    c1_mode: str = ""                                  # llm / literal / literal[异常名]
    jd_title: str = ""
    c2: int = 0
    c2_note: str = ""
    c3_need: int = 0
    c3_have: int = 0
    c4_ratio: float = 0.0
    c4_note: str = ""
    c4_mode: str = ""
    soft_hits: list = field(default_factory=list)
    soft_note: str = ""

from . import registry as _reg
from .items import ratio_passed
from .parser import ParsedResume

SOFT_SKILLS = ["沟通", "协作", "领导", "抗压", "学习", "创新", "责任心", "跨部门"]
# 软技能同义表达：中文简历很少直写「沟通能力强」，更多写「跨部门对齐」「拉齐」。
SOFT_SKILL_GROUPS: dict[str, list[str]] = {
    "沟通": ["沟通", "协调", "对齐", "拉齐", "汇报", "宣讲", "表达"],
    "协作": ["协作", "协同", "合作", "跨部门", "跨团队", "联动"],
    "领导": ["领导", "带领", "带队", "管理团队", "组建团队", "带团队"],
    "抗压": ["抗压", "承压", "高强度", "攻坚"],
    "学习": ["学习", "自学", "钻研", "快速上手"],
    "创新": ["创新", "从0到1", "首创", "新品类"],
    "责任心": ["owner", "主动推进", "推动落地", "独立负责", "一肩挑"],
}
STOPWORDS = {"的了与和及或在对于为等及进行使用相关各种以上优先熟悉掌握了解岗位要求职责任职加分项我们你他们"}

# 不是硬技能的词：职责动词、软技能、泛化名词。原实现把它们当技能，
# 导致「命中 0/7」里有一半是噪声（运营/协作/A-B）。
NON_SKILL_WORDS = {"运营", "协作", "沟通", "管理", "推动", "落地", "支持", "能力", "经验", "案例", "策略", "体系", "项目", "团队", "业务", "需求", "方案", "流程", "工作", "公司", "岗位", "职责", "要求", "数据", "分析", "优化", "提升", "完成", "参加", "使用", "熟悉", "掌握"}

# 技能别名表：解决「简历写了 JavaScript、JD 写 JS」这类字面不一致导致的误判 0 分。
# 原实现只做 s.lower() in text 的裸包含，是本样本 C1 命中 0/7 的直接原因之一。
SKILL_ALIASES: dict[str, list[str]] = {
    "js": ["javascript", "es6", "ecmascript"],
    "javascript": ["js", "es6"],
    "ts": ["typescript"],
    "typescript": ["ts"],
    "k8s": ["kubernetes"],
    "kubernetes": ["k8s"],
    "sql": ["mysql", "postgresql", "postgres", "sql server", "oracle"],
    "mysql": ["sql"],
    "postgresql": ["postgres", "sql"],
    "nlp": ["自然语言处理"],
    "自然语言处理": ["nlp"],
    "ml": ["machine learning", "机器学习"],
    "机器学习": ["ml", "machine learning"],
    "数据分析": ["data analysis", "analytics"],
    "用户研究": ["用研", "user research"],
    "项目管理": ["project management", "pmp"],
    "scrum": ["敏捷", "agile"],
    "敏捷": ["scrum", "agile"],
    "a/b测试": ["ab测试", "ab test", "a/b test"],
    "微服务": ["microservice", "microservices"],
    "运维": ["devops", "sre"],
    "crm": ["客户关系管理"],
    "saas": ["paas", "iaas"],
}

# 分值契约（v2.2）：C1 8→6（不再单点吃掉整轴 32%）、C2 4→5、C3 5→4（不可改项降权）、C4 5→7
C_ITEM_MAX: dict[str, int] = {d.code: d.max for d in _reg.layer("C")}   # 来源：scorer/registry.py
C_MAX_TOTAL = 25
assert sum(C_ITEM_MAX.values()) == C_MAX_TOTAL, (
    f"C 层分值口径错误：5 项之和 {sum(C_ITEM_MAX.values())} ≠ 标称 {C_MAX_TOTAL}"
)

# 与全局口径快照交叉校验：防止「改了本文件、忘了 version.py」造成两处标称不同步
from . import version as _v

assert _v.C_MAX_TOTAL == C_MAX_TOTAL and _v.C_ITEM_COUNT == len(C_ITEM_MAX), (
    f"C 层与 version.py 口径不一致：本文件 {C_MAX_TOTAL}/{len(C_ITEM_MAX)} 项，"
    f"version.py {_v.C_MAX_TOTAL}/{_v.C_ITEM_COUNT} 项"
)


def _skill_hit(skill: str, text_l: str) -> bool:
    """单个技能是否命中简历：本体命中，或其任一别名命中。"""
    s = skill.lower().strip()
    if not s:
        return False
    if s in text_l:
        return True
    for alias in SKILL_ALIASES.get(s, []):
        if alias.lower() in text_l:
            return True
    return False


# ---------------------------------------------------------------- C1 语义判定（v3.7.19）
# 背景：技能清单由 LLM 从 JD 抽取（常是「智能问答知识库」「研发费用归集分摊」这类复合短语），
# 命中却只做字面包含 + 一张英文为主的别名表。实测「Grafana（看板与告警）」判不中「数据看板」、
# 简历同时写了「知识库」「智能问答」也判不中「智能问答知识库」；JD「持有 PMP、PRINCE2、ACP
# 等证书者优先」是三选一，却被拆成 3 项，持 PMP+ACP 仍记 PRINCE2 缺口。
# 改法与 C4 同源：模型只标事实位（hit / evidence / 并列组），分值仍按命中比例 × 6 由规则算；
# 与 C4 不同的是 evidence 必须能在简历原文按序找到才采信——C1 是关键词项，宁可漏判不许虚高。
C1_SYSTEM = (
    "你是中文简历与 JD 的硬技能命中标注器。只做客观标注，不评分、不写建议、不编造。\n"
    "只输出 JSON，不要输出解释，不要用 Markdown 代码块。\n"
    "铁律：evidence 必须逐字来自下面「简历全文」里的原文片段，不允许改写、不允许补充原文没有的内容。"
)

C1_USER = """下面给出招聘 JD、从 JD 中抽出的硬技能清单（带编号），以及简历全文。请做两件事。

【任务一】标出「任选其一」的并列项：JD 原文把几个技能写成可替代的并列选项
（如「持有 A、B、C 等证书者优先」「熟悉 X 或 Y」），这几个技能算同一组，满足任一即可。
只依据 JD 原文的可选语气；普通并列要求（「熟悉 A、B 和 C」三个都要）不合并。
groups 只列 ≥2 个编号的组；没有就输出空列表。

【任务二】逐项判断简历里是否有写明的事实，表明候选人具备或用过该技能：
- 同义词、具体工具名、拆开表述都算（例：「Grafana 看板」可支撑「数据看板」；
  简历写了「知识库」与「智能问答」可支撑「智能问答知识库」）。
- 技能区、工具行、证书里写明的也算。
- 不许按常理推断：做过资质认定申报 ≠ 做过研发费用加计扣除，除非简历写了。
- 拿不准一律 false；宁可少判，不许猜。
- evidence：支撑判定的简历原文片段（逐字复制，≤40 字）；hit=false 时为 null。

输出结构（rows 的 id 与技能编号一一对应）：
{"groups":[[1,2]],"rows":[{"id":1,"hit":true,"evidence":"逐字原文片段"},{"id":2,"hit":false,"evidence":null}]}

招聘 JD：
---
{jd}
---

硬技能清单：
{skills}

简历全文：
---
{resume}
---
"""


def _c1_shape_ok(obj: dict) -> bool:
    """C1 结构校验：rows 为非空列表且每项含 id / hit；groups 若给出须为列表。不合格视同截断。"""
    rows, groups = obj.get("rows"), obj.get("groups", [])
    if not isinstance(rows, list) or not rows or not isinstance(groups, list):
        return False
    return all(isinstance(x, dict) and "id" in x and "hit" in x for x in rows)


def _subseq_in(needle: str, norm_hay: str) -> bool:
    """NFKC + 去空白后的保序子序列（与 C4 佐证口径一致，容忍 PDF 折行）。"""
    from . import sections
    n = sections._norm(needle)
    if not n:
        return False
    it = iter(norm_hay)
    return all(ch in it for ch in n)


def _skill_hits_llm(r: ParsedResume, jd_text: str, skills: list[str]) -> tuple[set[int], list[list[int]], int]:
    """返回 (语义命中的技能下标集, 并列组[下标列表], 佐证未通过而作废的条数)。下标从 0 起。"""
    from . import llm_client, sections
    listing = "\n".join(f"[{i + 1}] {s}" for i, s in enumerate(skills))
    user = (C1_USER.replace("{jd}", jd_text[:3000]).replace("{skills}", listing)
            .replace("{resume}", r.full_text[:6000]))
    out = llm_client.chat_json(C1_SYSTEM, user, max_tokens=4000, check=_c1_shape_ok)
    if not isinstance(out, dict):
        raise llm_client.LLMError("C1 模型返回非对象")
    n, norm_full = len(skills), sections._norm(r.full_text)
    hits, dropped = set(), 0
    for x in out.get("rows") or []:
        try:
            i = int(x.get("id")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if not (0 <= i < n) or not bool(x.get("hit")):
            continue
        ev = str(x.get("evidence") or "").strip()
        if ev and len(ev) <= 60 and _subseq_in(ev, norm_full):
            hits.add(i)
        else:
            dropped += 1          # 佐证在原文里找不到 → 不采信
    groups, used = [], set()
    for g in out.get("groups") or []:
        if not isinstance(g, list):
            continue
        ids = []
        for v in g:
            try:
                k = int(v) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= k < n and k not in used and k not in ids:
                ids.append(k)
        if len(ids) >= 2:
            groups.append(ids)
            used.update(ids)
    return hits, groups, dropped


def _bigrams(s: str) -> set[str]:
    """中文二元组（bigram）集合。

    原实现用 `re.findall(r"[\\u4e00-\\u9fff]{2,4}")` 做定长切分，中文无空格时
    会切出「负责用户」「增长与私」这类伪词——这是 C4 把任何简历都算成 7%–20%
    的根因。bigram 不依赖分词，重合度稳定且可比。
    """
    s = re.sub(r"[^\u4e00-\u9fff]", "", s)
    grams = {s[i:i + 2] for i in range(len(s) - 1)}
    return {g for g in grams if not any(ch in "的了与和及在是为对等" for ch in g)}


DUTY_VERBS = ["负责", "主导", "推动", "搭建", "设计", "管理", "优化", "制定", "落地", "统筹",
              "规划", "运营", "带领", "牵头", "参与", "支持"]


def _duty_coverage(r: ParsedResume, jd_text: str) -> tuple[float, str]:
    """职责域覆盖度：JD 的每条职责句，在简历里能找到多相似的经历。

    只对「职责句」求句级最佳匹配，不把公司介绍、福利描述算进分母——
    更接近 HR 真正在比对的东西。
    """
    jd_sentences = [s.strip() for s in re.split(r"[。\n；;•·]", jd_text) if len(s.strip()) >= 8]
    duties = [s for s in jd_sentences if any(v in s for v in DUTY_VERBS)][:20]
    if not duties:
        return 0.0, "JD 未识别到职责句，无法测算"

    resume_lines = [p for p in r.paragraphs if len(p) >= 8][:120]
    if not resume_lines:
        return 0.0, "简历无可比对段落"

    resume_sets = [_bigrams(p) for p in resume_lines]
    covers = []
    for duty in duties:
        dw = _bigrams(duty)
        if not dw:
            continue
        best = max((len(dw & rw) / len(dw) for rw in resume_sets), default=0.0)
        covers.append(best)
    if not covers:
        return 0.0, "JD 职责句无可提取词"
    ratio = sum(covers) / len(covers)
    covered = sum(1 for c in covers if c >= 0.35)
    return ratio, f"{covered}/{len(covers)} 条职责句在简历中找到对应经历"


# ---------------------------------------------------------------- C4 语义判定（v3.6）
# 背景：规格早写「C4 为 LLM 语义判定，离线降级为 bigram」，但实现一直只有 bigram 那一半。
# 实测同一份简历、JD 换成同义改写（语义不变、字面全换），C4 从 2/7 漂到 3/7、覆盖度
# 27%→40%，分数随措辞漂移而非随匹配度漂移。7 分是 C 层最高分项，不能继续用字面重合度顶着。
C4_SYSTEM = (
    "你是中文简历与 JD 的职责域对齐标注器。只做客观标注，不评分、不写建议、不编造。\n"
    "只输出 JSON，不要输出解释，不要用 Markdown 代码块。\n"
    "铁律：evidence 必须逐字来自下面「简历经历」里的原文片段；"
    "不允许改写用词、不允许补充原文没有的内容、不允许编造任何数字或项目。"
)

C4_USER = """下面给出一份招聘 JD 与一份简历中的工作/项目经历条目。请做两件事。

【任务一】从 JD 中提取「职责句」：按 JD 的编号 / 句号 / 分号切，一条编号或一整句算一条，
最多 8 条。**不要把同一句里的逗号、顿号拆成多条，也不要把多条编号合并成一条** ——
切分粒度必须稳定，否则同一份 JD 换成同义改写后分母会变，分数就随措辞漂移。
不收：职位名称行、任职要求、学历/年限/软技能要求、公司介绍、薪资福利。
同义改写也要认出来（「规划平台演进」与「制定产品路线图」都是职责句）。

【任务二】对每条职责句判断：简历经历里是否确实有「做过同类事情」的经历。
- covered=true 仅当简历经历里真有同类动作与业务对象；语义等价即可，不要求字面相同。
- 只写职责没写结果的经历也算「做过」，可以给 true。
- 技能清单、公司名、教育学历、证书、个人定位标签都不算经历。
- 拿不准一律 false；宁可少判，不许猜。
- evidence：支撑该判定的简历原文片段（逐字复制，≤60 字）；covered=false 时为 null。
  允许把被硬折行切断的句子接起来，但不许改写用词、不许编造数字或项目。
  若确实找不到逐字片段，给 null —— 不要为了交差编一句。

输出结构（严格照此，duties 与 rows 的 id 一一对应）：
{"duties":[{"id":1,"text":"JD 职责句原文"},{"id":2,"text":"..."}],
 "rows":[{"id":1,"covered":true,"evidence":"逐字原文片段"},{"id":2,"covered":false,"evidence":null}]}

招聘 JD：
---
{jd}
---

简历经历：
---
{resume}
---
"""


def _c4_shape_ok(obj: dict) -> bool:
    """v3.7.5 C4 结构校验：duties / rows 都是非空列表，rows 每项含 id 与 covered。不合格视同截断。"""
    duties, rows = obj.get("duties"), obj.get("rows")
    if not isinstance(duties, list) or not duties or not isinstance(rows, list) or not rows:
        return False
    return all(isinstance(x, dict) and "id" in x and "covered" in x for x in rows)


def _duty_coverage_llm(r: ParsedResume, jd_text: str) -> tuple[float, str, str]:
    """LLM 语义对齐标注。返回 (ratio, note, mode)。

    两条刻意的设计，跟 B 层不一样，别混：
    ① 模型只输出 covered / evidence 事实位，不给分；分值仍由调用方按覆盖比例 × 7 算，
       避免温度不可归零导致的分档漂移。
    ② 职责句切分也交给模型。此前引擎按 DUTY_VERBS 字面切，JD 换成同义改写后
       分母从 3 条变 2 条，即便 covered 判得一样，分数也会随措辞漂移。
    ③ evidence 只做「可核对性标注」，不作为 covered 的通过条件：C4 的价值正是
       语义等价判定，而 B 层的逐字证据闸门是用来把药丸挂回原句的，C4 不挂原句。
       模型把折行重组或轻微改写时，若因此把 covered 全废，实测会让 7 分项塌到 0
       ——比离线兜底还差。缺佐证的条目标进 note，由 C4 既有的人工复核位承担。
    """
    from . import llm_client, sections
    from .layer_b import work_bullets

    bullets = work_bullets(r)
    if not bullets:
        raise llm_client.LLMError("简历无可比对成果条目")
    # 只把「有资格参评的经历句」交给模型：证书/教育/技能/公司信息已在 work_bullets 剔除，
    # 模型拿不到它们，就不会把技能清单当成「做过的事」。
    src = "\n".join(f"[{i + 1}] {b}" for i, b in enumerate(bullets[:60]))
    # 用 replace 而非 .format：prompt 里的 JSON 示例含 {"rows":...} 花括号，
    # .format 会把它当占位符抛 KeyError（实测 v3.6 首版就栽在这里，静默回落）。
    user = C4_USER.replace("{jd}", jd_text[:3000]).replace("{resume}", src)
    out = llm_client.chat_json(C4_SYSTEM, user, max_tokens=8000, check=_c4_shape_ok)
    if not isinstance(out, dict):
        raise llm_client.LLMError("C4 模型返回非对象")
    raw_duties = out.get("duties")
    raw_rows = out.get("rows")
    if not isinstance(raw_duties, list) or not raw_duties or not isinstance(raw_rows, list):
        raise llm_client.LLMError("C4 模型未返回 duties / rows")

    duties = [str(d.get("text") or "").strip() for d in raw_duties[:8]
              if isinstance(d, dict) and str(d.get("text") or "").strip()]
    if not duties:
        raise llm_client.LLMError("C4 未提取到职责句")

    norm_full = sections._norm(r.full_text)
    by_id: dict[int, dict] = {}
    for x in raw_rows:
        if not isinstance(x, dict):
            continue
        try:
            i = int(x.get("id"))
        except (TypeError, ValueError):
            continue
        if 1 <= i <= len(duties) and i not in by_id:
            by_id[i] = x

    def _subseq(needle: str, hay: str) -> bool:
        """NFKC + 去空白的保序子序列（旧 layer_b_llm 已于 v3.7.0 删除，口径保留在此）。"""
        n = sections._norm(needle)
        if not n:
            return False
        it = iter(hay)
        return all(ch in it for ch in n)

    covered, unverified = 0, 0
    for i in range(1, len(duties) + 1):
        x = by_id.get(i)
        if not x or not bool(x.get("covered")):
            continue
        covered += 1
        ev = str(x.get("evidence") or "").strip()
        if not ev or len(ev) > 60 or not _subseq(ev, norm_full):
            unverified += 1   # 只标注，不改 covered 计数

    ratio = covered / len(duties)
    mode = "llm_unverified" if unverified else "llm"
    note = (f"{covered}/{len(duties)} 条职责句找到对应经历（语义判定，职责句由模型切分）"
            + (f"；{unverified} 条缺原文佐证需人工核对" if unverified else "；均有原文佐证"))
    return ratio, note, mode


def _evaluate_c4(r: ParsedResume, jd_text: str) -> tuple[float, str, str]:
    """三态：llm / llm_unverified / offline_bigram。失败一律回落，不中断出分。

    离线路径仍用 DUTY_VERBS 字面切分（兜底而已，标 needs_review）；
    LLM 路径的切分交给模型，避免分母随 JD 措辞漂移。
    """
    from . import llm_client

    reason = "未配置"
    if llm_client.is_enabled():
        try:
            return _duty_coverage_llm(r, jd_text)
        except Exception as e:  # 网关不稳 / 返回畸形 / 证据异常，均回落  # noqa: BLE001
            reason = type(e).__name__
    ratio, note = _duty_coverage(r, jd_text)
    return ratio, f"{note}；语义判定未采信[{reason}]，已回落字面重合度", "offline_bigram"


# 软技能词只有落在「有事实支撑的成果句」里才算证据；这一组动词与 B 层成果口径同源。
_OUTCOME_VERBS = (
    "主导", "搭建", "重构", "推动", "落地", "提升", "降低", "实现", "完成",
    "增长", "减少", "交付", "统筹", "牵头", "设计", "创建", "优化", "制定",
    "带领", "管理", "打通", "沉淀", "覆盖",
)


def _soft_skill_hits(r: ParsedResume) -> tuple[list[str], str]:
    """C5 反堆词：只在 work_bullets 成果句里采信软技能词，且该句要有事实支撑。

    旧实现全文扫 SOFT_SKILL_GROUPS，构造一段「沟通协作领导抗压学习创新责任心…」
    纯标签串就能拿 3/3。规格 C5 的建议文案本就写「在经历描述中自然体现软技能证据
    （不要单独罗列）」，实现却没做作用域约束。这里补上两道：
    ① 分母复用 work_bullets（证书/教育/技能/公司信息行已被 v3.5 排除）；
    ② 该句须含可验证数字或明确成果动词；一行堆 ≥3 组软技能词且无数字 → 判标签串整行作废。
    纯规则，不引入模型：这是作用域问题，不是语义问题。
    """
    from .layer_b import QUANT_RE, work_bullets

    bullets = work_bullets(r)
    evidence_lines: list[str] = []
    tag_lines = 0
    for b in bullets:
        low = b.lower()
        n_hit = sum(1 for alts in SOFT_SKILL_GROUPS.values()
                    if any(a in low for a in alts))
        if not n_hit:
            continue
        # 「2020年」这类纯年份不算可验证量化证据：QUANT_RE 会把「年」当单位收进去，
        # 首版因此让「堆词 + 一个年份」的行蒙混过关（攻击用例仍拿 3/3）。
        no_year = re.sub(r"(?:19|20)\d{2}\s*年?", "", b)
        has_quant = bool(QUANT_RE.search(no_year))
        has_outcome = any(v in b for v in _OUTCOME_VERBS)
        # 一行堆 ≥3 组软技能词，又没有任何量化/成果动词 → 纯标签串，整行作废
        if n_hit >= 3 and not has_quant and not has_outcome:
            tag_lines += 1
            continue
        if has_quant or has_outcome:
            evidence_lines.append(low)
    hits = [name for name, alts in SOFT_SKILL_GROUPS.items()
            if any(a in ln for ln in evidence_lines for a in alts)]
    note = f"（仅采信 {len(evidence_lines)} 条有事实支撑的成果句"
    if tag_lines:
        note += f"；已排除 {tag_lines} 条纯堆词标签行"
    return hits, note + "）"


@dataclass
class CItem:
    code: str
    name: str
    score: int
    max_score: int
    evidence: str
    suggestion: str = ""
    needs_review: bool = False

    before_after = ""                    # C 层无改写对照

    @property
    def passed(self) -> bool:            # 统一读接口（scorer/items.py）
        return ratio_passed(self.score, self.max_score)


@dataclass
class LayerCResult:
    items: list[CItem] = field(default_factory=list)
    total: int = 0
    max_total: int = 25
    jd_hard_skills: list[str] = field(default_factory=list)   # 供报告呈现命中清单
    hit_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    hit_ratio: float = 0.0
    overload_warning: bool = False   # 命中率 >85% 时的收手提示
    c4_mode: str = ""                # v3.6：llm / llm_degraded / offline_bigram
    skills_source: str = ""          # JD 技能清单来源：llm / dict（词典兜底）


# 技能词典（离线兜底用）。硬技能本质是有限枚举集，用词典匹配比开放式 n-gram 稳：
# n-gram 滑窗在无分词的中文里必然产出「与私域运」「作推动项」这类伪词。
# 生产环境走 LLM 提取，本词典只保证离线链路不产生垃圾分母。
SKILL_DICT: list[str] = [
    # 数据与分析
    "SQL", "Python", "R", "SAS", "SPSS", "Excel", "PPT", "Tableau", "PowerBI", "Power BI",
    "Hive", "Spark", "Hadoop", "Flink", "ETL", "数据仓库", "数据挖掘", "数据建模",
    "数据分析", "数据看板", "指标体系", "数据埋点", "埋点", "A/B测试", "AB测试", "归因分析",
    # 产品与设计
    "Axure", "Figma", "Sketch", "Visio", "Xmind", "墨刀", "原型设计", "需求分析", "需求管理",
    "产品规划", "产品设计", "竞品分析", "用户研究", "用户画像", "用户增长", "用户体验",
    "PRD", "MRD", "BRD", "MVP", "版本管理", "灰度发布",
    # 运营与增长
    "私域运营", "社群运营", "内容运营", "活动运营", "用户运营", "增长黑客", "裂变", "投放",
    "留存", "转化率", "复购", "拉新", "促活", "GMV", "DAU", "MAU", "ROI", "LTV", "CAC",
    "SEO", "SEM", "ASO", "信息流", "KOL", "KOC",
    # 技术工程
    "Java", "Go", "C++", "C#", "JavaScript", "TypeScript", "Vue", "React", "Node",
    "Spring", "Django", "Flask", "MySQL", "PostgreSQL", "Redis", "MongoDB", "Kafka",
    "Docker", "Kubernetes", "K8s", "Linux", "Git", "Jenkins", "微服务", "分布式", "高并发",
    "机器学习", "深度学习", "NLP", "CV", "推荐算法", "TensorFlow", "PyTorch", "大模型", "RAG",
    # 管理与通用
    "项目管理", "PMP", "Scrum", "敏捷开发", "OKR", "KPI", "跨部门协作", "预算管理",
    "供应链", "财务建模", "尽职调查", "商业分析", "战略规划", "组织架构", "绩效管理",
    "Jira", "Confluence", "CRM", "ERP", "SaaS", "B端", "C端", "G端",
]


def _dict_skills(jd_text: str) -> list[str]:
    """按词典匹配 JD 中的硬技能，保持 JD 出现顺序、去重。"""
    low = jd_text.lower()
    found: list[tuple[int, str]] = []
    for s in SKILL_DICT:
        i = low.find(s.lower())
        if i >= 0:
            found.append((i, s))
    found.sort(key=lambda x: x[0])
    out, seen = [], set()
    for _, s in found:
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


# 最近一次 extract_jd_skills 的来源："llm" / "dict"（降级必须留痕，CLAUDE.md 防重复付费规则 1）
LAST_SKILLS_SOURCE = ""


def extract_jd_skills(jd_text: str, use_llm: bool = True) -> list[str]:
    """从 JD 提取硬技能清单。LLM 优先，离线用词典 + 英文技术词兜底。"""
    global LAST_SKILLS_SOURCE
    # v3.7.12：统一走主网关 llm_client（旧实现直连 LLM_API_BASE，本机未配、一直静默走词典）
    from . import llm_client
    if use_llm and llm_client.is_enabled():
        try:
            out = llm_client.chat_json(
                "你是招聘 JD 解析员。只输出 JSON，不要解释。",
                "从以下招聘 JD 中提取硬技能关键词清单（工具 / 技术 / 方法 / 平台名），8–15 个，"
                '输出 {"skills": ["..."]}。只收 JD 原文里出现的词，不要补充：\n\n' + jd_text[:3000],
                max_tokens=4000,
                check=lambda o: isinstance(o.get("skills"), list) and bool(o["skills"]),
            )
            norm_jd = re.sub(r"\s+", "", jd_text).lower()
            raw = out.get("skills") if isinstance(out, dict) else None
            skills = [str(x).strip() for x in (raw if isinstance(raw, list) else [])
                      if str(x).strip() and re.sub(r"\s+", "", str(x)).lower() in norm_jd]
            if skills:
                LAST_SKILLS_SOURCE = "llm"
                return skills[:15]
        except llm_client.LLMError:
            pass
    # 离线兜底：词典命中的中文技能 + 英文技术词，按 JD 出现顺序合并
    LAST_SKILLS_SOURCE = "dict"
    result: list[str] = _dict_skills(jd_text)
    en = [
        w for w in re.findall(r"[A-Za-z][A-Za-z0-9+#.]{1,15}", jd_text)
        if w.lower() not in STOPWORDS and len(w) >= 2
    ]
    for w in dict.fromkeys(en):
        if len(result) >= 14:
            break
        if not any(w.lower() == s.lower() for s in result):
            result.append(w)
    # 「熟悉/掌握/精通 X」结构里词典未覆盖的技能，补进来
    for m in re.finditer(r"(?:熟悉|掌握|精通|了解)\s*([\u4e00-\u9fffA-Za-z+#/]{2,12})", jd_text):
        cand = m.group(1).strip()
        if cand in NON_SKILL_WORDS or len(result) >= 14:
            continue
        if not any(cand == s or cand in s for s in result):
            result.append(cand)
    return result[:14]


# ---------------------------------------------------------------- C2 职位名（v3.7.8）
# 职级档：同档 = 近义（总监≈负责人），差一档给 2 分。档位按国内招聘常见叫法自整理。
_TITLE_LEVELS: list[tuple[int, str]] = [
    (5, r"首席|CEO|CTO|CPO|COO|CFO|副总裁|VP|总裁"),
    (4, r"总监|负责人|总经理|事业部总|head|Head|部长"),
    (3, r"高级经理|资深经理|经理|主管|组长|leader|Leader|主任"),
    (2, r"专员|工程师|分析师|设计师|顾问|助理|律师|会计|出纳|店长|专家"),
]
# 职能：命中第一个即定（顺序有意义：先具体后宽泛）
_TITLE_FUNCS: list[tuple[str, str]] = [
    ("产品", r"产品"), ("研发", r"研发|开发|技术|架构|软件|后端|前端|算法"), ("测试", r"测试|质量|QA"),
    ("运营", r"运营"), ("市场", r"市场|品牌|营销"), ("销售", r"销售|商务|BD|客户经理|大客户"),
    ("法务", r"法务|律师|合规|法律"), ("财税", r"财务|税务|财税|会计|审计|出纳"),
    ("人力", r"人力|HR|招聘|人事"), ("数据", r"数据|BI"), ("设计", r"设计|UI|UX|视觉"),
    ("风控", r"风控|风险"), ("投融资", r"投资|融资|资金|信贷|保理|租赁"), ("项目", r"项目"),
    ("餐饮门店", r"餐厅|餐饮|门店|店长"), ("客服", r"客服"), ("行政", r"行政"),
]
_LEVEL_RE = "|".join(p for _, p in _TITLE_LEVELS)


def _title_parts(title: str) -> tuple[str | None, int | None]:
    """职位名 → (职能, 职级档)；识别不到返回 None。"""
    t = unicodedata.normalize("NFKC", title or "")
    func = next((f for f, pat in _TITLE_FUNCS if re.search(pat, t)), None)
    lvl = None
    for lv, pat in _TITLE_LEVELS:            # 从高到低，「高级经理」先于「经理」被识别为 3 档
        if re.search(pat, t):
            lvl = lv
            break
    return func, lvl


def _jd_title(jd_text: str) -> str:
    """JD 职位名：先认「岗位名称 / 职位 / 招聘：X」，再退回「X经理 / 总监…」形态。"""
    t = unicodedata.normalize("NFKC", jd_text or "")
    m = re.search(r"(?:岗位名称|职位名称|招聘职位|职位|岗位|招聘)\s*[:：]\s*([^\n，。；(（]{2,20})", t)
    if m:
        return m.group(1).strip()
    m2 = re.search(rf"([\u4e00-\u9fffA-Za-z]{{2,8}}(?:{_LEVEL_RE}))", t)
    return m2.group(1) if m2 else ""


def _title_zone(r: ParsedResume) -> list[str]:
    """简历标题区（开头 8 行非空行）+ 最新一段经历头（第一个工作类标题后 3 行非空行）。"""
    from . import sections as SEC
    lines = [unicodedata.normalize("NFKC", x).strip() for x in r.full_text.split("\n")]
    nonempty = [x for x in lines if x]
    zone = nonempty[:8]
    kinds = r.line_kinds
    for i, (ln, k) in enumerate(zip(lines, kinds)):
        if k == SEC.HEADING and SEC._heading_scope(ln) == SEC.WORK:
            zone += [x for x in lines[i + 1:i + 8] if x][:3]
            break
    return zone


def _title_match(jd_title: str, zone: list[str]) -> tuple[int, str]:
    """四档：5 原样出现 / 4 职能同且职级同档 / 2 职能同、职级差一档 / 0 其他。返回 (分, 判定依据)。"""
    from . import sections
    zone_text = "\n".join(zone)
    if sections._norm(jd_title) and sections._norm(jd_title) in sections._norm(zone_text):
        return 5, f"JD 职位名「{jd_title}」原样出现在简历标题 / 最新经历中"
    jf, jl = _title_parts(jd_title)
    if not jf or not jl:
        return 0, f"JD 职位名「{jd_title}」未出现在简历标题 / 最新经历中（职能或职级无法识别，不做近义比对）"
    best, best_t = 0, ""
    for m in re.finditer(rf"[\u4e00-\u9fffA-Za-z]{{0,10}}(?:{_LEVEL_RE})", zone_text):
        cand = m.group(0)
        cf, cl = _title_parts(cand)
        if cf != jf or cl is None:
            continue
        sc = 4 if cl == jl else (2 if abs(cl - jl) == 1 else 0)
        if sc > best:
            best, best_t = sc, cand
    if best == 4:
        return 4, f"简历「{best_t}」与 JD「{jd_title}」职能相同、职级同档（近义匹配，需人工复核）"
    if best == 2:
        return 2, f"简历「{best_t}」与 JD「{jd_title}」职能相同、职级差一档（需人工复核）"
    return 0, f"JD 职位名「{jd_title}」（{jf} · 第 {jl} 档）在简历标题 / 最新经历中无同职能职位"


def _evaluate_c1(f: CFacts, r: ParsedResume, jd_text: str, text_l: str) -> None:
    """C1 事实：字面命中 ∪ 语义命中（佐证校验通过），并列可选项合并成一组、满足任一即算。

    分母 = 组数（单项各自成组）。LLM 未配置 / 调用失败时回落纯字面口径并标 c1_mode。
    """
    from . import llm_client
    skills = f.skills
    literal = {i for i, s in enumerate(skills) if _skill_hit(s, text_l)}
    hits, groups, dropped, f.c1_mode = set(literal), [], 0, "literal"
    if skills and llm_client.is_enabled():
        try:
            sem, groups, dropped = _skill_hits_llm(r, jd_text, skills)
            hits |= sem
            f.c1_mode = "llm"
        except Exception as e:     # 与 C4 同策略：网关不稳 / 返回畸形一律回落，不中断出分  # noqa: BLE001
            f.c1_mode = f"literal[{type(e).__name__}]"
    grouped = {i for g in groups for i in g}
    units = groups + [[i] for i in range(len(skills)) if i not in grouped]
    met = [u for u in units if any(i in hits for i in u)]
    covered = {i for u in met for i in u}                    # 所在组已满足的技能不再记缺口
    f.skill_groups = [[skills[i] for i in g] for g in groups]
    f.c1_units, f.c1_met, f.c1_dropped = len(units), len(met), dropped
    f.hits = [s for i, s in enumerate(skills) if i in hits]
    f.missing = [s for i, s in enumerate(skills) if i not in covered]
    f.hit_ratio = len(met) / max(len(units), 1)


def extract_c(r: ParsedResume, jd_text: str) -> CFacts:
    """C 层事实抽取：JD 技能命中、职位名比对、年限、职责覆盖、软技能 hits。不判分。"""
    f = CFacts()
    text = r.full_text
    text_l = text.lower()
    # C1 硬技能
    f.skills = extract_jd_skills(jd_text)
    f.skills_source = LAST_SKILLS_SOURCE
    _evaluate_c1(f, r, jd_text, text_l)
    # C2 职位名
    f.jd_title = _jd_title(jd_text)
    if f.jd_title:
        f.c2, f.c2_note = _title_match(f.jd_title, _title_zone(r))
    # C3 年限
    jd_years = re.search(r"(\d+)[\-–—~至]+\d*\s*年", jd_text) or re.search(r"(\d+)\s*年以上", jd_text)
    my_years = [int(y) for y in re.findall(r"(\d+)\s*年", text) if int(y) < 40]
    if jd_years and my_years:
        f.c3_need, f.c3_have = int(jd_years.group(1)), max(my_years)
    # C4 经验对齐
    f.c4_ratio, f.c4_note, f.c4_mode = _evaluate_c4(r, jd_text)
    # C5 软技能
    f.soft_hits, f.soft_note = _soft_skill_hits(r)
    return f


def score_c(f: CFacts) -> LayerCResult:
    """C 层评分：事实 → 分值 / 依据 / 整改建议。纯函数（事实里已含 LLM 结果）。"""
    res = LayerCResult()
    res.skills_source, res.jd_hard_skills = f.skills_source, f.skills
    res.hit_skills, res.missing_skills, res.hit_ratio = f.hits, f.missing, f.hit_ratio
    if res.hit_ratio > 0.85:
        res.overload_warning = True

    # C1 硬技能覆盖（6）
    if f.c1_units:
        c1_note = f"JD 硬技能命中 {f.c1_met}/{f.c1_units}（{res.hit_ratio:.0%}）"
        if f.skill_groups:
            c1_note += "；并列可选项按一项计：" + "；".join("/".join(g) for g in f.skill_groups)
        if f.c1_mode == "llm":
            c1_note += "（LLM 语义判定，佐证须在原文可查"
            c1_note += f"，{f.c1_dropped} 条缺佐证未采信）" if f.c1_dropped else "）"
        else:
            c1_note += f"（字面匹配兜底{f.c1_mode[7:]}）"
    else:
        c1_note = f"JD 硬技能命中 {len(f.hits)}/{len(f.skills)}（{res.hit_ratio:.0%}）"
    res.items.append(CItem(
        "C1", "硬技能覆盖", round(res.hit_ratio * 6), 6,
        c1_note,
        "" if not res.missing_skills else "缺口技能见下方清单（仅在与真实经历相符时自然补入）",
    ))

    # C2 职位名匹配（5）—— JD 未写职位名 → 中位 3/5 兜底（2026-11-12 拍板）
    if not f.jd_title:
        res.items.append(CItem(
            "C2", "职位名匹配", 3, 5, "JD 未写明职位名称，该项未测（按中位计分）",
            "在简历标题行直接写目标岗位名（如「产品负责人」），比任何关键词都先被看到",
        ))
    else:
        res.items.append(CItem(
            "C2", "职位名匹配", f.c2, 5, f.c2_note,
            "" if f.c2 == 5 else "简历标题或最新一段经历里写出目标职位名（含确切职位名的简历面试邀约显著更高）",
            needs_review=f.c2 in (2, 4),
        ))

    # C3 职级对齐（4）
    if f.c3_need and f.c3_have:
        aligned = f.c3_have >= f.c3_need
        res.items.append(CItem(
            "C3", "职级对齐", 4 if aligned else 2, 4,
            f"JD 要求 {f.c3_need} 年+，简历体现 {f.c3_have} 年",
            "" if aligned else "经历表述中强化与年限匹配的职责规模（带人/预算/项目数）",
            needs_review=True,
        ))
    else:
        res.items.append(CItem("C3", "职级对齐", 2, 4, "年限信息不足以自动判定", needs_review=True))

    # C4 经验对齐（7）
    res.c4_mode = f.c4_mode
    mode_label = {"llm": "LLM 语义判定", "llm_unverified": "LLM 判定（部分缺原文佐证）",
                  "offline_bigram": "字面重合度兜底"}.get(f.c4_mode, f.c4_mode)
    res.items.append(CItem(
        "C4", "经验对齐", round(f.c4_ratio * 7), 7,
        f"职责域覆盖度约 {f.c4_ratio:.0%}（{mode_label}）：{f.c4_note}",
        "核心职责域与 JD 描述对齐：把 JD 里的高频动作，换成你真实做过的那件事",
        needs_review=True,
    ))

    # C5 软技能词（3）
    res.items.append(CItem(
        "C5", "软技能词", min(len(f.soft_hits), 3), 3,
        f"命中 {len(f.soft_hits)}/7 组软技能信号" + (f"（{('、'.join(f.soft_hits))}）" if f.soft_hits else "")
        + f.soft_note,
        "在经历描述中自然体现软技能证据（不要单独罗列）",
    ))

    for it in res.items:      # 运行时校验：实跑各项满分必须与契约一致
        declared = C_ITEM_MAX.get(it.code)
        assert declared == it.max_score, f"C 层 {it.code} 实跑 max_score={it.max_score} 与契约 {declared} 不一致"
        assert it.name == _reg.BY_CODE[it.code].name, f"C 层 {it.code} 名称「{it.name}」与注册表不一致"
        assert 0 <= it.score <= it.max_score, f"C 层 {it.code} 得分 {it.score} 越界"
    res.total = sum(i.score for i in res.items)
    return res


def evaluate_layer_c(r: ParsedResume, jd_text: str) -> LayerCResult:
    """C 层入口：抽事实 → 评分。"""
    return score_c(extract_c(r, jd_text))
