"""区块标签层（P0，2026-11-23）：只服务审计与呈现，不改 line_kinds、不参与评分。

现有 `sections.line_kinds` 是「这一行能不能参评」的粗粒度角色；本模块在其之上给每行
补一个**语义区块**：基本信息 / 求职意向 / 联系方式 / 自我评价 / 教育 / 工作经历 /
项目经验 / 技能 / 证书 / 语言能力 / 附加信息 / 平台信息。

区块由标题词表 + 作用域传播决定：
  - 标题词表命中 → 切区块（子标签如「职责业绩：」「项目描述：」不算标题）；
  - 第一个标题之前的行按内容逐行推断（姓名/性别→基本信息，电话/邮箱→联系方式，
    求职意向→求职意向，平台声明→平台信息）；
  - 项目块内的项目名、日期、字段行都留在「项目经验」，不再靠行角色猜。

不改变 `ParsedResume` 与任何评分函数；调用方只读返回结果。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

BASIC = "基本信息"
INTENT = "求职意向"
CONTACT = "联系方式"
SUMMARY = "自我评价"
EDUCATION = "教育"
WORK = "工作经历"
PROJECT = "项目经验"
SKILL = "技能"
CERT = "证书"
LANGUAGE = "语言能力"
EXTRA = "附加信息"
PLATFORM = "平台信息"
OTHER = "其他"

BLOCKS = [BASIC, INTENT, CONTACT, SUMMARY, EDUCATION, WORK, PROJECT, SKILL,
          CERT, LANGUAGE, EXTRA, PLATFORM, OTHER]

# 区块标题词表（按优先级；命中即切块）
_HEADINGS = [
    (INTENT, ("求职意向", "求职目标", "期望职位", "期望岗位")),
    (CONTACT, ("联系方式", "联系信息")),
    (BASIC, ("基本信息", "个人信息", "个人资料")),
    (SUMMARY, ("自我评价", "个人简介", "个人优势", "优势亮点", "职业概况", "个人总结", "个人评价")),
    (EDUCATION, ("教育背景", "教育经历")),
    (WORK, ("工作经历", "工作经验", "职业经历", "主要经历")),
    (PROJECT, ("项目经历", "项目经验", "主要项目")),
    (SKILL, ("职业技能", "技能标签", "技能水平", "专业技能", "技能清单")),
    (CERT, ("资格证书", "证书资质", "证书", "资质")),
    (LANGUAGE, ("语言能力",)),
    (EXTRA, ("附加信息", "其他信息")),
]

# 子标签：以冒号结尾、描述某字段，不能当区块标题
_SUBLABELS = re.compile(
    r"(职责业绩|工作内容|项目描述|项目职责|项目业绩|项目职务|所在公司|所在部门|"
    r"汇报对象|下属人数|工作地点|月\s*薪|薪\s*资|公司简介|工作职责)\s*[:：]\s*$"
)

_DATE = re.compile(r"(?:19|20)\d{2}")
_DURATION = re.compile(r"\d+\s*个月")
_DATE_NOISE = re.compile(r"\d|年|月|日|至今|今|present|[-–—./\s]|至|[（）()]")
# 带职位词的「职位 + 日期」不是纯日期行（如「副总裁 2018-03 至 2020-02」）
_TITLE_WORD = re.compile(r"(经理|总监|专家|主管|负责人|工程师|分析师|顾问|助理|专员|董事|总裁|副总|VP|CEO|CFO|CTO)")

_PHONE = re.compile(r"(?:手机|电话|微信|tel|phone|mobile)", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+|邮箱|e-?mail", re.IGNORECASE)
_ADDRESS = re.compile(r"(?:地址|居住地|linkedin|http)", re.IGNORECASE)
_INTENT = re.compile(r"(?:求职意向|求职目标|期望职位|期望岗位|期望薪资|期望城市)")
_PLATFORM = re.compile(r"(?:声明|操作时间|操作人|联系TA|简历编号|更新时间|仅供公司招聘|猎聘)")
_PERSONAL = re.compile(r"(?:^|[\s｜|])(?:男|女|生日|出生|民族|籍贯|年龄|学历|本科|硕士|专科|博士|工作\d+年)")
_NAME = re.compile(r"^[一-鿿·]{2,4}$")
_EDU_HEAD = re.compile(r"(?:学校|大学|学院|毕业|专业)")


def _n(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def is_date_line(text: str) -> bool:
    t = _n(text)
    rest = _DATE_NOISE.sub("", _DURATION.sub("", t))
    return bool(t) and len(t) <= 40 and bool(_DATE.search(t)) \
        and len(rest) <= 4 and not _TITLE_WORD.search(rest) and not t.endswith("。")


def clean_heading(text: str) -> str:
    t = _n(text)
    t = re.sub(r"^[\s|｜]+", "", t)
    t = re.sub(r"[\s|｜]+$", "", t)
    return t.strip("：:")


def heading_block(text: str) -> str | None:
    """命中区块标题返回块名；子标签（职责业绩：等）不切块。"""
    t = _n(text)
    if _SUBLABELS.search(t):
        return None
    h = clean_heading(t)
    for block, words in _HEADINGS:
        for w in words:
            if h == w:
                return block
            rest = h[len(w):] if h.startswith(w) else ""
            if rest and rest.strip() and rest[0] in " /｜|·-":
                return block
    return None


def infer_pre_block(text: str) -> str:
    """第一个区块标题之前的行：按内容推断。"""
    t = _n(text)
    if _PLATFORM.search(t):
        return PLATFORM
    if _INTENT.search(t):
        return INTENT
    if _EMAIL.search(t) or _PHONE.search(t) or _ADDRESS.search(t):
        return CONTACT
    if _PERSONAL.search(t) or _NAME.match(t):
        return BASIC
    if _EDU_HEAD.search(t) and not _PERSONAL.search(t):
        return EDUCATION
    return BASIC


def is_sublabel(text: str) -> bool:
    return bool(_SUBLABELS.search(_n(text)))


@dataclass
class BlockRow:
    id: str
    text: str
    rule: str
    block: str
    heading: bool = False
    sublabel: bool = False
    date: bool = False


def _fallback_block(x: dict, role: str) -> str:
    """没有任何标题时按行角色兜底（只影响审计标签，不影响评分）。"""
    if role in ("personal",):
        return BASIC
    if role == "summary":
        return SUMMARY
    if role == "education":
        return EDUCATION
    if role == "skill":
        return SKILL
    if role == "certificate":
        return CERT
    if role in ("company", "achievement", "duty"):
        return WORK
    rule = x.get("rule", "")
    if rule == "contact":
        return CONTACT if (_PHONE.search(_n(x["text"])) or _EMAIL.search(_n(x["text"])) or _ADDRESS.search(_n(x["text"]))) else BASIC
    return {"work": WORK, "company": WORK, "education": EDUCATION,
            "skill": SKILL, "summary": SUMMARY, "certificate": CERT}.get(rule, OTHER)


def annotate(lines: list[dict], llm_roles: dict[str, str] | None = None) -> list[BlockRow]:
    """lines：build_lines(r) 的 [{id,text,rule}]；返回带区块标签的行。"""
    llm_roles = llm_roles or {}
    first = next((i for i, x in enumerate(lines) if heading_block(x["text"])), len(lines))
    current = BASIC
    out: list[BlockRow] = []
    for i, x in enumerate(lines):
        t = _n(x["text"])
        h = heading_block(t)
        if h:
            current = h
            block = h
        elif first == len(lines):          # 全篇没有标题：逐行兜底
            block = _fallback_block(x, llm_roles.get(x["id"], ""))
        elif i < first:
            block = infer_pre_block(t)
        else:
            block = current
        out.append(BlockRow(
            id=x["id"], text=x["text"], rule=x.get("rule", ""), block=block,
            heading=bool(h), sublabel=is_sublabel(t), date=is_date_line(t),
        ))
    return out


def annotate_resume(r, llm_roles: dict[str, str] | None = None) -> list[BlockRow]:
    from .layer_b_lines import build_lines
    return annotate(build_lines(r), llm_roles)
