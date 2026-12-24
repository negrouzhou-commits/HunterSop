"""A 层判定：可解析性 32 分，纯脚本规则，零主观、可复现。

来源：闲鱼简历诊断评分体系 v2.2 规格（Jobscan / Rezi / Resume Worded 合并本土化）
红队修正 incorporated：
- A4 区分"仅页首小表格"（扣 2）与"全文表格排版"（扣满 5）
- A5 国内校招贴照片为常见要求：提示不扣死分（扣 1）
- v2.2 起 A9 只测「日期能否解析并按序」（2 分），空窗/职级/覆盖度等内容判断移入 B11
- v2.2 起 A8 判真实页数而非字数，字数判据由 B9 独占（原为重复计分）
- v2.2 起个人信息清洁度并入 A1（原散落在 map10.privacy_flags 的 L2 现场判定）
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class AFacts:
    """A 层事实：逐项的可数结果，不含分数与文案。"""
    phone: bool = False
    email: bool = False
    priv_hits: list = field(default_factory=list)
    fancy: list = field(default_factory=list)
    has_std: bool = False
    heading_sections: list = field(default_factory=list)   # 模型判定的标题区块（离线时为空）
    date_fmt_counts: list = field(default_factory=list)
    has_table_layout: bool = False
    n_tables: int = 0
    has_columns: bool = False
    n_textboxes: int = 0
    images: int = 0
    n_fonts: int = 0
    sizes: list = field(default_factory=list)
    file_name: str = ""
    bad_name: str = ""
    good_ext: bool = False
    word_count: int = 0
    est: bool = False
    pages: int = 0
    landscape: bool = False
    years: list = field(default_factory=list)
    intervals: list = field(default_factory=list)   # 工作/项目区间（月序），文档顺序
    mixed_punct: int = 0
    half_in_cn: int = 0

from . import registry as _reg
from .parser import ParsedResume


@dataclass
class AItem:
    code: str
    name: str
    passed: bool
    score: int          # 得分
    max_score: int
    detail: str         # 判定依据（报告中逐条呈现）
    fix: str = ""       # 整改建议
    subs: dict = field(default_factory=dict)  # 复合项子信号（如 A1 的 phone/email/privacy）

    # 统一读接口（scorer/items.py::ScoredItem）：报告层按 evidence / suggestion 读
    @property
    def evidence(self) -> str:
        return self.detail

    @property
    def suggestion(self) -> str:
        return self.fix

    before_after = ""          # A 层无改写对照
    needs_review = False       # A 层是机器可数事实，不标人工复核


@dataclass
class LayerAResult:
    items: list[AItem] = field(default_factory=list)
    total: int = 0
    max_total: int = 32


PHONE_RE = re.compile(r"1[3-9]\d{9}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
DATE_PATTERNS = [
    (r"\d{4}[.\-/]\d{1,2}\s*[–\-—至~]\s*\d{4}[.\-/]\d{1,2}", "2023.06–2025.08"),
    (r"\d{4}\s*年\s*\d{1,2}\s*月\s*[–\-—至~]\s*(\d{4}\s*年\s*\d{1,2}\s*月|至今)", "2023年6月–2025年8月"),
    # 兼容年-简写区间与「2011 至今」式单边区间（资料库验证发现的真实写法）。
    # 两侧必须形如年份（19xx/20xx），避免「5000–6000」等数字区间被误判为日期。
    (r"(?:19|20)\d{2}\s*年?\s*[–\-—至~]\s*((?:19|20)\d{2}\s*年?|至今)", "2011–2016 / 2011 至今"),
]
STD_SECTIONS = ["教育", "工作经历", "工作", "实习", "项目经历", "项目", "技能", "职业", "经验"]
FANCY_TITLE_HINTS = ["我的历程", "成长足迹", "关于我", "简历之王", "个人风采"]
JOB_BOARD_WATERMARKS = ["BOSS直聘", "猎聘", "智联招聘", "前程无忧", "58同城", "拉勾"]
PLATFORM_DEFAULT_FIELDS = ["暂无跳槽打算", "在职，暂不", "期望薪资面议"]

# 分值契约：改任何一项的 max 都必须同步这里，否则 import 期报错（与 B 层同机制）
# 分值来源：scorer/registry.py（唯一声明处）
A_ITEM_MAX: dict[str, int] = {d.code: d.max for d in _reg.layer("A")}
A_MAX_TOTAL = 32
assert sum(A_ITEM_MAX.values()) == A_MAX_TOTAL, (
    f"A 层分值口径错误：{len(A_ITEM_MAX)} 项之和 {sum(A_ITEM_MAX.values())} ≠ 标称 {A_MAX_TOTAL}"
)

# 与全局口径快照交叉校验：防止「改了本文件、忘了 version.py」造成两处标称不同步
from . import version as _v

assert _v.A_MAX_TOTAL == A_MAX_TOTAL and _v.A_ITEM_COUNT == len(A_ITEM_MAX), (
    f"A 层与 version.py 口径不一致：本文件 {A_MAX_TOTAL}/{len(A_ITEM_MAX)} 项，"
    f"version.py {_v.A_MAX_TOTAL}/{_v.A_ITEM_COUNT} 项"
)


def _privacy_hits(r: ParsedResume) -> list[str]:
    """高风险个人信息的命中清单（原 map10.privacy_flags，v2.2 下沉至 L1）。

    只收「不该出现在简历里」的项：完整身份证号、招聘平台水印与导出时间戳、
    平台默认字段。QQ 邮箱前缀不扣分——国内属常态，且不影响录用判断。
    """
    text = r.full_text
    hits: list[str] = []
    if re.search(r"(?<!\d)\d{17}[\dXx](?!\d)", text):
        hits.append("身份证号未脱敏")
    for w in JOB_BOARD_WATERMARKS:
        if w in text:
            hits.append(f"残留{w}水印")
    if re.search(r"(导出时间|更新时间)\s*[:：]\s*\d{4}", text):
        hits.append("平台导出时间戳")
    for w in PLATFORM_DEFAULT_FIELDS:
        if w in text:
            hits.append(f"平台默认字段「{w}」")
            break
    return hits


def extract_a(r: ParsedResume, headings: list[str] | None = None) -> AFacts:
    """A 层事实抽取：只回答「有什么、多少」，不判分、不写依据文案。"""
    f = AFacts()
    # A1 联系方式与个人信息
    f.phone = bool(PHONE_RE.search(r.full_text + r.header_text))
    f.email = bool(EMAIL_RE.search(r.full_text + r.header_text))
    f.priv_hits = _privacy_hits(r)
    # A2 章节标题
    f.fancy = [t for t in FANCY_TITLE_HINTS if t in r.full_text]
    f.has_std = any(any(s in p[:12] for s in STD_SECTIONS) for p in r.paragraphs)
    f.heading_sections = [h for h in (headings or []) if h]
    # A3 日期格式
    f.date_fmt_counts = [(len(re.findall(pat, r.full_text)), label) for pat, label in DATE_PATTERNS]
    # A4 表格 / 分栏 / 文本框
    f.has_table_layout = r.has_table_layout
    f.n_tables = len(r.tables)
    f.has_columns = bool(r.has_columns or getattr(r, "pdf_gutters", None))
    f.n_textboxes = len(r.textboxes)
    # A5 图片
    f.images = r.images_count
    # A6 字体字号
    f.n_fonts = len(r.fonts)
    f.sizes = sorted(r.font_sizes)
    # A7 文件命名
    f.file_name = r.file_name
    m = re.search(r"(final|最终|最新|副本|\(\d+\)|v\d|新建)", r.file_name, re.IGNORECASE)
    f.bad_name = m.group() if m else ""
    f.good_ext = r.file_name.lower().endswith((".pdf", ".docx"))
    # A8 页数（docx 无原生分页，按 1200 字/页 估算）
    CHARS_PER_PAGE = 1200
    f.word_count = r.word_count
    f.est = r.pages <= 0
    f.pages = max(1, round(r.word_count / CHARS_PER_PAGE)) if f.est and r.word_count else r.pages
    f.landscape = bool(r.landscape)
    # A9 日期可解析与倒序
    f.years = re.findall(r"(20\d{2})\s*[.\-/年–\-—至~]", r.full_text)
    # v3.7.18 修 A9：旧实现把全文年份摊平成一列比较，同一段「2021/10—2026/11」的起 < 止
    # 就判「未倒序」，任何跨 2 年以上的经历都会误扣。改为只比每段区间的起点（与 B11 同一套区间抽取，
    # 已排除教育区间）；摊平的 years 只在抽不到 ≥2 段区间时兜底。
    import datetime as _dt

    from .layer_b import (
        _work_intervals,  # 延迟导入：layer_b 不依赖 layer_a，这里避免顶层耦合
    )
    _t = _dt.date.today()
    f.intervals = _work_intervals(r.full_text, (_t.year, _t.month))
    # A10 标点规范
    f.mixed_punct = len(re.findall(r"[\u4e00-\u9fff]\s*,\s*[\u4e00-\u9fff]", r.full_text))
    f.half_in_cn = len(re.findall(r"[\u4e00-\u9fff]\(|[\u4e00-\u9fff]\)", r.full_text))
    return f


def _a9_reverse_ok(intervals: list[tuple[int, int]]) -> bool:
    """区间按文档顺序排列时，各段起点是否倒序（近 → 远）。

    - 嵌在此前任一段区间之内的区间跳过，不参与比较：经历下的子项目（「2024/09-2025/01」），
      以及单列「项目经验」区块里落在某段工作期内的项目；
    - 容差沿用旧口径：起点年份比上一段晚 1 年以内仍算倒序（并行 / 交接期）。
    """
    top: tuple[int, int] | None = None
    seen: list[tuple[int, int]] = []
    for s, e in intervals:
        if any(s >= a and e <= b for a, b in seen):
            continue
        seen.append((s, e))
        if top and s // 12 > top[0] // 12 + 1:
            return False
        top = (s, e)
    return True


def score_a(f: AFacts) -> LayerAResult:
    """A 层评分：事实 → 分值 / 通过与否 / 判定依据 / 整改建议。纯函数。"""
    res = LayerAResult()
    add = res.items.append

    # A1 联系方式与个人信息清洁度（3）= 手机 1 + 邮箱 1 + 无高风险敏感信息 1
    a1_subs = {"phone": 1 if f.phone else 0, "email": 1 if f.email else 0, "privacy": 0 if f.priv_hits else 1}
    score = sum(a1_subs.values())
    if score == 3:
        add(AItem("A1", "联系方式与个人信息", True, 3, 3,
                  "检测到 11 位手机号与规范邮箱，无身份证号/招聘平台水印残留", subs=a1_subs))
    else:
        why = []
        if not f.phone:
            why.append("缺少 11 位手机号")
        if not f.email:
            why.append("缺少规范邮箱")
        if f.priv_hits:
            why.append("含敏感信息：" + "、".join(f.priv_hits))
        fix = []
        if not f.phone or not f.email:
            fix.append("页首姓名下方补齐手机号与邮箱")
        if f.priv_hits:
            fix.append("删除身份证号、招聘平台水印与导出时间戳；住址只写到城市")
        add(AItem("A1", "联系方式与个人信息", False, score, 3, "；".join(why), "；".join(fix), subs=a1_subs))

    # A2 章节标题（4）—— v3.7.16：以模型判定的标题区块为准（须有工作/项目类标题），没给则退回词表
    a2_ok = any(h in ("work", "project") for h in f.heading_sections) if f.heading_sections else f.has_std
    if a2_ok and not f.fancy:
        add(AItem("A2", "章节标题", True, 4, 4, "使用标准章节标题"))
    elif f.fancy:
        add(AItem("A2", "章节标题", False, 1, 4, f"花式标题：{('、'.join(f.fancy))}",
                  "改为标准标题：教育背景 / 工作经历 / 项目经历 / 技能"))
    else:
        seen = "、".join(f.heading_sections) if f.heading_sections else ""
        detail = ("未检测到工作 / 项目类标题（教育、技能等标题不算）" + (f"，现有：{seen}" if seen else "")
                  if f.heading_sections else "未检测到标准章节标题")
        add(AItem("A2", "章节标题", False, 2, 4, detail,
                  "为各板块添加标准标题（教育背景/工作经历/项目经历/技能）"))

    # A3 日期格式（4）
    dates_found = sum(c for c, _ in f.date_fmt_counts)
    if dates_found == 0:
        add(AItem("A3", "日期格式", False, 0, 4, "未检测到可解析的起止日期",
                  "每段经历标注起止时间，格式统一（如 2023.06–2025.08）"))
    elif len([c for c, _ in f.date_fmt_counts if c > 0]) > 1:
        add(AItem("A3", "日期格式", False, 2, 4, "全文混用了多种日期格式",
                  "全文统一为一种格式（推荐 2023.06–2025.08）"))
    else:
        add(AItem("A3", "日期格式", True, 4, 4,
                  f"日期格式统一（{f.date_fmt_counts[0][1]} 风格，{dates_found} 处）"))

    # A4 表格/分栏/文本框（5）
    penalty, reasons = 0, []
    if f.has_table_layout:
        penalty += 5
        reasons.append("正文以表格排版为主（表格字符占比 > 40%）")
    elif f.n_tables:
        penalty += 2
        reasons.append(f"存在 {f.n_tables} 张小表格（常见于基本信息表）")
    # v3.7.11：双栏不扣分（2026-11-17 用户拍板，PDF 与 docx 一律不扣；只在依据里提示）
    col_note = "；双栏排版（不扣分）" if f.has_columns else ""
    if f.n_textboxes:
        penalty += 2
        reasons.append(f"{f.n_textboxes} 处文本框文字（部分解析器整块丢弃）")
    penalty = min(penalty, 5)
    if penalty == 0:
        add(AItem("A4", "表格/文本框", True, 5, 5, "无表格排版、无文本框" + col_note))
    else:
        add(AItem("A4", "表格/文本框", False, 5 - penalty, 5, "；".join(reasons) + col_note,
                  "改为单栏纯文本排版：所有内容从上到下排列，不用表格和文本框"))

    # A5 图片（2）
    if f.images == 0:
        add(AItem("A5", "图片", True, 2, 2, "无图片"))
    else:
        add(AItem("A5", "图片", False, 1, 2, f"检测到 {f.images} 张图片（头像/图标）",
                  "删除装饰性图标；证件照视目标系统要求保留"))

    # A6 字体字号（3）
    bad_size = [s for s in f.sizes if s < 9 or (s > 13 and len(f.sizes) == 1)]
    if f.n_fonts <= 2 and not bad_size:
        add(AItem("A6", "字体字号", True, 3, 3, f"字体 {f.n_fonts} 种、字号 {f.sizes[:4]} 合规"))
    else:
        why = []
        if f.n_fonts > 2:
            why.append(f"字体 {f.n_fonts} 种")
        if bad_size:
            why.append(f"异常字号 {bad_size}")
        add(AItem("A6", "字体字号", False, 1, 3, "；".join(why), "全文统一 1–2 种字体，正文 10–12pt"))

    # A7 文件命名（3）
    if f.bad_name:
        add(AItem("A7", "文件格式与命名", False, 1, 3, f"文件名不专业（命中 '{f.bad_name}'）",
                  '命名规范："张三-目标岗位-简历.pdf"'))
    elif not f.good_ext:
        add(AItem("A7", "文件格式与命名", False, 1, 3, "非 PDF/Word 格式", "导出为 PDF 投递"))
    else:
        add(AItem("A7", "文件格式与命名", True, 3, 3, f"文件命名规范（{f.file_name}）"))

    # A8 页数（4）—— 判「几页」，不判字数（字数由 B9 独占）
    suffix = "（按字数估算，docx 无原生分页）" if f.est else ""
    land_note = "；页面为横向（建议纵向 A4）" if f.landscape else ""
    pages, land = f.pages, f.landscape
    if pages <= 0:
        add(AItem("A8", "页数", False, 0, 4, "页数未测（无法确定页数），需人工补判" + land_note,
                  "确认总页数控制在 1–2 页"))
    elif pages <= 2:
        add(AItem("A8", "页数", not land, 3 if land else 4, 4, f"{pages} 页{suffix}{land_note}",
                  "改为纵向 A4，横版打印会缩小、机器读也会串行" if land else ""))
    elif pages == 3:
        add(AItem("A8", "页数", False, 1 if land else 2, 4, f"{pages} 页，超出 1–2 页惯例{suffix}{land_note}",
                  "压到 2 页内：删与目标岗位无关的早期经历；并改为纵向 A4"))
    else:
        add(AItem("A8", "页数", False, 0 if land else 1, 4, f"{pages} 页，明显过长{suffix}{land_note}",
                  "压到 2 页内，细节留到面试讲" + ("；并改为纵向 A4" if land else "")))

    # A9 日期可解析与倒序（2）
    if len(f.intervals) >= 2 or len(f.years) >= 2:
        if len(f.intervals) >= 2:
            ordered = _a9_reverse_ok(f.intervals)
        else:
            seq = [int(y) for y in f.years]
            ordered = all(seq[i] >= seq[i + 1] - 1 for i in range(len(seq) - 1))
        if ordered:
            add(AItem("A9", "日期可解析与倒序", True, 2, 2, "起止时间可解析，且按时间倒序排列"))
        else:
            add(AItem("A9", "日期可解析与倒序", False, 1, 2, "日期可解析，但未按倒序排列",
                      "按时间倒序排列：最近的经历放最前"))
    else:
        add(AItem("A9", "日期可解析与倒序", False, 0, 2, "无法解析出可用的起止时间",
                  "为每段经历补「20XX.XX–20XX.XX」格式的起止时间"))

    # A10 标点规范（2）
    if f.mixed_punct + f.half_in_cn <= 3:
        add(AItem("A10", "标点规范", True, 2, 2, "中英标点混用/全半角问题 ≤3 处"))
    else:
        add(AItem("A10", "标点规范", False, 0, 2,
                  f"中英标点混用 {f.mixed_punct} 处、半角括号 {f.half_in_cn} 处",
                  "统一中文语境使用全角标点（，。（））；英文技术词内用半角"))

    for it in res.items:      # 运行时校验：实跑满分必须与契约一致
        declared = A_ITEM_MAX.get(it.code)
        assert declared == it.max_score, f"A 层 {it.code} 实跑 max_score={it.max_score} 与契约 {declared} 不一致"
        assert it.name == _reg.BY_CODE[it.code].name, f"A 层 {it.code} 名称「{it.name}」与注册表不一致"
        assert 0 <= it.score <= it.max_score, f"A 层 {it.code} 得分 {it.score} 越界"
    res.total = sum(i.score for i in res.items)
    return res


def evaluate_layer_a(r: ParsedResume, headings: list[str] | None = None) -> LayerAResult:
    """A 层入口：抽事实 → 评分。headings = LLM 判定的标题区块（work/project/…），None 时退回词表。"""
    return score_a(extract_a(r, headings))
