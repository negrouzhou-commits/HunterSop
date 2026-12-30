"""简历解析器：把 .docx / .pdf 转成结构化的 ParsedResume，供 A 层规则判定使用。

设计约束（来自决策卡 D-20261109-04）：
- A 层必须确定性：同一文件解析结果 100% 可复现
- 解析难点（红队 3 案攻击点）：.docx 排版变体、PDF 文本提取乱码、设计师模板坐标判断误报
- 因此解析层只做"忠实提取 + 原始信号留存"，不做任何主观判断
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

try:                                  # itertools.pairwise 要 3.10+；3.9 走回退
    from itertools import pairwise
except ImportError:                   # pragma: no cover
    def pairwise(iterable):           # 与 CPython 文档等价的滑动成对
        it = iter(iterable)
        prev = next(it, None)
        for cur in it:
            yield prev, cur
            prev = cur


@dataclass
class ParsedResume:
    """解析结果。所有 A 层判定所需的原始信号都在这里。"""
    file_type: str                      # docx / pdf / unknown
    file_name: str
    full_text: str = ""                 # 按阅读顺序拼接的全文（用于字数/关键词）
    paragraphs: list[str] = field(default_factory=list)   # docx 正文段落 / pdf 文本块
    tables: list[list[list[str]]] = field(default_factory=list)  # docx 表格单元格文本
    textboxes: list[str] = field(default_factory=list)   # 文本框内文字（docx）
    header_text: str = ""               # 页眉
    footer_text: str = ""
    has_columns: bool = False           # docx 分节符检测到的分栏
    pdf_blocks: list[dict] = field(default_factory=list)  # pdf 文本块 [(x0,y0,x1,y1,text)]
    pdf_gutters: list = field(default_factory=list)      # v3.7.10：[(页号, 竖缝 x)]，双栏页才有
    pdf_keywords: str = ""                               # v3.7.10：PDF 元数据 Keywords（水印候选）
    images_count: int = 0
    pages: int = 0                      # 实际页数（PDF 精确；docx 无原生分页，为 0，由 A8 估）
    page_width: float = 0.0             # 首页宽度（pt）。横版 A4 = 打印缩放 + ATS 阅读顺序错乱
    page_height: float = 0.0            # 首页高度（pt）
    fonts: set = field(default_factory=set)   # pdf 中出现的字体名
    font_sizes: set = field(default_factory=set)
    parse_warnings: list[str] = field(default_factory=list)  # 解析过程中的异常记录

    # ---------- 派生信号（供 A 层直接消费） ----------
    @property
    def has_table_layout(self) -> bool:
        """正文是否主要用表格排版（表格单元格字符占比 > 40%）。"""
        total = sum(len(c) for t in self.tables for row in t for c in row)
        return total > 0 and total > 0.4 * max(len(self.full_text), 1)
    @property
    def pdf_continuations(self) -> list[bool] | None:
        """PDF 每行是否是上一行被版面折断的续行（v3.6.10，规格 §三bis）。

        与 ``full_text.split("\\n")`` 等长；没有坐标（docx、测试夹具）返回 None，
        由调用方退回宽度推断。用 PDF 里真实的字坐标判断，不靠字数猜：

        必要条件（缺一不接）：
        - 上一行右端顶到正文右边界（本页长行右端中位数，差 ≤ 4 个字高）——排满了才可能被折断；
        - 两行字号相近（字高比 0.75–1.33）；
        - 上一行不以句末标点收尾，本行不以项目符号 / 编号开头；
        - 本行紧跟上一行：同页且行距 ≤ 本页常规行距 × 1.25；或跨页且本行在新页顶部。
        并满足一种版式（条目开头在左端的位置与续行不同）：
        ① 悬挂缩进：本行左端缩进到上一行符号之后（「• xxx / 　xxx」）；
        ② 首行缩进：本行左端比上一行更靠左、但不超过 6 个字高（「　　1、xxx / xxx」；更远是另一栏）；
        ③ 左端对齐：本行与上一行左端对齐，且行距不超过常规行距 × 1.12
           （条目之间常有段后距，同一条目内的折行没有）。
        """
        import re as _re
        blocks = self.pdf_blocks
        lines = self.full_text.split("\n")
        if not blocks or len(blocks) != len(lines) or "top" not in blocks[0]:
            return None
        end_re = _re.compile(r"[。；！？.!?;]\s*$")
        item_re = _re.compile(r"^\s*(?:[•·▪◦‣\-*●○■□➢►]|\d{1,2}\s*[.．、)）])")
        right: dict[int, float] = {}
        top_of: dict[int, float] = {}
        pitches: dict[int, list[float]] = {}
        # v3.7.10：双栏页按（页, 栏）分组算右边界与常规行距；续行不得跨栏
        key = lambda x: (x["page"], x.get("col", 0))
        for x in blocks:
            top_of[x["page"]] = min(top_of.get(x["page"], 1e9), x["top"])
        # 正文右边界：本页长行右端的中位数，不取最大值——右对齐的日期、页眉会把最大值撑出去
        # （余婷语料最大值 568，正文实际排到 512–529 就折行）
        for k in {key(x) for x in blocks}:
            xs = sorted(x["x1"] for x in blocks if key(x) == k)
            longs = [v for v in xs if v >= xs[-1] * 0.7] or xs
            right[k] = longs[len(longs) // 2]
        for x, y in pairwise(blocks):
            d = y["top"] - x["top"]
            if key(x) == key(y) and x["h"] * 0.9 <= d <= x["h"] * 3.0:
                pitches.setdefault(key(x), []).append(d)
        # 常规行距：本页相邻行距的下四分位（行内折行最紧，段落 / 条目间更松）
        base = {pg: sorted(v)[len(v) // 4] for pg, v in pitches.items() if v}
        out = [False] * len(blocks)
        for i in range(1, len(blocks)):
            a, b = blocks[i - 1], blocks[i]
            h = max(a["h"], 1.0)
            if item_re.match(b["text"]) or end_re.search(a["text"]):
                continue
            if a.get("col", 0) != b.get("col", 0):
                continue                              # 不跨栏
            if a["x1"] < right[key(a)] - 4 * h:
                continue
            if not (0.75 <= b["h"] / h <= 1.33):     # 字号不同不是同一段（标题、侧栏姓名）
                continue
            if a["page"] == b["page"]:
                d = b["top"] - a["top"]
                pitch = base.get(key(a), d)
                if not (0 < d <= pitch * 1.25):
                    continue
            else:                                     # 跨页：本行必须是新页的第一行
                d, pitch = 0.0, 1.0
                if b["page"] != a["page"] + 1 or b["top"] > top_of[b["page"]] + 2:
                    continue
            dx = b["x0"] - a["x0"]
            hanging = item_re.match(a["text"]) is not None and 2 < dx <= 6 * h
            first_indent = -6 * h <= dx < -2 * h / 3   # 太远是另一栏（双栏简历侧栏），不算
            aligned = abs(dx) <= 2 and d <= pitch * 1.12
            out[i] = hanging or first_indent or aligned
        return out

    @property
    def landscape(self) -> bool:
        """页面是否为横向（宽 > 高）。横版 A4 打印会缩到 70%，ATS 按行读也会乱序。"""
        return bool(self.page_width and self.page_height
                    and self.page_width > self.page_height)

    @property
    def word_count(self) -> int:
        """中文按字、英文按词计。"""
        cn = len(re.findall(r"[\u4e00-\u9fff]", self.full_text))
        en = len(re.findall(r"[A-Za-z]{2,}", self.full_text))
        return cn + en

    @property
    def line_kinds(self) -> list[str]:
        """与 ``full_text.split("\\n")`` 严格等长的行级区块角色（v3.5）。

        证书/教育/技能/公司信息行不再被当成工作成果条目。只在 full_text 上派生，
        PDF 与 DOCX 两条解析路径自动覆盖；不改 full_text 本身，A 层判定不受影响。
        这是结构信号派生，不是主观评分判断。
        """
        from .sections import classify_lines, layout_headings
        layout = None
        if self.pdf_blocks and len(self.pdf_blocks) == len(self.full_text.split("\n")):
            layout = layout_headings(self.pdf_blocks)   # v3.6.13：PDF 版式标题
        kinds = classify_lines(self.full_text, layout)
        # v3.7.10：PDF 元数据 Keywords（≥12 字）原样出现在正文的那一行按平台水印处理
        kw = (self.pdf_keywords or "").strip()
        if len(kw) >= 12:
            from .sections import CONTACT
            for i, ln in enumerate(self.full_text.split("\n")):
                if kw[:12] in ln:
                    kinds[i] = CONTACT
        return kinds


# v3.6.13：粗体字体名（PDF 嵌入字体名里的字重标记）。Medium 不算：苹方 Medium 常用于正文强调
_BOLD_FONT_RE = re.compile(r"(bold|black|heavy|semibold|demibold|demi|[-,]B$|W[6-9]$)", re.IGNORECASE)


def parse_file(path: str | Path) -> ParsedResume:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".docx":
        return _parse_docx(p)
    if suffix == ".pdf":
        return _parse_pdf(p)
    raise ValueError(f"不支持的文件类型: {suffix}（工具仅处理 .docx / .pdf）")


def _table_cells_dedup(tbl) -> list[list[str]]:
    """逐行取单元格文字，合并单元格只取一次（规格 §三bis v3.6.1）。

    python-docx 的 ``row.cells`` 按网格列返回，横向合并（gridSpan）和纵向合并
    （vMerge）的单元格会被重复返回同一个 ``_tc``。实测猎聘导出档 298 次读取里
    127 次是重复，公司名 ×3、职位 ×5 进了全文与 B 层分母。
    去重键是 ``_tc`` 元素本身（持有引用，避免 ``id()`` 被回收后复用）。
    """
    seen: list = []
    rows: list[list[str]] = []
    for row in tbl.rows:
        out: list[str] = []
        for c in row.cells:
            tc = c._tc
            if any(tc is s for s in seen):
                continue
            seen.append(tc)
            out.append(c.text.strip())
        rows.append(out)
    return rows


def _parse_docx(p: Path) -> ParsedResume:
    import docx  # python-docx
    from docx.oxml.ns import qn

    r = ParsedResume(file_type="docx", file_name=p.name)
    try:
        doc = docx.Document(str(p))
    except Exception as e:  # noqa: BLE001
        r.parse_warnings.append(f"文档打开失败: {e}")
        return r

    # 正文段落
    for para in doc.paragraphs:
        t = para.text.strip()
        if t:
            r.paragraphs.append(t)

    # 表格
    for tbl in doc.tables:
        r.tables.append(_table_cells_dedup(tbl))

    # 文本框（w:txbxContent）
    for tb in doc.element.body.iter(qn("w:txbxContent")):
        texts = [n.text for n in tb.iter(qn("w:t")) if n.text]
        if texts:
            r.textboxes.append("".join(texts))

    # 页眉页脚 + 页面方向（横向 A4 打印缩 70%、ATS 读序错乱，属 A8 硬伤）
    try:
        for sec in doc.sections:
            r.header_text += sec.header.paragraphs[0].text if sec.header.paragraphs else ""
            r.footer_text += sec.footer.paragraphs[0].text if sec.footer.paragraphs else ""
        if doc.sections:
            s0 = doc.sections[0]
            r.page_width = float(s0.page_width or 0)
            r.page_height = float(s0.page_height or 0)
    except Exception:  # noqa: BLE001
        r.parse_warnings.append("页眉页脚读取异常")

    # 分栏（w:cols 指定 num > 1）
    for cols in doc.element.body.iter(qn("w:cols")):
        num = cols.get(qn("w:num"))
        if num and int(num) > 1:
            r.has_columns = True

    # 图片计数
    try:
        r.images_count = sum(1 for s in doc.inline_shapes)
    except Exception:  # noqa: BLE001, S110
        pass

    # 字体（样式采样）
    try:
        for para in doc.paragraphs[:60]:
            for run in para.runs:
                if run.font.name:
                    r.fonts.add(run.font.name)
                if run.font.size:
                    r.font_sizes.add(round(run.font.size.pt, 1))
    except Exception:  # noqa: BLE001, S110
        pass

    r.full_text = "\n".join(r.paragraphs + r.textboxes)
    # 表格文字并入全文（联系方式常藏在基本信息表里；ATS 解析虽乱序但通常能读到）
    table_text = "\n".join(c for t in r.tables for row in t for c in row if c)
    if table_text:
        r.full_text = r.full_text + "\n" + table_text
    if r.header_text:
        r.full_text = r.full_text + "\n" + r.header_text
    return r


def _parse_pdf(p: Path) -> ParsedResume:
    import pdfplumber

    r = ParsedResume(file_type="pdf", file_name=p.name)
    try:
        with pdfplumber.open(str(p)) as pdf:
            r.pages = len(pdf.pages)
            r.images_count = sum(len(pg.images) for pg in pdf.pages)
            if pdf.pages:
                r.page_width = float(pdf.pages[0].width or 0)
                r.page_height = float(pdf.pages[0].height or 0)
            for pi, pg in enumerate(pdf.pages):
                words = pg.extract_words(use_text_flow=False, keep_blank_chars=False)
                if not words:
                    continue
                # v3.6.13：逐字字号与字体，供版式标题识别（只读，不改文本拼接）
                pchars = [c for c in pg.chars if (c.get("text") or "").strip()]
                # v3.7.10：双栏按竖向空白缝切开，先读左栏再读右栏（规格 §三bis v3.7.10）
                gutter = _find_gutter(words, float(pg.width or 0))
                if gutter is not None:
                    groups = [[w for w in words if w["x1"] <= gutter],
                              [w for w in words if w["x1"] > gutter]]
                    r.pdf_gutters.append((pi, gutter))
                else:
                    groups = [words]
                # 生成文本块（按行聚合同 y 的词）
                for col, gw in enumerate(groups):
                    _emit_rows(r, gw, pchars, pi, col)
            r.full_text = "\n".join(r.paragraphs)
            try:   # v3.7.10：PDF 元数据 Keywords 视为平台水印候选
                kw = (pdf.metadata or {}).get("Keywords") or ""
                if isinstance(kw, bytes):
                    kw = kw.decode("utf-8", "ignore")
                r.pdf_keywords = str(kw).strip()
            except Exception:  # noqa: BLE001, S110
                pass
    except Exception as e:  # noqa: BLE001
        r.parse_warnings.append(f"PDF 解析失败: {e}")
    return r


def _find_gutter(words: list, width: float) -> float | None:
    """字级竖缝：从各起始高度往下，找页宽 15%–85% 内一路无字跨越的竖缝。

    要求竖缝覆盖本页 ≥60% 的字、左右两侧各 ≥12% 的字（思路参考 easycv-parser layout.ts，
    只借鉴思路）。返回缝的 x 坐标，单栏返回 None。
    """
    if not words or width <= 0:
        return None
    tot = sum(len(w["text"]) for w in words) or 1
    for y0 in sorted({round(w["top"]) for w in words})[:40]:
        ws = [w for w in words if w["top"] >= y0]
        t2 = sum(len(w["text"]) for w in ws) or 1
        if t2 / tot < 0.6:
            break
        best = None
        for x in range(int(width * 0.15), int(width * 0.85), 3):
            if any(w["x0"] < x < w["x1"] for w in ws):
                continue
            left = sum(len(w["text"]) for w in ws if w["x1"] <= x) / t2
            if left >= 0.12 and 1 - left >= 0.12:
                cand = (min(left, 1 - left), x)
                if best is None or cand > best:
                    best = cand
        if best:
            return float(best[1])
    return None


def _emit_rows(r: ParsedResume, words: list, pchars: list, pi: int, col: int) -> None:
    """一栏内按行聚合同 y 的词，写入 pdf_blocks / paragraphs。"""
    rows: dict[float, list] = {}
    for w in words:
        rows.setdefault(round(w["top"] / 4) * 4, []).append(w)
    for yc in sorted(rows):
        ws = sorted(rows[yc], key=lambda w: w["x0"])
        line_text = " ".join(w["text"] for w in ws)
        hs = sorted(w["bottom"] - w["top"] for w in ws)
        lt = min(w["top"] for w in ws)
        lb = max(w["bottom"] for w in ws)
        cs = [c for c in pchars
              if lt - 1 <= c["top"] and c["bottom"] <= lb + 1
              and ws[0]["x0"] - 1 <= c["x0"] and c["x1"] <= ws[-1]["x1"] + 1]
        sizes = sorted(float(c.get("size") or 0) for c in cs)
        r.pdf_blocks.append({
            "x0": ws[0]["x0"], "x1": ws[-1]["x1"],
            "y0": yc, "y1": yc + 12,
            "text": line_text,
            # v3.6.10：折行判定用的真实几何（页号 / 真实行顶 / 中位字高）；v3.7.10：栏号
            "page": pi, "top": lt, "h": hs[len(hs) // 2], "col": col,
            # v3.6.13：版式标题识别用（中位字号 / 粗体字符占比）
            "size": sizes[len(sizes) // 2] if sizes else 0.0,
            "bold": (sum(1 for c in cs if _BOLD_FONT_RE.search(c.get("fontname") or ""))
                     / len(cs)) if cs else 0.0,
        })
        r.paragraphs.append(line_text)
        for w in ws:
            if "fontname" in w:
                r.fonts.add(w["fontname"].split("+")[-1])
            sz = round(w.get("height", 0), 1)
            if sz > 4:
                r.font_sizes.add(sz)
