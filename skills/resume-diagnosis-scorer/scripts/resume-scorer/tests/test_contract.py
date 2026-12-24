"""分值契约（pytest 版，2026-11-17 由 check_contract.py 按版本小节拆出，断言原文未改）。

每个版本小节一个测试函数。小节之间的共享数据（如 S05 造的 anno_res）不再靠同一个 main() 里的局部变量传递：
测试开始时按 _DEPS 先静默运行它依赖的小节、取出变量再运行本节，所以任意一个测试都能单独跑。
check() 是软断言：一节里的全部检查都跑完，结束时一次报出所有失败（与旧脚本「失败也继续」一致）。

用法（在 scripts/resume-scorer/ 下）：
  python3 check_contract.py            # 入口不变，内部调用 pytest
  python3 -m pytest tests -q           # 直接用 pytest
  python3 -m pytest tests -k s29       # 只跑一个小节
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from scorer import analysis as RP
from scorer import report_markdown as RM
from scorer import version as V
from scorer.layer_a import (
    A_ITEM_MAX,
    A_MAX_TOTAL,
    AItem,
    LayerAResult,
    evaluate_layer_a,
)
from scorer.layer_b import (
    B_MAX_TOTAL,
    B_SPEC,
    BItem,
    LayerBResult,
    evaluate_layer_b,
    evaluate_layer_b_offline,
)
from scorer.layer_c import C_ITEM_MAX, C_MAX_TOTAL, evaluate_layer_c
from scorer.parser import ParsedResume

TOTAL_MAX = 100
CHECKS = 0                 # 计入报告的断言数（不含依赖小节的静默重跑）
_FAILS: list[str] = []
_SILENT = False


def check(cond: bool, msg: str, detail: str = "") -> None:
    global CHECKS
    if _SILENT:
        return
    CHECKS += 1
    if not cond:
        _FAILS.append(msg + (f"　{detail}" if detail else ""))


def _s00():
    # 小节 00：开头：标称口径 / 版本戳 / 未测不兜底
    check(A_MAX_TOTAL + B_MAX_TOTAL + C_MAX_TOTAL == TOTAL_MAX,
          "三层标称之和 = 100",
          f"{A_MAX_TOTAL}+{B_MAX_TOTAL}+{C_MAX_TOTAL}={A_MAX_TOTAL+B_MAX_TOTAL+C_MAX_TOTAL}")
    check(V.A_MAX_TOTAL == A_MAX_TOTAL, "version.py 的 A 标称 = 层内标称",
          f"{V.A_MAX_TOTAL} vs {A_MAX_TOTAL}")
    check(V.B_MAX_TOTAL == B_MAX_TOTAL, "version.py 的 B 标称 = 层内标称",
          f"{V.B_MAX_TOTAL} vs {B_MAX_TOTAL}")
    check(V.C_MAX_TOTAL == C_MAX_TOTAL, "version.py 的 C 标称 = 层内标称",
          f"{V.C_MAX_TOTAL} vs {C_MAX_TOTAL}")
    check(V.NO_JD_AXES_MAX == 73, "无 JD 归一化基数 = 73（94 − 岗位匹配 21）",
          f"{V.NO_JD_AXES_MAX}")

    # 2. 各项明细求和
    check(sum(A_ITEM_MAX.values()) == A_MAX_TOTAL, "A_ITEM_MAX 十项之和 = 标称",
          f"{sum(A_ITEM_MAX.values())} / {len(A_ITEM_MAX)} 项")
    check(sum(C_ITEM_MAX.values()) == C_MAX_TOTAL, "C_ITEM_MAX 五项之和 = 标称",
          f"{sum(C_ITEM_MAX.values())} / {len(C_ITEM_MAX)} 项")
    check(sum(s["max"] for s in B_SPEC) == B_MAX_TOTAL, "B_SPEC 十一项之和 = 标称",
          f"{sum(s['max'] for s in B_SPEC)} / {len(B_SPEC)} 项")
    check(V.ITEM_COUNT == len(A_ITEM_MAX) + len(B_SPEC) + len(C_ITEM_MAX),
          "version.py 的项数 = 实际项数",
          f"{V.ITEM_COUNT} vs {len(A_ITEM_MAX)+len(B_SPEC)+len(C_ITEM_MAX)}")

    # 3. 实跑：构造最小简历，三层得分不得越界
    res = ParsedResume(
        file_type="pdf",
        file_name="张三-产品经理-简历.pdf",
        full_text="个人简介：8 年产品经验，主导 3 个千万级项目，GMV 增长 35%。"
                  "13800138000 a@b.com 教育背景 本科 工作经历 2020.06–2025.08",
        paragraphs=[
            "个人简介：8 年产品经验，主导 3 个千万级项目，GMV 增长 35%",
            "13800138000 a@b.com",
            "教育背景 本科",
            "工作经历 2020.06–2025.08",
        ],
        header_text="13800138000 a@b.com",
        images_count=0,
        fonts={"宋体"},
        font_sizes={10.5},
    )
    a = evaluate_layer_a(res)
    b = evaluate_layer_b_offline(res)
    c = evaluate_layer_c(res, "产品经理 5 年经验 数据 增长")

    for name, layer in (("A", a), ("B", b), ("C", c)):
        check(layer.total <= layer.max_total, f"{name} 层得分不越界",
              f"{layer.total}/{layer.max_total}")
        item_sum = sum(i.max_score for i in layer.items)
        check(item_sum == layer.max_total, f"{name} 层各项满分之和 = 层标称",
              f"{item_sum} vs {layer.max_total}")
        check(layer.total == sum(i.score for i in layer.items),
              f"{name} 层总分 = 各项之和", f"{layer.total}")

    full = a.max_total + b.max_total + c.max_total
    check(full == TOTAL_MAX, "实跑三层满分之和 = 100", f"实际 {full}")
    check(a.total + b.total + c.total <= full, "实跑总分 ≤ 满分",
          f"{a.total + b.total + c.total}/{full}")

    # 4. 未测不许按满分兜底（B11 假阳性回归测试）
    blank = ParsedResume(
        file_type="docx", file_name="空白简历.docx", full_text="姓名 张三",
        paragraphs=["姓名 张三"], header_text="", images_count=0,
        fonts={"宋体"}, font_sizes={10.5},
    )
    b_blank = evaluate_layer_b_offline(blank)
    b11 = next(i for i in b_blank.items if i.code == "B11")
    unmeasured = [k for k, v in b11.subs.items() if v is None]
    check(b11.subs.get("ladder") is not False or "ladder" not in b11.subs,
          "B11 无头衔时不伪造职级信号", f"subs={b11.subs}（未测={unmeasured}）")
    check(not (b11.score == b11.max_score and unmeasured),
          "B11 存在未测项时不得拿满分", f"{b11.score}/{b11.max_score}")

    # 5. A8 不判字数（字数归 B9，修复重复计分）
    a_blank = evaluate_layer_a(blank)
    a8 = next(i for i in a_blank.items if i.code == "A8")
    check("目标" not in a8.detail and "600" not in a8.detail,
          "A8 判页数、不判字数（避免与 B9 重复计分）", a8.detail[:40])
    return locals()


def _s01(a, b, c):
    # 小节 01：6. v3.0：4 轴聚合契约
    # ===== 6. v3.0：4 轴聚合契约 =====
    from scorer.axes import (
        AX_MAX,
        AXES,
        AXES_ORDER,
        TAG_ITEMS,
        compute_axes,
    )
    check(sum(AX_MAX.values()) == 94, "4 轴上限之和 = 94（C3 4 分、B8 2 分不计分）",
          f"{AX_MAX}")
    check(V.AXES_GRAND_MAX == 94 and V.AX_MAX_TOTALS == AX_MAX,
          "version.py 轴上限 = axes.py 轴上限", "")
    codes = set()
    for ax in AXES_ORDER:
        s = AXES[ax]
        check(not (codes & s), f"轴「{ax}」与前轴无重叠", "")
        codes |= s
    check(codes | set(TAG_ITEMS) ==
          {f"A{i}" for i in range(1, 11)} | {f"B{i}" for i in (1, 3, 4, 5, 6, 7, 8, 9, 10, 11)} | {f"C{i}" for i in range(1, 6)},
          "4 轴 + 标签覆盖全部 25 项", "")
    # 轴上限 = 该轴各项满分之和（从实跑结果交叉核对）
    v = compute_axes(a, b, c)
    for ax in v.axes:
        expect = sum(i.max_score for i in ax.items)
        check(ax.max_score == expect, f"轴「{ax.name}」上限 = 成员项满分之和",
              f"{ax.max_score} vs {expect}")
    check(sum(i.max_score for i in v.tags_of("岗位硬约束")) == 4, "标签 C3 满分 4（不计分）", "")
    # v3.7.14：B8 转不计分诊断提示——不进任何轴，判定结果仍在，改它的分不动能力分
    check(all("B8" not in AXES[ax] for ax in AXES_ORDER) and TAG_ITEMS.get("B8") == "诊断提示",
          "v3.7.14：B8 不属任何轴，归「诊断提示」", f"{TAG_ITEMS}")
    check([i.code for i in v.tags_of("诊断提示")] == ["B8"],
          "v3.7.14：B8 判定结果作为诊断提示透出", "")
    _b8 = next(i for i in b.items if i.code == "B8")
    _orig = _b8.score
    _b8.score = 0 if _orig else _b8.max_score
    _v2 = compute_axes(a, b, c)
    _b8.score = _orig
    check(_v2.raw == v.raw and _v2.normalized == v.normalized,
          "v3.7.14：B8 分值变化不改能力分与总分", f"{_v2.raw} vs {v.raw}")
    check(v.raw == sum(ax.score for ax in v.axes if not ax.untested), "能力分 = 各实测轴之和",
          f"{v.raw}")
    check(v.raw_max == 94, "带 JD 能力分上限 = 94", f"{v.raw_max}")
    check(v.normalized == round(v.raw / v.raw_max * 100) or v.gate_applied,
          "归一化 = round(能力分/96×100)（或封顶覆盖）", f"{v.normalized}")
    check(0 <= v.normalized <= 100, "归一化总分 ∈ [0, 100]", f"{v.normalized}")

    # 门槛封顶分支：机器可读 15/28 (54%<60%)，其余满分 → 77 压到 60
    items_g = [AItem(k, k, False, g, m, "") for k, m, g in
               [("A1", 3, 1), ("A2", 4, 3), ("A3", 4, 2), ("A4", 5, 4), ("A5", 2, 1),
                ("A6", 3, 1), ("A7", 3, 1), ("A8", 4, 0), ("A9", 2, 1), ("A10", 2, 1)]]
    a_g = LayerAResult(items=items_g)
    a_g.total = sum(i.score for i in items_g)
    b_full = LayerBResult(items=[BItem(s["code"], s["name"], s["max"], s["max"], "", "") for s in B_SPEC])
    b_full.total = B_MAX_TOTAL
    v_g = compute_axes(a_g, b_full, None)
    check(v_g.gate_applied and v_g.normalized == 60,
          "门槛封顶：机器可读 <60% 时归一化总分压到 60",
          f"机器可读 {v_g.axis['机器可读'].score}/28 → {v_g.normalized}（封顶={v_g.gate_applied}）")
    # 反例：机器可读及格时不封顶
    items_ok = [AItem(k, k, True, m, m, "") for k, m in
                [("A1", 3), ("A2", 4), ("A3", 4), ("A4", 5), ("A5", 2),
                 ("A6", 3), ("A7", 3), ("A8", 4), ("A9", 2), ("A10", 2)]]
    a_ok = LayerAResult(items=items_ok)
    a_ok.total = 32
    v_ok = compute_axes(a_ok, b_full, None)
    check(not v_ok.gate_applied and v_ok.normalized == round(v_ok.raw / v_ok.raw_max * 100),
          "机器可读及格时不触发封顶", f"{v_ok.normalized}")

    # 9. 呈现层契约（2026-11-11 输出打磨：优先级队列 / 一句话诊断 / 折叠）
    from scorer.axes import compute_axes
    # A 层构造：A1 失分 0/3，A8 失分 1/4（结构轴），其余满分
    _a_spec = {"A1": (0, 3), "A8": (1, 4)}
    a_gap = LayerAResult(items=[
        (AItem(code, name, False, sc, mx, "构造", "修复") if code in _a_spec
         else AItem(code, name, True, mx, mx, "构造", ""))
        for code, name, mx in [
            ("A1", "联系方式", 3), ("A2", "章节标题", 4), ("A3", "日期格式", 4),
            ("A4", "表格分栏", 5), ("A5", "图片", 2), ("A6", "字体字号", 3),
            ("A7", "文件格式", 3), ("A8", "页数", 4),
            ("A9", "日期可解析与倒序", 2), ("A10", "标点规范", 2),
        ]
        for (sc, mx) in [_a_spec.get(code, (mx, mx))]
    ])
    a_gap.total = 1
    v_gap = compute_axes(a_gap, b_full, None)
    gaps = RP._collect_gaps(v_gap)
    check(all(g["code"] != "B11" for g in gaps),
          "优先级队列不含不可改项 B11", f"队列 {len(gaps)} 条")
    check(all(0 < g["gain"] <= {"A1": 3, "A8": 4}.get(g["code"], 99) for g in gaps),
          "队列条目均为真实失分（gain>0 且不超项满分）")
    prio = RP._priority_section(v_gap)
    check(prio == [] or sum(1 for ln in prio if ln[:1].isdigit()) <= 5,
          "优先级队列 ≤5 条")
    diag = RP._one_line_diagnosis(v_gap)
    check("联系方式" in diag,
          "一句话诊断取可补分最大的失分项（gain 平分取修复更快的）",
          "A1/A8 均可补 3 → 取耗时 1 分钟的联系方式")
    bullets_txt = RM._axis_bullets(b_full.items)
    check("### ✅" not in bullets_txt and "已达标项" in bullets_txt,
          "B 类满分项折叠为单行，不展开小节")
    # B9 与 A8 同判据：A8 已失分时 B9 不重复进队列
    b_dup = LayerBResult(items=[
        BItem(s["code"], s["name"], s["max"], s["max"], "", "")
        if s["code"] != "B9" else BItem("B9", "信息密度", 0, 2, "", "")
        for s in B_SPEC
    ])
    v_dup = compute_axes(a_gap, b_dup, None)
    check(sum(1 for g in RP._collect_gaps(v_dup) if g["code"] == "B9") == 0,
          "A8 失分时 B9 不重复进队列（同一行判据）")
    return locals()


def _s02():
    # 小节 02：v3.1：LLM 判定层契约
    # ================= v3.1：LLM 判定层契约 =================
    from scorer import llm_client
    from scorer.layer_b_lines import _band
    from scorer.layer_b_lines import _norm as _ln_norm

    # 1) 分档映射必须与离线模式同口径（换判定器不换口径）
    off_bands = [(0.10, 0), (0.20, 3), (0.40, 6), (0.70, 10)]
    check(all([0, 3, 6, 10][_band(r, [0.15, 0.30, 0.50])] == s for r, s in off_bands),
          "LLM 判定复用离线分档（10/6/3/0 四档同口径）",
          "；".join(f"{r:.0%}→{s}" for r, s in off_bands))
    # 2) 边界从严：贴近分档线时取低档，不许把边界运气算成客户分数
    check([0, 3, 6, 10][_band(0.52, [0.15, 0.30, 0.50])] == 6,
          "比例擦线（52%）按从严口径取低档 6 分")
    check([0, 3, 6, 10][_band(0.62, [0.15, 0.30, 0.50])] == 10,
          "比例明确达标（62%）正常取 10 分")
    # 3) v3.7.0 原文强校验：证据必须是该行原文的子串（NFKC + 去空白），改词 / 补数字过不了
    src = "主导重构订单中台，支撑日订单量从 30 万提升至 120 万"
    _sub = lambda ev, line: bool(ev) and _ln_norm(ev) in _ln_norm(line)
    check(_sub("主导重构订单中台", src), "原文证据校验：逐字片段通过")
    check(_sub("支撑日订单量从30万提升至120万", src), "原文证据校验：空白差异不影响")
    check(not _sub("日均订单 500 万", src), "原文证据校验：编造数字被拦下")
    check(not _sub("主导升级订单中台", src), "原文证据校验：改词被拦下")
    check(_sub("中台公共模块抽象（核心）", "中台公共模块抽象（核⼼）：提出并主导业务"),
          "原文证据校验：模型还原 CJK 部首变体后仍通过（NFKC）")
    # 5) v3.7.0：未配置 / 调用失败时直接报错，不回落离线、不出报告（项目原则 1，用户拍板）
    from scorer.layer_b import LLMRequiredError
    saved = dict(os.environ)
    try:
        os.environ["RESUME_LLM_ENV_FILE"] = "/dev/null"
        for k in ("RESUME_LLM_BASE_URL", "RESUME_LLM_API_KEY", "RESUME_LLM_MODEL",
                  "LLM_API_BASE", "LLM_API_KEY", "LLM_MODEL"):
            os.environ.pop(k, None)
        llm_client.reset_config()
        check(not llm_client.is_enabled(), "未配置密钥时识别为 LLM 不可用")
        demo = ParsedResume(file_type="docx", file_name="t.docx",
                            full_text="负责日常运营工作。", paragraphs=["负责日常运营工作。"])
        try:
            evaluate_layer_b(demo, "负责日常运营工作。")
            _raised = False
        except LLMRequiredError:
            _raised = True
        check(_raised, "v3.7.0：未配置 LLM 时 B 层抛 LLMRequiredError，不静默回落离线")
        res = evaluate_layer_b(demo, "负责日常运营工作。", offline=True)
        check(res.judge_mode.startswith("offline") and res.total >= 0,
              "v3.7.0：显式 offline=True 仍可跑链路调试（标离线模式）", f"mode={res.judge_mode}")
    finally:
        os.environ.clear()
        os.environ.update(saved)
        llm_client.reset_config()
    # 6) 密钥不得出现在任何对外文本里
    fake = llm_client.LLMConfig(base_url="http://x", api_key="sk-abcdefghijklmnop", model="m")
    check("sk-abcdefghijklmnop" not in llm_client._scrub(
        "HTTP 401: invalid key sk-abcdefghijklmnop", fake),
        "异常信息自动抹掉 API Key，不泄漏到报告")
    # 7) v3.6.3：截断回复（思考 token 挤占额度）不缓存、加倍额度重试
    import tempfile as _tf
    _o_post, _o_cfg, _o_dir = llm_client._post, llm_client.get_config, llm_client.CACHE_DIR
    _seen_tokens: list[int] = []

    def _trunc_post(cfg, system, user, max_tokens):
        _seen_tokens.append(max_tokens)
        if len(_seen_tokens) == 1:
            return '{"bullets":[{"text":"负责集团税务', {}       # 截断稿：JSON 未闭合
        return '{"bullets":[], "ok": true}', {}

    _fcfg = llm_client.LLMConfig(base_url="http://x", api_key="sk-x", model="m", max_retries=2)
    try:
        with _tf.TemporaryDirectory() as _cd:
            llm_client.CACHE_DIR = Path(_cd)
            llm_client.get_config = lambda: _fcfg
            llm_client._post = _trunc_post
            got = llm_client.chat_json("s", "u-trunc", max_tokens=5000)
            check(got.get("ok") is True and _seen_tokens == [5000, 10000],
                  "v3.6.3：截断回复判为不完整，加倍 max_tokens 重试后取完整稿", str(_seen_tokens))
            cached = [json.loads(p.read_text(encoding="utf-8"))["content"] for p in Path(_cd).glob("*.json")]
            check(len(cached) == 1 and llm_client._json_ok(cached[0]),
                  "v3.6.3：截断稿不进缓存，缓存里只有完整稿")
    finally:
        llm_client._post, llm_client.get_config, llm_client.CACHE_DIR = _o_post, _o_cfg, _o_dir
    # 8) v3.6.8：配置文件值带引号可用；切兜底模型沿用显式协议
    _saved_env = dict(os.environ)
    try:
        with _tf.TemporaryDirectory() as _ed:
            _ef = Path(_ed) / "llm.env"
            _ef.write_text('RESUME_LLM_BASE_URL="https://gw.example"\nRESUME_LLM_API_KEY=\'sk-q\'\n'
                           'RESUME_LLM_MODEL="claude-opus-5-5"\nRESUME_LLM_FALLBACKS=glm-5.3-claude\n'
                           'RESUME_LLM_PROTOCOL=anthropic\n', encoding="utf-8")
            for k in list(os.environ):
                if k.startswith("RESUME_LLM_") or k in ("LLM_API_BASE", "LLM_API_KEY", "LLM_MODEL"):
                    os.environ.pop(k)
            os.environ["RESUME_LLM_ENV_FILE"] = str(_ef)
            _qc = llm_client.load_config()
            check(_qc is not None and _qc.base_url == "https://gw.example" and _qc.api_key == "sk-q"
                  and _qc.model == "claude-opus-5-5",
                  "v3.6.8：配置文件值带单/双引号时去引号（照抄 SKILL.md 示例可用）")
            _seen: list[tuple[str, str]] = []

            def _fb_post(cfg, system, user, max_tokens):
                import urllib.error
                _seen.append((cfg.model, cfg.resolved_protocol()))
                if cfg.model.startswith("claude"):
                    raise urllib.error.HTTPError("u", 503, "no_available_providers", {}, None)
                return '{"ok": true}', {}

            _o_bk, _o_post2, _o_cfg2, _o_dir2 = llm_client._backoff, llm_client._post, llm_client.get_config, llm_client.CACHE_DIR
            try:
                llm_client._backoff = lambda a: 0
                llm_client._post = _fb_post
                llm_client.get_config = lambda: _qc
                llm_client.CACHE_DIR = Path(_ed) / "cache"
                llm_client.chat_json("s", "u-fallback", max_tokens=100)
            finally:
                llm_client._backoff, llm_client._post, llm_client.get_config, llm_client.CACHE_DIR = _o_bk, _o_post2, _o_cfg2, _o_dir2
            check(("glm-5.3-claude", "anthropic") in _seen and ("glm-5.3-claude", "openai") not in _seen,
                  "v3.6.8：切换兜底模型沿用显式配置的协议（不按模型名重猜）", str(_seen))
    finally:
        os.environ.clear()
        os.environ.update(_saved_env)
        llm_client.reset_config()
    return locals()


def _s03(v_gap):
    # 小节 03：v3.2：HTML 皮肤契约（阶段 3）
    # ================= v3.2：HTML 皮肤契约（阶段 3） =================
    from scorer import report_html as RH

    html_doc = RH.build_html(ParsedResume(file_type="pdf", file_name="测试.pdf",
                                          full_text="x", paragraphs=["x"]), v_gap)
    check("<html" in html_doc and "</html>" in html_doc and "外部" not in html_doc[:200],
          "HTML 为自包含单文件（内联样式，无外部依赖）")
    check("fonts.googleapis" not in html_doc and "<script" not in html_doc,
          "HTML 不引外部字体、不依赖脚本")
    check(RH._grade_key("优秀") == "ok" and RH._grade_key("需整改") == "warn"
          and RH._grade_key("建议重写") == "fatal",
          "等级三档映射语义色（ok/warn/fatal）")
    b, a = RH._split_rw("「负责日常运营」→「主导运营，效率提升 30%」")
    check(b == "负责日常运营" and a == "主导运营，效率提升 30%",
          "改写对照可拆为原句/改写两段（贴原句药丸）")
    check(RH._split_rw("不是标准格式") == ("不是标准格式", ""),
          "改写对照格式不符时原样回退，不崩溃")
    check(v_gap.tags_of("岗位硬约束") == [] and "岗位硬约束" not in html_doc,
          "标签块只在存在标签项时渲染")
    # HTML 里的数字必须与 markdown 同源：总分、轴分、队列条数一致
    md_doc = RM.build_report(ParsedResume(file_type="pdf", file_name="测试.pdf",
                                          full_text="x", paragraphs=["x"]), v_gap)
    check(f'">{v_gap.normalized}<span>' in html_doc and f"总分：{v_gap.normalized}" in md_doc,
          "HTML 与 Markdown 总分同源")
    for ax in v_gap.axes:
        if ax.untested:
            continue
        check(f"<b>{ax.score}</b>/{ax.max_score}" in html_doc,
              f"HTML 与 Markdown 轴分同源（{ax.name} {ax.score}/{ax.max_score}）")
    # 判定三态在 HTML 头部可见
    check("未接入 LLM" in html_doc, "离线模式 HTML 头部标注链路调试模式")
    return locals()


def _s04():
    # 小节 04：v3.2.1：LLM 输入完整性（表格排版 docx）
    # ================= v3.2.1：LLM 输入完整性（表格排版 docx） =================
    from run import to_markdown

    r_tbl = ParsedResume(file_type="docx", file_name="表格.docx",
                         full_text="甲" * 1000, paragraphs=["甲" * 10])
    check(len(to_markdown(r_tbl)) == 1000,
          "内容排在大表格的 docx：LLM 输入退回全文（曾致整层判定失败）",
          f"paragraphs 仅 {len(''.join(r_tbl.paragraphs))} 字 / 全文 1000 字")
    r_norm = ParsedResume(file_type="docx", file_name="常规.docx",
                          full_text="甲" * 100, paragraphs=["甲" * 60, "甲" * 40])
    check(to_markdown(r_norm) == "甲" * 60 + "\n" + "甲" * 40,
          "常规简历按段落顺序还原，不被全文覆盖")
    return locals()


def _s05():
    # 小节 05：v3.3：批注版简历（稿件中心呈现）
    # ================= v3.3：批注版简历（稿件中心呈现） =================
    from scorer.layer_b import QUANT_RE, Finding

    # 1) QUANT_RE 单位覆盖（曾漏判「30 名员工」「8 年经验」为无量化）
    for s in ("招聘 30 名员工", "8 年经验", "节省 20 万元", "带队 50 人", "处理 120 单"):
        check(bool(QUANT_RE.search(s)), f"量化识别覆盖常用单位：{s}")

    # 2) findings：text 必须是原文的保序子序列（空白可异），且两模式都有产出
    anno_res = ParsedResume(
        file_type="pdf", file_name="批注夹具.pdf",
        full_text="餐厅经理 | 某某烧烤 | 2016 年 9 月至今\n"
                  "负责门店日常运营管理，包括排班与库存控制\n"
                  "通过控制加班与提高运营效率，将成本减少 7%\n"
                  "招聘和雇用超过 30 名员工并培训指导\n"
                  "个人简介：10 年餐饮运营经验",
        paragraphs=["餐厅经理 | 某某烧烤 | 2016 年 9 月至今",
                    "负责门店日常运营管理，包括排班与库存控制",
                    "通过控制加班与提高运营效率，将成本减少 7%",
                    "招聘和雇用超过 30 名员工并培训指导",
                    "个人简介：10 年餐饮运营经验"],
        header_text="", images_count=0, fonts={"宋体"}, font_sizes={10.5})
    b_doc = evaluate_layer_b_offline(anno_res)
    check(len(b_doc.findings) > 0, "离线模式导出逐条 findings（非空）",
          f"{len(b_doc.findings)} 条")
    nrm = re.sub(r"\s+", "", anno_res.full_text)
    bad = [f for f in b_doc.findings
           if not f.text or re.sub(r"\s+", "", f.text) not in nrm]
    check(not bad, "findings 每条 text 都是简历原文的保序子序列",
          f"违规 {len(bad)} 条" + (f"：{bad[0].text[:30]}" if bad else ""))
    check(all(f.pills or f.good for f in b_doc.findings),
          "findings 每条要么带病名药丸要么标绿达标")

    # 3) 头行/地址/链接不出现在逐条药丸里（呈现级过滤，计分分母不动）
    meta_resume = ParsedResume(
        file_type="docx", file_name="头行.docx",
        full_text="餐厅经理 | 某某公司 | 2020 年 1 月至今\n"
                  "linkedin.com/in/someone\n负责门店日常运营管理，包括排班与库存。",
        paragraphs=["餐厅经理 | 某某公司 | 2020 年 1 月至今",
                    "linkedin.com/in/someone",
                    "负责门店日常运营管理，包括排班与库存。"],
        header_text="", images_count=0, fonts={"宋体"}, font_sizes={10.5})
    b_meta = evaluate_layer_b_offline(meta_resume)
    check(not any("linkedin" in f.text or "|" in f.text for f in b_meta.findings),
          "链接行与「职位|公司|日期」头行不进逐条药丸")

    # 4) 批注稿渲染：自包含、无脚本、分数同源、未挂靠结论兜底不丢失
    from scorer.axes import compute_axes as _ca
    from scorer.report_annotated import render_annotated
    v_doc = _ca(evaluate_layer_a(anno_res), b_doc, None)
    anno = render_annotated(anno_res, v_doc, b_doc.findings)
    check("<script" not in anno.lower() and "http://" not in anno and "https://" not in anno,
          "批注稿自包含：无脚本、无外链")
    check(f">{v_doc.normalized}<small>" in anno, "批注稿与 Markdown 总分同源")
    check('class="pill hard"' in anno and 'class="pill good"' in anno,
          "批注稿药丸三态渲染（硬伤红标 + 达标绿标）")
    ghost = render_annotated(anno_res, v_doc,
                             b_doc.findings + [Finding(text="这句原稿里根本不存在", pills=["无量化"])])
    check("未定位原句" in ghost and "这句原稿里根本不存在" in ghost,
          "挂不回原句的结论兜底进整页批注，不悄悄丢失")
    check("整页批注" in anno, "文档级失分项进整页批注条")
    return locals()


def _s06(Finding, RH, anno_res, b_doc, html_doc, v_doc, v_gap):
    # 小节 06：v3.4：交付版（一条动线 / 双段总-分-总 / I 档 C）
    # ============ v3.4：交付版（一条动线 / 双段总-分-总 / I 档 C） ============
    from scorer import report_delivery as RD

    dv = RD.build_delivery_html(anno_res, v_doc, b_doc.findings)
    check("<html" in dv and "<script" not in dv.lower()
          and "http://" not in dv and "https://" not in dv,
          "交付版自包含：单文件、无脚本、无外链")
    parts = dv.split('<div class="page')
    check(len(parts) == 4, "交付版三段：P1 判决页 / 稿件长卷 / P.last 行动总账与依据层")
    md_doc2 = RM.build_report(anno_res, v_doc)
    check(f'>{v_doc.normalized}<small>' in dv and f"总分：{v_doc.normalized}" in md_doc2,
          "交付版与 Markdown 总分同源")
    for ax in v_doc.axes:
        if ax.untested:
            continue
        check(f'<div class="pts">{ax.score}/{ax.max_score}</div>' in dv,
              f"交付版与 Markdown 轴分同源（{ax.name} {ax.score}/{ax.max_score}）")
    check('class="qrow2"' not in parts[1] and 'class="next"' in parts[1],
          "J：P1 队列收成 1 行先修方向，全量队列不在 P1")
    check('class="qrow2"' in parts[3] and 'class="notes"' in parts[3]
          and 'class="detail"' in parts[3],
          "J + B：P.last 承载全量 Top5、口径与逐项明细")
    check('class="manuscript"' in parts[2] and 'class="glyph"' in parts[2],
          "E：稿件长卷作为中段，行首字形栏不丢")
    check('class="cta"' not in dv and "从第 1 项" not in dv
          and "→ 稿件层" not in dv and "href=" not in dv,
          "H：交付版无 CTA、无箭头跳转承诺")
    check(all(x in dv for x in ("--brand-mid:#3D6691", "--brand-light:#A8BDD4",
                                "--brand-pale:#DDE8F1")),
          "I 档 C：品牌蓝明度阶梯三个派生 token 齐备")
    check(".big{font-size:32pt;font-weight:600;line-height:1;color:var(--ink)}" in dv,
          "C4 方案 B：交付版大分数中性墨，不随分换色")
    # 2026-11-13 拍板 B：维度附页 .num.g-{key} 收回中性墨，两产物同通道。
    # 保留 _grade_key 与 .pill-{key} 三态药丸——语义色表达「判定状态」是正当用途；
    # 禁止的是把三态色借给分数数字本身（量级已由标尺 / 缺口条 / 回报条表达）。
    num_css = re.search(r'\.scorecard \.num\{[^}]*\}', html_doc)
    check(num_css is not None and "color:var(--ink)" in num_css.group(0)
          and ".num.g-" not in html_doc and "num g-" not in html_doc,
          "C4 方案 B：维度附页大分数收回中性墨，g-{key} 随分换色零残留")
    check(f'class="pill pill-{RH._grade_key(v_gap.grade)}"' in html_doc
          and ".num g-" not in dv,
          "C4 方案 B：分档结论仍由三态药丸承担，语义色不丢也不外借，两产物同通道")
    magnitude = "".join(re.findall(r'\.(?:slot .fill|qbar i|ruler .s\d)[^{]*\{[^}]*\}', dv))
    check(not any(t in magnitude for t in ("var(--fatal)", "var(--warn)", "var(--ok)")),
          "I 档 C 通道隔离：量级图形不借三态语义色")
    check(all(x in dv for x in (">60<", ">70<", ">85<", ">100<")),
          "标尺用引擎真实分档 60/70/85，不抄 RW 的 80/85/90")
    ghost_dv = RD.build_delivery_html(
        anno_res, v_doc,
        b_doc.findings + [Finding(text="这句原稿里根本不存在", pills=["无量化"])])
    check("未定位原句的结论 1 条" in ghost_dv,
          "交付版：挂不回原句的结论收进 P.last，不悄悄丢失")
    return locals()


def _s07(RD, anno_res, b_doc, dv, v_doc):
    # 小节 07：v3.7.2：交付版最小集（IA §5.4，2026-11-13 拍板）
    # ============ v3.7.2：交付版最小集（IA §5.4，2026-11-13 拍板） ============
    _o_sv = RD.SPEC_VERSION
    try:
        RD.SPEC_VERSION = "9.9-test"
        _dv_patch = RD.build_delivery_html(anno_res, v_doc, b_doc.findings)
    finally:
        RD.SPEC_VERSION = _o_sv
    check(f"口径 v{RD.SPEC_VERSION}" in dv and "口径 v9.9-test" in _dv_patch,
          "v3.7.2：页戳口径号读 version.py 的 SPEC_VERSION（改常量即随动，非写死）")
    check("未经人工复核，不得交付" in dv and dv.count("内部草稿 · 未签字") == 3,
          "v3.7.2：未传 --comment 时总评为占位区块，三处页戳标「内部草稿 · 未签字」",
          str(dv.count("内部草稿 · 未签字")))
    signed_dv = RD.build_delivery_html(anno_res, v_doc, b_doc.findings, "复核通过，可交付。")
    check("复核通过，可交付。" in signed_dv and "未经人工复核" not in signed_dv
          and "内部草稿 · 未签字" not in signed_dv,
          "v3.7.2：传 --comment 时渲染总评正文，无占位、无未签字标记")
    _tg = re.search(r"\((\d+) \+ (\d+)\) / (\d+) ≈ (\d+)，理论值需复测", dv)
    check(_tg is not None and _tg.group(1) == str(v_doc.raw) and _tg.group(3) == str(v_doc.raw_max),
          "v3.7.2：P1 出现理论分时同页带换算式（raw + ΣN / raw_max）")
    check("岗位匹配 · 技能命中与缺口" not in dv,
          "v3.7.2：无 JD 不出岗位匹配技能区块（不留空标题）")
    return locals()


def _s08(RD, anno_res, b_doc, dv, v_doc):
    # 小节 08：v3.7.4：稿件长卷卡片版 + 窄页主交付（IA §2 / 原 §5.1）
    # ============ v3.7.4：稿件长卷卡片版 + 窄页主交付（IA §2 / 原 §5.1） ============
    import re as _re7
    _cards = dv.count('class="card ')
    _m = _re7.search(r"全文 <b>(\d+)</b> 行已逐行检查，以下 <b>(\d+)</b> 行需要改", dv)
    check(_m is not None and int(_m.group(2)) == _cards,
          "v3.7.4：卷首 M 行 == 卡片数（只印有标记的行）", f"{_m and _m.groups()} vs {_cards} 卡")
    _ok_sum = sum(int(x) for x in _re7.findall(r"另有 (\d+) 行已达标", dv))
    _leg = _re7.search(r"✓ 达标 (\d+) 条", dv)
    check(_leg is not None and _ok_sum == int(_leg.group(1)) and _ok_sum > 0,
          "v3.7.4：各小节达标计数之和 == 图例达标数", f"{_ok_sum} vs {_leg and _leg.group(1)}")
    check("招聘和雇用超过" not in dv and "通过控制加班" not in dv,
          "v3.7.4：无标记行与达标行原文不出现在稿件卷（收进 okline 计数）")
    # 2026-11-17 用户拍板删除卡片序号：稿件卷不出现序号徽标，图例不再承诺序号
    check('class="badge"' not in dv and "卡片序号" not in dv,
          "稿件卷不出现卡片序号，图例不承诺序号（2026-11-17 删除）")
    _narrow = RD.build_delivery_html(anno_res, v_doc, b_doc.findings, layout="narrow")
    _pages = [m.start() for m in _re7.finditer(r"@page\{size:105mm 297mm", _narrow)]
    _a4pos = _narrow.find("@page{size:A4")
    check(len(_pages) == 1 and _pages[0] > _a4pos,
          "v3.7.4：窄页主交付 105mm×297mm，覆盖规则在 A4 规则之后（同名描述符后者生效）")
    check("@page{size:105mm" not in dv,
          "v3.7.4：A4 附件不含窄页覆盖规则")
    check(_narrow.count('class="card ') == dv.count('class="card '),
          "v3.7.4：窄页与 A4 同内容同结构（仅页面几何不同）")
    return locals()


def _s09():
    # 小节 09：v3.5：行级区块作用域（证书/教育/技能不参评成果表达）
    # ============ v3.5：行级区块作用域（证书/教育/技能不参评成果表达） ============
    from scorer import sections as SEC
    from scorer.layer_b import work_bullets as _wb

    cert_lines = [
        "个人信息",
        "张三 | 某某公司 | 2020 年 1 月至今",
        "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单",
        "负责门店日常运营管理，包括排班与库存控制",
        "工作经历",
        "推动结算流程改造，对账时长 4 小时缩短到 40 分钟",
        "教育背景 & 证书",
        "专业认证",
        "深圳大学",
        "本科 · 软件工程",
        "PMP（项目管理专业人士） PMI-ACP（敏捷认证）",
        "系统集成项目管理工程师 AI训练师（二级） Axure 精通 UML 建模",
        "大专 · 计算机科学与技术",
    ]
    cert_text = "\n".join(cert_lines)
    cert_res = ParsedResume(file_type="pdf", file_name="证书夹具.pdf",
                            full_text=cert_text, paragraphs=cert_lines)
    kinds = cert_res.line_kinds
    check(len(kinds) == len(cert_lines),
          "v3.5：line_kinds 与 full_text 行数严格等长")
    check(kinds[10] == SEC.CERTIFICATE and kinds[11] == SEC.CERTIFICATE,
          "v3.5：PMP / AI训练师证书行判为 certificate")
    check(all(kinds[i] != SEC.WORK for i in (6, 7, 8, 9, 10, 11, 12)),
          "v3.5：教育背景区块整段不参评")
    check(kinds[2] == SEC.WORK and kinds[3] == SEC.WORK and kinds[5] == SEC.WORK,
          "v3.5：个人信息 / 工作经历作用域不误吞成果句")
    new_bs = _wb(cert_res)
    old_bs = _wb(cert_res, scope_filter=False)
    check(not any(any(w in b for w in ("PMP", "训练师", "本科", "大专"))
                  for b in new_bs),
          "v3.5：证书/学历行不进 B1/B2/B4/B5 分母")
    check(any("PMP" in b for b in old_bs) and len(old_bs) > len(new_bs),
          "v3.5：scope_filter=False 保留旧口径，可供 A/B 对照")
    check(len(new_bs) >= 2,
          "v3.5：区块过滤后分母不归零（不把成果句误删光）")
    b_cert = evaluate_layer_b_offline(cert_res)
    check(not any(any(w in f.text for w in ("PMP", "训练师", "本科", "大专"))
                  for f in b_cert.findings),
          "v3.5：证书/学历行不进逐条药丸")
    b1_cert = next(i for i in b_cert.items if i.code == "B1")
    check(f"/{len(new_bs)} 条成果条目" in b1_cert.evidence,
          "v3.5：B1 evidence 分母 == work_bullets 长度（计分与口径注同源）")
    check("已按区块剔除" in b1_cert.evidence,
          "v3.5：B1 报告标注被剔除的非成果行数")
    check(SEC.classify_line("⼯作经历") == "heading:work",
          "v3.5：CJK 部首变体经 NFKC 后仍能识别区块标题")
    check(SEC.classify_line("PMP（项目管理专业人士） PMI-ACP（敏捷认证）")
          == SEC.CERTIFICATE,
          "v3.5：证书行特征独立于作用域也能识别")
    check(not SEC.is_work(
              SEC.fragment_kind("PMP（项目管理专业人士） PMI-ACP（敏捷认证）")),
          "v3.5：LLM 返回的证书片段被区块闸门判为非成果")
    check(not SEC.is_work(SEC.fragment_kind("深圳大学", cert_text, kinds)),
          "v3.5：LLM 片段可用全文行角色定位作用域证据")
    check(SEC.classify_line("多租户/计费/IAM 5万+ 80万条 94% 超12亿") == SEC.WORK,
          "v3.5：含数字的成果指标行不被标签串规则误剔")
    # v3.7.0：模型把证书行判成成果时记为「影响分母的冲突」，交人工复核（不再静默作废）
    from scorer import layer_b_lines as _LBc
    _cr = ParsedResume(file_type="pdf", file_name="证书夹具.pdf", full_text=cert_text,
                       paragraphs=cert_text.split("\n"))
    _cl = _LBc.build_lines(_cr)
    _cert_id = next(x["id"] for x in _cl if "PMI-ACP" in x["text"])
    _work_id = next(x["id"] for x in _cl if "主导" in x["text"] or "提升" in x["text"])

    def _fake_cert(system, user, max_tokens=16000, **_kw):
        return {"lines": [
            {"evidence": "PMI-ACP", "id": _cert_id, "role": "achievement",
             "has_quant": False, "strength": "weak", "outcome": "duty"},
            {"evidence": next(x["text"] for x in _cl if x["id"] == _work_id)[:10], "id": _work_id,
             "role": "achievement", "has_quant": True, "strength": "strong", "outcome": "change"},
        ], "idioms": [], "summary": {}}

    _o_cc = _LBc.llm_client.chat_json
    try:
        _LBc.llm_client.chat_json = _fake_cert
        _cs = _LBc._annotate_once(_cl)
    finally:
        _LBc.llm_client.chat_json = _o_cc
    check(_cs["conflicts"] >= 1,
          "v3.7.0：模型把规则判为证书的行判成成果，记为冲突交人工复核", f"conflicts={_cs['conflicts']}")
    return locals()


def _s10(SEC, _wb):
    # 小节 10：v3.5.1：纯拉丁联系信息（语种无关，不误杀英文成果句）
    # ============ v3.5.1：纯拉丁联系信息（语种无关，不误杀英文成果句） ============
    # 三语料代表行：法务开头 3 行 + 餐厅第 2 行；本人简历 0 命中。
    latin_hits = [
        "4567 Main Street",
        "Metropolis, New York 98052",
        "(716) 555 - 0100",
        "4567 Main Street, Buffalo, New York 98052 | (716) 555-0100 | m.riley@x.com",
    ]
    check(all(SEC.classify_line(s) == SEC.CONTACT for s in latin_hits),
          "v3.5.1：英文地址 / 美式电话 / 城市州邮编行判为 contact")
    en_probes = [
        "Led a 5-person team to deliver 30% cost reduction across 12 markets.",
        "Increased 200 000 5000 orders by optimizing the checkout flow in 2021.",
        "Managed 300 Main Street office relocation and 12 vendor contracts.",
        "Reduced 100 200 3000 tickets per month by automating triage.",
        "Built API gateway, 99.9% uptime, 12 markets",
    ]
    check(all(SEC.classify_line(s) == SEC.WORK for s in en_probes),
          "v3.5.1：英文成果句不被拉丁联系信息规则误伤（纯英文简历不误杀）")
    check(all(SEC.classify_line(s) == SEC.WORK
              for s in ("深圳南山区科技园 1 号",
                        "主导 300 Main Street 门店搬迁并节约成本 30%")),
          "v3.5.1：中文 / 中英混排行不走拉丁规则")
    latin_lines = latin_hits[:3] + [
        "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单",
        "通过培训前台员工的追加销售技巧和打造特色餐饮项目，持续超过每月销售目标至少 10%",
    ]
    latin_res = ParsedResume(file_type="pdf", file_name="拉丁夹具.pdf",
                             full_text="\n".join(latin_lines), paragraphs=latin_lines)
    new_latin = _wb(latin_res)
    old_latin = _wb(latin_res, scope_filter=False)
    check(len(new_latin) == 2 and all("Metropolis" not in b for b in new_latin),
          "v3.5.1：纯拉丁地址/电话行不进 B1/B2/B4/B5 分母")
    check(any("Metropolis" in b for b in old_latin) and len(old_latin) > len(new_latin),
          "v3.5.1：scope_filter=False 仍可对照旧口径（地址行确实曾进分母）")
    b_latin = evaluate_layer_b_offline(latin_res)
    b1_latin = next(i for i in b_latin.items if i.code == "B1")
    check(f"/{len(new_latin)} 条成果条目" in b1_latin.evidence,
          "v3.5.1：新口径下 B1 evidence 分母与 work_bullets 同源")
    return locals()


def _s11(SEC, _wb):
    # 小节 11：v3.6.1：猎聘导出档（合并单元格去重 / 平台模板行）
    # ============ v3.6.1：猎聘导出档（合并单元格去重 / 平台模板行） ============
    import tempfile

    import docx as _docx
    from scorer.layer_a import _privacy_hits
    from scorer.parser import parse_file as _pf
    _d = _docx.Document()
    _d.add_paragraph("声明：该人选信息仅供公司招聘使用，严禁以招聘以外的任何目的使用人选信息或利用猎聘平台。")
    _d.add_paragraph("操作时间：2023.07.20 14:31:58  操作人：103443295")
    _t = _d.add_table(rows=2, cols=3)
    _t.cell(0, 0).merge(_t.cell(0, 2)).text = "阿里巴巴国际数字商业集团"       # 横向合并
    _t.cell(1, 0).text = "负责集团税务申报，覆盖 4 个国家，年度节税 1200 万元"
    _t.cell(1, 1).merge(_t.cell(1, 2)).text = "税务高级经理"
    with tempfile.TemporaryDirectory() as _td:
        _p = Path(_td) / "猎聘夹具.docx"
        _d.save(str(_p))
        lp = _pf(_p)
    check(lp.full_text.count("阿里巴巴国际数字商业集团") == 1
          and lp.full_text.count("税务高级经理") == 1,
          "v3.6.1：DOCX 合并单元格只读一次（不重复进全文）",
          lp.full_text)
    check([len(row) for row in lp.tables[0]] == [1, 2],
          "v3.6.1：合并单元格去重后表格行宽按真实单元格计")
    tpl_lines = [
        "声明：该人选信息仅供公司招聘使用，严禁以招聘以外的任何目的使用人选信息或利用猎聘平台。",
        "操作时间：2023.07.20 14:31:58  操作人：103443295",
        "简历编号：dbdcdddfd2Ya0a900030920  |  更新时间：2023.07.03 10:02",
    ]
    check(all(SEC.classify_line(s) == SEC.CONTACT for s in tpl_lines),
          "v3.6.1：三类招聘平台模板行判为 contact")
    check(all(SEC.classify_line(s) == SEC.WORK for s in (
              "起草并发布数据安全合规声明，覆盖 12 个业务线，审计零重大缺陷",
              "主导操作流程标准化，将工单处理时间从 3 天缩短到 1 天")),
          "v3.6.1：普通含「声明」「操作」的成果句仍是 work（模板规则不误伤）")
    check(all("声明" not in b and "操作人" not in b for b in _wb(lp)),
          "v3.6.1：平台模板行不进 B1/B2/B4/B5 分母")
    check("残留猎聘水印" in _privacy_hits(lp),
          "v3.6.1：模板行只改行级角色，A1 仍检测到平台水印")
    return locals()


def _s12():
    # 小节 12：v3.6.2：B11 空窗按区间、覆盖按诊断当年
    # ============ v3.6.2：B11 空窗按区间、覆盖按诊断当年 ============
    from scorer.layer_b import _b11_career_signal as _b11

    def _b11r(lines: list[str], today=(2026, 11)):
        pr = ParsedResume(file_type="pdf", file_name="B11夹具.pdf",
                          full_text="\n".join(lines), paragraphs=lines)
        return _b11(pr, today)

    cont = _b11r(["工作经历", "2015.03–2019.06 A公司 产品经理", "2019.07–至今 B公司 高级产品经理"])
    check(cont.subs.get("gap") == 1, "v3.6.2：连续在职 2015–2019 / 2019–至今 不判空窗", cont.evidence)
    real = _b11r(["工作经历", "2010.01–2013.06 A公司", "2016.03–至今 B公司"])
    check(real.subs.get("gap") == 0 and "2.7 年" in real.evidence,
          "v3.6.2：上一段结束到下一段开始 ≥24 个月判空窗，按月计", real.evidence)
    edu = _b11r(["教育背景", "2006.09–2010.07 复旦大学 本科",
                 "工作经历", "2014.03–至今 A公司"])
    check(edu.subs.get("gap") == 1, "v3.6.2：教育区间不参与空窗（毕业到入职不算两段经历）", edu.evidence)
    side = _b11r(["工作经历", "2007 年1 月-2014年1 0 月 A公司", "学历：专科",
                  "2014 年9 月--2018年3 月 B公司", "2018 年 3 月 至 今 C公司"])
    check(side.subs.get("gap") == 1,
          "v3.6.2：侧栏「学历：专科」不切作用域、PDF 拆开的月份「1 0 月」可解析", side.evidence)
    check(_b11r(["工作经历", "2021/10 — ⾄今 A公司", "2016/02 — 2021/10 B公司"]).subs.get("gap") == 1,
          "v3.6.2：CJK 部首变体「⾄今」按 NFKC 识别")
    par = _b11r(["工作经历", "2012.01–2020.12 A公司", "项目经历", "2015.01–2016.06 X 项目"])
    check(par.subs.get("gap") == 1, "v3.6.2：并行/嵌套区间按并集计，不制造空窗", par.evidence)
    cov_l = ["8年工作经验", "教育背景", "2006.09–2010.07 某大学 本科", "工作经历", "2019.01–至今 A公司"]
    c26 = _b11r(cov_l, (2026, 11))
    check(c26.subs.get("coverage") == 1 and "最早 2019" in c26.evidence,
          "v3.6.2：覆盖度按最早工作区间起始年计（不取教育年份）", c26.evidence)
    cov10 = ["10年工作经验", "工作经历", "2019.01–至今 A公司"]   # 2026：7/10 不足；2027：8/10 达标
    check(_b11r(cov10, (2026, 11)).subs.get("coverage") == 0
          and _b11r(cov10, (2027, 6)).subs.get("coverage") == 1,
          "v3.6.2：覆盖度用诊断当年而非写死 2026")
    check(_b11r(["个人简介", "热爱产品"]).subs.get("gap") is None,
          "v3.6.2：无经历区间时空窗未测（不计分、不白送）")
    return locals()


def _s13(SEC):
    # 小节 13：v3.6.3：LLM 片段闸门误杀（分号句末 / 行角色优先 / 编号边界）
    # ============ v3.6.3：LLM 片段闸门误杀（分号句末 / 行角色优先 / 编号边界） ============
    semi = ["通过参加各部门的会议、复核合同、分析税收支出等监控公司税务风险；",
            "集团季度、年度税务预算,编制美国上市公司合并报表层面税务调整等；"]
    check(all(SEC.classify_line(s) == SEC.WORK for s in semi),
          "v3.6.3：分号收尾的成果句不因含「公司」被判 company（NFKC 后半角分号算句末）")
    check(SEC.classify_line("深圳市有棵树科技股份有限公司") == SEC.COMPANY,
          "v3.6.3：纯公司名行仍判 company（分号规则不误伤）")
    ft = "工作经历\n深圳市某某科技有限公司\n4．通过参加各部门的会议、复核合同、分析税收支出等监控公司税务风险；"
    frag = "通过参加各部门的会议、复核合同、分析税收支出等监控公司税务风险；"
    check(SEC.fragment_kind(frag, ft, SEC.classify_lines(ft)) == SEC.WORK,
          "v3.6.3：片段落在 work 行即判 work，不退回片段特征")
    check(SEC.fragment_kind("深圳市某某科技有限公司", ft, SEC.classify_lines(ft)) == SEC.COMPANY,
          "v3.6.3：片段落在公司行仍判 company（行角色照常生效）")
    return locals()


def _s14(SEC, _wb):
    # 小节 14：v3.6.4：个人信息字段 / 求职意向薪资
    # ============ v3.6.4：个人信息字段 / 求职意向薪资 ============
    fields = ["籍 贯： 安 徽 政治面貌： 中共党员", "专 业： 金融学 学 历： MBA在读",
              "姓名:余婷 性别:女 民族:汉", "户籍地:皖安庆市 出生年月:1989 年 6 月", "月    薪："]
    check(all(SEC.classify_line(s) == SEC.CONTACT for s in fields),
          "v3.6.4：个人信息字段行（含 PDF 拆字「籍 贯：」）判 contact")
    check(SEC.classify_line("专业：负责集团税务申报，覆盖 4 个国家，年度节税 1200 万元") == SEC.WORK,
          "v3.6.4：以字段词开头的成果句不归 contact（字段规则只认短值）")
    hd = "工作经历\n学历：专科\n2014 年9 月--2018年3 月 广州众仁按揭有限公司\n风控经理 负责资金业务审批，撰写业务审批意见，提出风控措施"
    check(SEC.classify_lines(hd)[-1] == SEC.WORK,
          "v3.6.4：「学历：专科」不当教育标题，后续工作经历不被连坐")
    check(SEC.classify_line("税务经理/主管 | 深圳 | 70-90k×13薪") == SEC.CONTACT,
          "v3.6.4：求职意向薪资行判 contact（不进 B1 分母、不判量化达标）")
    check(all(SEC.classify_line(s) == SEC.WORK for s in (
              "融资规模从 5-8 亿提升至 20 亿",
              "负责客户的尽调、上会、担保措施的落实及贷后管理工作，工作期间实现担保金额4亿元，无逾期；")),
          "v3.6.4：成果句里的金额区间不被薪资规则误伤")
    fl = ["籍 贯： 安 徽 政治面貌： 中共党员", "专 业： 金融学 学 历： MBA在读", "工作经历",
          "负责客户的尽调、上会、担保措施的落实及贷后管理工作，工作期间实现担保金额4亿元，无逾期"]
    fr = ParsedResume(file_type="pdf", file_name="字段夹具.pdf", full_text="\n".join(fl), paragraphs=fl)
    check(all("籍" not in b and "专" not in b[:3] for b in _wb(fr)) and len(_wb(fr)) == 1,
          "v3.6.4：个人信息字段行不进 B1/B2/B4/B5 分母")
    check(any("学历" in x for x in SEC.education_certificate_rows(hd)),
          "v3.6.4：学历/毕业学校字段行仍计入 B10 教育硬证据（不误判「未检测到教育区块」）")
    return locals()


def _s15():
    # 小节 15：v3.6.5：资历陈述不打绿标（只动呈现，不动计分）
    # ============ v3.6.5：资历陈述不打绿标（只动呈现，不动计分） ============
    sen = "招行14年的工作经历，始终积极向上，能迅速适应各种环境"
    ach = "带出的新人超10人，目前平均业绩均在分行前30名，连续3年考核分行第一"
    sl = ["工作经历", sen, ach]
    sr = ParsedResume(file_type="pdf", file_name="资历夹具.pdf", full_text="\n".join(sl), paragraphs=sl)
    sb = evaluate_layer_b_offline(sr)
    goods = {f.text for f in sb.findings if f.good}
    check(sen not in goods and ach in goods,
          "v3.6.5：资历陈述不打 ✓ 量化达标，真成果句照常打", str(goods))
    sb1 = next(i for i in sb.items if i.code == "B1")
    check("2/2 条成果条目含数字" in sb1.evidence,
          "v3.6.5：资历句仍按数字计入 B1（只动呈现、不动计分）", sb1.evidence)
    return locals()


def _s16(_wb):
    # 小节 16：v3.6.6：PDF 软折行合并 / 单独项目符号行不印
    # ============ v3.6.6：PDF 软折行合并 / 单独项目符号行不印 ============
    wl = ["工作经历",
          "2009.3-2012.3 招商银行深圳分行高新园支行公司部、个贷部 客户经理",
          "• 随着招行二次转型，从后台转至市场条线，熟悉公司业务，并在支行小企业部积累了相关工",
          "作经验，为之后从事个贷个人经营性贷款业务积累了客群和经验，并在次年个人经营性贷款",
          "个人投放全行名列前茅。",
          "• 参与招行生意贷的产品设计与推广，覆盖 12 家支行",
          "•",
          "• 重视新人培养，带出的新人超10人，目前平均业绩均在分行前30名"]
    wr = ParsedResume(file_type="pdf", file_name="折行夹具.pdf", full_text="\n".join(wl), paragraphs=wl)
    wb = _wb(wr)
    check(any(b.startswith("随着招行二次转型") and b.endswith("名列前茅。") for b in wb)
          and not any(b.startswith("作经验") for b in wb),
          "v3.6.6：排满一行且无句末标点的折行接回一条，下半句不单独成条", str(wb))
    check(sum(1 for b in wb if "生意贷" in b or "新人培养" in b) == 2,
          "v3.6.6：以项目符号开头的下一条不被接进上一条")
    short = ["工作经历", "负责华南区域销售团队的日常管理与客户拓展", "完成年度销售目标 120%，新增重点客户 30 家"]
    sr2 = ParsedResume(file_type="pdf", file_name="短行夹具.pdf", full_text="\n".join(short), paragraphs=short)
    check(len(_wb(sr2)) == 2, "v3.6.6：没排满的短行是作者自己断的，不接")
    from scorer.layer_b import Finding as _F
    from scorer.report_delivery import _manuscript
    ms, _um = _manuscript(wr, [_F(text="作经验，为之后从事个贷个人经营性贷款业务积累了客群和经验", pills=["无量化"])])
    check('<span class="content">•</span>' not in ms,
          "v3.6.6：交付版稿件卷不印只有「•」的行")
    check(not _um, "v3.6.6：折行下半句的结论仍能挂回原稿（不丢进未定位区）")
    return locals()


def _s17(_wb):
    # 小节 17：v3.6.10：PDF 按字坐标判续行
    # ============ v3.6.10：PDF 按字坐标判续行 ============
    def _blk(x0, x1, top, text, h=10.5, page=0):
        return {"x0": x0, "x1": x1, "y0": top, "y1": top + 12, "text": text, "page": page, "top": top, "h": h}
    _gb = [
        _blk(46, 540, 100, "2009.3-2012.3 招商银行深圳分行 客户经理"),
        _blk(121, 553, 116, "• 随着招行二次转型，从后台转至市场条线，熟悉公司业务，并在支行小企业部积累了相关工"),
        _blk(132, 553, 130, "作经验，为之后从事个贷个人经营性贷款业务积累了客群和经验，并在次年个人经营性贷款"),
        _blk(132, 247, 144, "个人投放全行名列前茅。"),
        _blk(121, 553, 160, "• 参与招行生意贷的产品设计与推广并推动 12 家支行落地，覆盖小微客户逾三千户全部线上"),
        _blk(121, 400, 176, "• 重视新人培养，带出的新人超10人，目前平均业绩均在分行前30名"),
        _blk(20, 90, 178, "邹 旺 泉", h=18.0),
    ]
    _gr = ParsedResume(file_type="pdf", file_name="坐标夹具.pdf",
                       full_text="\n".join(b["text"] for b in _gb), paragraphs=[b["text"] for b in _gb],
                       pdf_blocks=_gb)
    _gc = _gr.pdf_continuations
    check(_gc is not None and _gc[2] and _gc[3],
          "v3.6.10：悬挂缩进的续行（排满 + 无句末标点 + 缩进到符号后）判为续行", str(_gc))
    check(not _gc[4] and not _gc[5],
          "v3.6.10：以项目符号开头的新条目不判续行（即使上一行排满）")
    check(not _gc[6], "v3.6.10：字号不同的侧栏姓名不接进正文")
    _gw = _wb(_gr)
    check(any(b.startswith("随着招行二次转型") and b.endswith("名列前茅。") for b in _gw),
          "v3.6.10：work_bullets 按坐标把 3 行接回一条", str(_gw))
    check(ParsedResume(file_type="docx", file_name="x.docx", full_text="a\nb").pdf_continuations is None,
          "v3.6.10：无坐标（docx）时返回 None，退回宽度推断")
    # v3.6.11：坐标判定时整条接回，不被 3 行 / 160 字上限从句中切断（余婷 7 行经历）
    _long = ["2、负责公司资金结算管理,完善资金内部管理结构,根据各个部门应收应付计划",
             "调拨资金,合理安排付款,;另负责公司低风险业务,争取公司利益最大化,重点负责国",
             "内套利业务项目有:○1 2013 年底获得大新银行人民币 5000 万额度;○2 2015 年 3 月至",
             "2015 年 12 月份期间获得广东华新银行人民币 8 亿额度;○3 2015 年 5 月获得华润银行",
             "人民币 1.5 亿额度、兴业银行人民币 1 亿额度;④2015 年底获得平安银行人民币 2 亿",
             "额度;⑤2016 年初获得恒丰银行人民币 8 亿额度。不仅维持好与银行的合作关",
             "系,也为公司获得一定的收益。",
             "3、负责集团下属子公司的资金计划、融资计划,合理分配公司资金用途,对公司发展提供支持"]
    _lb2 = [_blk(71, 554, 100, _long[0], h=14.0)] + [
        _blk(36, 550 if k < 5 else (508 if k == 5 else 225), 127 + 27 * k, _long[k + 1], h=14.0) for k in range(6)
    ] + [_blk(71, 554, 127 + 27 * 6, _long[7], h=14.0)]
    _lr2 = ParsedResume(file_type="pdf", file_name="长条夹具.pdf", full_text="\n".join(_long),
                        paragraphs=_long, pdf_blocks=_lb2)
    _lw2 = _wb(_lr2)
    check(any(b.startswith("2、负责公司资金结算管理") and b.endswith("一定的收益。") for b in _lw2)
          and not any(b.startswith("2015 年 12 月份") for b in _lw2),
          "v3.6.11：坐标判定时 7 行经历整条接回，不从句中切断、超 160 字仍进分母", str([len(b) for b in _lw2]))
    return locals()


def _s18(SEC):
    # 小节 18：v3.6.12：「工作经验」等工作类标题切回作用域
    # ============ v3.6.12：「工作经验」等工作类标题切回作用域 ============
    _hk = "教育背景\n2006.9—2010.6 广东金融学院 国际经济与贸易\n工作经验\n2020—至今 某科技有限公司 市场中心\n2、确认产业平台的合作，洽谈合作条件并签订 12 份合作协议"
    check(SEC.classify_lines(_hk)[-1] == SEC.WORK,
          "v3.6.12：「工作经验」标题把作用域从教育切回工作，后续成果句不被判成教育")
    return locals()


def _s19(SEC):
    # 小节 19：v3.6.13：PDF 版式标题识别（词表外的同样式标题）
    # ============ v3.6.13：PDF 版式标题识别（词表外的同样式标题） ============
    def _lb3(top, text, size=9.0, bold=0.0):
        return {"x0": 40, "x1": 520 if len(text) > 20 else 40 + 11 * len(text), "y0": top, "y1": top + 12,
                "text": text, "page": 0, "top": top, "h": size, "size": size, "bold": bold}
    _lt = ["柯某", "教育背景", "2006.9—2010.6 某某大学 国际经济与贸易", "从业履历",
           "2020—至今 某科技有限公司 市场中心",
           "2、确认产业平台的合作，洽谈合作条件并签订 12 份合作协议，推动三个产业平台落地",
           "3、梳理与产业融资部门之间的工作衔接，协同各部门完成需求收集与管理工作并按期交付",
           "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单，带领 6 人团队完成交付"]
    _lbs = [_lb3(10, _lt[0], 24, 1), _lb3(40, _lt[1], 14, 1), _lb3(60, _lt[2]), _lb3(80, _lt[3], 14, 1),
            _lb3(100, _lt[4]), _lb3(116, _lt[5]), _lb3(132, _lt[6]), _lb3(148, _lt[7], 9.0, 1.0)]
    _lr3 = ParsedResume(file_type="pdf", file_name="版式标题夹具.pdf", full_text="\n".join(_lt),
                        paragraphs=_lt, pdf_blocks=_lbs)
    _lh3 = SEC.layout_headings(_lbs)
    check(_lh3.get(3) == SEC.WORK and _lh3.get(1) == SEC.EDUCATION,
          "v3.6.13：词表外标题「从业履历」与「教育背景」同样式，整组判标题，作用域按工作类", str(_lh3))
    check(SEC.classify_lines("\n".join(_lt))[5] == SEC.EDUCATION and _lr3.line_kinds[5] == SEC.WORK,
          "v3.6.13：词表判断会把后续成果句连坐成教育，版式判断切回工作")
    check(7 not in _lh3, "v3.6.13：加粗的长成果句不当标题（候选限 2–10 字、无数字串）")
    check(0 not in _lh3, "v3.6.13：大字号姓名不当标题（组内无词表完整命中则不成组）")
    check(SEC.layout_headings([{"text": "工作经历", "x0": 0, "x1": 1, "top": 0}]) == {},
          "v3.6.13：无字号信息时版式识别为空，完全退回词表")
    return locals()


def _s20():
    # 小节 20：v3.7.0：规则接行 + LLM 逐行标注（mock 模型，不依赖网关）
    # ============ v3.7.0：规则接行 + LLM 逐行标注（mock 模型，不依赖网关） ============
    from scorer import layer_b_lines as LBN
    _vl = ["工作经历", "2019.01—至今 某某科技有限公司 产品经理",
           "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单",
           "负责门店日常运营管理，包括排班与库存控制工作",
           "电话：13800138000 邮箱：a@b.com",
           "参与公司年度预算编制与财务分析等各项日常相关工作事宜处理"]
    _vr = ParsedResume(file_type="docx", file_name="逐行夹具.docx", full_text="\n".join(_vl), paragraphs=_vl)
    _vlines = LBN.build_lines(_vr)
    check([x["id"] for x in _vlines] == ["L1", "L2", "L3", "L4", "L5", "L6"]
          and _vlines[2]["text"].startswith("主导订单"),
          "v3.7.0：规则接行后逐行编号，交给模型的是行号 + 原文")

    def _fake_lines(system, user, max_tokens=16000, **_kw):
        return {"lines": [
            {"evidence": "工作经历", "id": "L1", "role": "heading"},
            {"evidence": "某某科技有限公司", "id": "L2", "role": "company"},
            {"evidence": "从 2 万单提升到 8 万单", "id": "L3", "role": "achievement",
             "has_quant": True, "strength": "strong", "outcome": "change", "verb": "主导"},
            {"evidence": "负责门店日常运营管理", "id": "L4", "role": "duty",
             "has_quant": False, "strength": "weak", "outcome": "duty", "verb": "负责", "rewrite": "运营管理带来 XX 变化"},
            {"evidence": "13800138000", "id": "L5", "role": "achievement",
             "has_quant": True, "strength": "strong", "outcome": "change"},
            {"evidence": "年度预算编制与财务分析【编造】", "id": "L6", "role": "duty",
             "has_quant": False, "strength": "weak", "outcome": "duty"},
            {"evidence": "x", "id": "L99", "role": "achievement"},
        ], "idioms": ["抗压能力强"], "summary": {"present": False}}

    _o_cj, _o_en, _o_v = LBN.llm_client.chat_json, LBN.llm_client.is_enabled, LBN.VOTES
    try:
        LBN.llm_client.chat_json = _fake_lines
        LBN.VOTES = 1
        _one = LBN._annotate_once(_vlines)
        _bl = LBN.judge_b_lines(_vr)
    finally:
        LBN.llm_client.chat_json, LBN.llm_client.is_enabled, LBN.VOTES = _o_cj, _o_en, _o_v
    check("L6" not in _one["rows"] and any("L6 证据非该行原文" in p for p in _one["problems"]),
          "v3.7.0：evidence 不是该行原文子串的标注作废并记 problems")
    check(any("越界" in p for p in _one["problems"]) and "L99" not in _one["rows"],
          "v3.7.0：越界行号作废")
    check(_one["rows"]["L5"]["role"] == "personal",
          "v3.7.0：规则判为联系信息的行，模型判成果也不采纳（硬格式以正则为准）")
    check(_one["idioms"] == [], "v3.7.0：套话必须逐字来自原文，否则作废")
    _b1 = next(i for i in _bl.items if i.code == "B1")
    _b5 = next(i for i in _bl.items if i.code == "B5")
    check(_b1.subs.get("n") == 2 and _b1.subs.get("quant") == 1 and "/2 条" in _b5.evidence,
          "v3.7.0：B1 与 B5 共用同一份分母（逐行标注的成果 / 职责行）", f"{_b1.subs} | {_b5.evidence}")
    check(any(f.good for f in _bl.findings) and any("职责未成果" in f.pills for f in _bl.findings),
          "v3.7.0：逐行标注产出绿标与职责药丸")
    # 夹具 6 行里 1 行作废 + 1 行越界：作废 ≤ max(2, 15%·n)，不算异常轮，judge_mode 应为 llm
    check(_bl.judge_mode == "llm", "v3.7.0：少量作废不触发降级，judge_mode=llm", _bl.judge_mode)

    def _sparse(system, user, max_tokens=16000, **_kw):
        return {"lines": [{"evidence": "从 2 万单提升到 8 万单", "id": "L3", "role": "achievement",
                           "has_quant": True, "strength": "strong", "outcome": "change"}],
                "idioms": [], "summary": {}}
    try:
        LBN.llm_client.chat_json = _sparse
        LBN.VOTES = 1
        _bs = LBN.judge_b_lines(_vr)
    finally:
        LBN.llm_client.chat_json, LBN.VOTES = _o_cj, _o_v
    check(_bs.judge_mode == "llm_partial",
          "v3.7.0：模型漏标大量行视为异常轮，全轮异常降级 llm_partial", _bs.judge_mode)
    check(LBN._vote([True, False], False) is False and LBN._vote(["weak", "strong"], "weak") == "weak"
          and LBN._vote([True, True, False], False) is True,
          "v3.7.0：逐行多数票，平票取从严")
    # v3.7.1：各轮提示词固定（不含随机数），重跑全部命中缓存 → 逐位一致
    _seen_prompts: list[str] = []

    def _rec(system, user, max_tokens=16000, **_kw):
        _seen_prompts.append(user)
        return {"lines": [], "idioms": [], "summary": {}}
    try:
        LBN.llm_client.chat_json = _rec
        LBN.VOTES = 3
        LBN.annotate(_vlines)
        LBN.annotate(_vlines)
    finally:
        LBN.llm_client.chat_json, LBN.VOTES = _o_cj, _o_v
    check(len(_seen_prompts) == 6 and sorted(_seen_prompts[:3]) == sorted(_seen_prompts[3:])
          and len(set(_seen_prompts[:3])) == 3,
          "v3.7.1：三轮提示词互不相同、两次运行提示词完全相同（重跑命中缓存）")
    return locals()


def _s21():
    # 小节 21：v3.7.5：改写方向数字闸门（待办 11）+ 回复结构校验（待办 12）
    # ============ v3.7.5：改写方向数字闸门（待办 11）+ 回复结构校验（待办 12） ============

    import tempfile  # noqa: F401  # _DEPS[29] 依赖

    from scorer import layer_c as LC  # noqa: F401  # _DEPS[29] 依赖
    from scorer.layer_b import invented_numbers, numbers_in
    _src5 = "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单，带领 6 人团队"
    check(not invented_numbers("主导订单系统重构，处理量提升 XX%", _src5),
          "v3.7.5：「XX」占位的改写方向放行")
    check(not invented_numbers("日均处理量从2万提升到8万，带领六人团队", _src5),
          "v3.7.5：复述原文数字放行（「2万」=「2 万」、「六人」=「6 人」，跨中阿数字）")
    check(invented_numbers("重构订单系统，处理量提升 300%", _src5) == {300.0},
          "v3.7.5：原文没有的阿拉伯数字被识别为编造")
    check(30.0 in invented_numbers("带领三十人团队完成重构", _src5),
          "v3.7.5：原文没有的中文数字被识别为编造")
    check(15000.0 in numbers_in("一万五千") and 30_000_000.0 in numbers_in("3,000 万元"),
          "v3.7.5：中文大数与「千分位 + 万」规范成数值")
    check(not invented_numbers("搭建风控系统，坏账为零", "搭建风控系统，在任期间无坏账；")
          and not invented_numbers("制定还本付息计划，零逾期", "做好还本付息计划，确保不逾期"),
          "v3.7.5：原文有否定时「零 XX」属同义复述，放行")
    check(0.0 in invented_numbers("处理税局检查，实现 XX 次检查零补税", "处理财务审计、税局检查相关税务事项。"),
          "v3.7.5：原文无否定却写「零 XX」是凭空断言结果，判编造")
    return locals()


def _s22(LBN, _o_cj, _o_v, _vlines, _vr):
    # 小节 22：v3.7.6：B7 存在分三档（待办 3，用户拍板）
    # ============ v3.7.6：B7 存在分三档（待办 3，用户拍板） ============
    def _b7_with(summary: dict) -> int:
        def _fk(system, user, max_tokens=16000, **_kw):
            return {"lines": [{"evidence": x["text"][:6], "id": x["id"], "role": "other"} for x in _vlines],
                    "idioms": [], "summary": summary}
        try:
            LBN.llm_client.chat_json, LBN.VOTES = _fk, 1
            _b = LBN.judge_b_lines(_vr)
        finally:
            LBN.llm_client.chat_json, LBN.VOTES = _o_cj, _o_v
        return next(i for i in _b.items if i.code == "B7").score
    _full3 = {"identity": True, "scale": True, "direction": True}
    check(_b7_with({"present": True, "lines": 3, **_full3}) == 4,
          "v3.7.6：3 行内摘要 + 三要素齐 = 4/4")
    check(_b7_with({"present": True, "lines": 5, **_full3}) == 3,
          "v3.7.6：摘要超过 3 行，存在分 2→1")
    check(_b7_with({"present": False, "lines": 0, **_full3}) == 0,
          "v3.7.6：无摘要 0 分，三要素不计（旧实现给 1）")
    _off_nosum = evaluate_layer_b_offline(ParsedResume(file_type="pdf", file_name="x.pdf",
                                                       full_text="工作经历\n主导订单系统重构", paragraphs=[]))
    check(next(i for i in _off_nosum.items if i.code == "B7").score == 0,
          "v3.7.6：离线链路同口径，无摘要 0 分")
    return locals()


def _s23():
    # 小节 23：v3.7.7：A8 页数两处补漏 + B5 改占比分档（待办 6，用户拍板）
    # ============ v3.7.7：A8 页数两处补漏 + B5 改占比分档（待办 6，用户拍板） ============
    from scorer.layer_b import b5_length_score
    def _a8(pages: int, w: float, h: float, wc_text: str = "") -> int:
        pr = ParsedResume(file_type="pdf", file_name="x.pdf", full_text=wc_text, paragraphs=[wc_text],
                          pages=pages, page_width=w, page_height=h)
        return next(i for i in evaluate_layer_a(pr).items if i.code == "A8").score
    check(_a8(5, 842, 595) == 0 and _a8(5, 595, 842) == 1,
          "v3.7.7：>3 页横版另扣 1 得 0（旧实现漏扣得 1），纵版 >3 页仍得 1")
    check(_a8(3, 842, 595) == 1 and _a8(2, 842, 595) == 3 and _a8(2, 595, 842) == 4,
          "v3.7.7：其余页数档不变（3 页横版 1、2 页横版 3、2 页纵版 4）")
    _a8_none = ParsedResume(file_type="docx", file_name="x.docx", full_text="", paragraphs=[])
    _a8_it = next(i for i in evaluate_layer_a(_a8_none).items if i.code == "A8")
    check(_a8_it.score == 0 and "未测" in _a8_it.detail,
          "v3.7.7：页数测不出 → 未测 0 分（旧实现白给 2）")
    check(b5_length_score([30] * 38 + [80] * 6)[0] == 2,
          "v3.7.7：B5 按占比——44 条里 6 条超长（14%）得 2，不再因条目多被扣光")
    check(b5_length_score([30] * 9 + [80])[0] == 3 and b5_length_score([30] * 6 + [10] * 4)[0] == 1
          and b5_length_score([80] * 6 + [30] * 4)[0] == 0,
          "v3.7.7：B5 分档 ≤10%→3、≤50%→1、>50%→0，过短（<20 字）同样计入")
    check(b5_length_score([])[0] == 0 and "未测" in b5_length_score([])[1],
          "v3.7.7：B5 无成果条目 → 未测 0 分")
    return locals()


def _s24():
    # 小节 24：v3.7.8：C2 职位名分解比对、四档（待办 5，用户拍板）
    # ============ v3.7.8：C2 职位名分解比对、四档（待办 5，用户拍板） ============
    from scorer.layer_c import _jd_title, _title_match, _title_parts
    from scorer.layer_c import evaluate_layer_c as _evc
    check(_jd_title("招聘：云平台产品总监（SaaS 事业部）\n岗位职责：") == "云平台产品总监",
          "v3.7.8：JD 职位名认「招聘：X」写法，截到括号前")
    check(_title_parts("高级产品经理") == ("产品", 3) and _title_parts("产品负责人") == ("产品", 4)
          and _title_parts("税务高级经理") == ("财税", 3),
          "v3.7.8：职位名拆成职能 + 职级档（高级经理按经理档，负责人≈总监）")
    _z = lambda *xs: list(xs)
    check(_title_match("云平台产品总监", _z("周某", "云平台产品总监 · 15 年"))[0] == 5,
          "v3.7.8：JD 职位名原样出现 → 5")
    check(_title_match("云平台产品总监", _z("周某", "产品负责人 · 21 年"))[0] == 4,
          "v3.7.8：职能同、职级同档（产品负责人≈产品总监，不要求修饰词）→ 4")
    check(_title_match("云平台产品总监", _z("周某", "高级产品经理"))[0] == 2,
          "v3.7.8：职能同、职级差一档（产品经理 vs 产品总监）→ 2")
    check(_title_match("云平台产品总监", _z("谢某", "餐厅经理"))[0] == 0
          and _title_match("云平台产品总监", _z("某", "销售总监"))[0] == 0,
          "v3.7.8：职能不同（餐厅经理 / 销售总监）→ 0，同职级不救")
    _deep = ParsedResume(file_type="pdf", file_name="x.pdf",
                         full_text="周某\n个人简介\n热爱产品\n工作经历\n某公司 销售专员\n负责华南大客户\nx\ny\nz\nw\n早年做过产品总监",
                         paragraphs=[])
    _c2d = next(i for i in _evc(_deep, "招聘：产品总监\n岗位职责：负责产品规划").items if i.code == "C2")
    check(_c2d.score == 0,
          "v3.7.8：只看标题区 + 最新经历头，深处的旧职位不算（旧实现全文匹配会给 5）", _c2d.evidence)
    return locals()


def _s25(LBN, _fake_lines, _o_cj, _o_v, _vlines, _vr, anno_res):
    # 小节 25：v3.7.9：A10 认现状（标点规范）+ 疑似错字只提示（待办 4，用户拍板）
    # ============ v3.7.9：A10 认现状（标点规范）+ 疑似错字只提示（待办 4，用户拍板） ============
    def _fake_ty(system, user, max_tokens=16000, **_kw):
        base = [{"evidence": x["text"][:6], "id": x["id"], "role": "other"} for x in _vlines]
        base[2] = {"evidence": "从 2 万单提升到 8 万单", "id": "L3", "role": "achievement",
                   "has_quant": True, "strength": "strong", "outcome": "change", "verb": "主导",
                   "typo": {"wrong": "重构", "right": "重购"}}
        base[3] = {"evidence": "负责门店日常运营管理", "id": "L4", "role": "duty", "has_quant": False,
                   "strength": "weak", "outcome": "duty", "typo": {"wrong": "不存在", "right": "存在"}}
        return {"lines": base, "idioms": [], "summary": {}}
    try:
        LBN.llm_client.chat_json, LBN.VOTES = _fake_ty, 1
        _ty1 = LBN._annotate_once(_vlines)
        _bty = LBN.judge_b_lines(_vr)
    finally:
        LBN.llm_client.chat_json, LBN.VOTES = _o_cj, _o_v
    check(_ty1["rows"]["L3"]["typo"] == ("重构", "重购") and _ty1["rows"]["L4"]["typo"] is None
          and any("疑似错字不在原文" in p for p in _ty1["problems"]),
          "v3.7.9：疑似错字须是该行原文子串，否则丢弃并记 problems")
    check(any("疑似错字「重构→重购」" in "".join(f.pills) for f in _bty.findings),
          "v3.7.9：采信的疑似错字作为提示药丸进 findings（交付版可见）")
    _bty_noty = None
    try:
        LBN.llm_client.chat_json, LBN.VOTES = _fake_lines, 1
        _bty_noty = LBN.judge_b_lines(_vr)
    finally:
        LBN.llm_client.chat_json, LBN.VOTES = _o_cj, _o_v
    check([i.score for i in _bty.items] == [i.score for i in _bty_noty.items],
          "v3.7.9：疑似错字不计分（有无错字 B 层各项分数一致）")
    check(not _ty1["degraded"], "v3.7.9：错字丢弃不计入作废数、不触发降级")
    _r3 = [{"rows": {"L1": {"role": "other", "evidence": "x", "typo": ("帐", "账")}}},
           {"rows": {"L1": {"role": "other", "evidence": "x", "typo": None}}},
           {"rows": {"L1": {"role": "other", "evidence": "x", "typo": None}}}]
    check(LBN._merge_rounds([{"id": "L1", "text": "管理帐户"}], _r3)["L1"]["typo"] is None,
          "v3.7.9：疑似错字须过半轮次一致才采信（1/3 轮给出不采信）")
    _a10 = next(i for i in evaluate_layer_a(anno_res).items if i.code == "A10")
    check(_a10.name == "标点规范", "v3.7.9：A10 项名为「标点规范」，与规格一致")
    return locals()


def _s26(SEC):
    # 小节 26：v3.7.10：PDF 双栏竖缝切栏 + 元数据水印（待办 13a 剩余）
    # ============ v3.7.10：PDF 双栏竖缝切栏 + 元数据水印（待办 13a 剩余） ============
    from scorer.parser import _find_gutter
    def _w(x0, x1, top, text):
        return {"x0": x0, "x1": x1, "top": top, "bottom": top + 10, "text": text}
    _side = [_w(30, 150, 60 + 20 * i, f"侧栏信息第{i}行") for i in range(8)]
    _main = [_w(220, 570, 60 + 20 * i, f"正文经历条目第{i}行内容较长以便占据主栏宽度") for i in range(14)]
    _g = _find_gutter(_side + _main, 595)
    check(_g is not None and 150 <= _g <= 220, "v3.7.10：侧栏 + 主栏版式找到竖向空白缝", str(_g))
    _one = [_w(40, 560, 60 + 20 * i, f"单栏正文第{i}行内容占满版心宽度") for i in range(20)]
    check(_find_gutter(_one, 595) is None, "v3.7.10：单栏版式不误判为双栏")
    _hdr = [_w(40, 560, 40, "姓名 · 电话 · 邮箱 · 求职意向横跨整页")] + _side + _main
    check(_find_gutter(_hdr, 595) is not None,
          "v3.7.10：顶部通栏页眉之下仍能找到竖缝（从各起始高度往下找）")
    check(_find_gutter([_w(30, 80, 60, "侧")] + _main, 595) is None,
          "v3.7.10：小侧字数 <12% 不算双栏（防止把零星标注当侧栏）")
    _kw = ParsedResume(file_type="pdf", file_name="x.pdf",
                       full_text="e60784d7352170e01nV-3N60F1ZTwpG6U\n工作经历\n主导订单系统重构，将处理量提升 4 倍",
                       paragraphs=[], pdf_keywords="e60784d7352170e01nV-3N60F1ZTwpG6U")
    check(_kw.line_kinds[0] == SEC.CONTACT and _kw.line_kinds[2] == SEC.WORK,
          "v3.7.10：PDF 元数据 Keywords 原样出现的行按平台水印判 contact，其余行不受影响")
    _kw2 = ParsedResume(file_type="pdf", file_name="x.pdf", full_text="cv.qiao 工作经历", paragraphs=[],
                        pdf_keywords="cv.qiao")
    check(_kw2.line_kinds[0] != SEC.CONTACT or "工作经历" not in _kw2.full_text,
          "v3.7.10：Keywords 不足 12 字不当水印（防止短词误伤正文）")
    return locals()


def _s27():
    # 小节 27：v3.7.11：双栏不扣分 + 绿标边界 B（2026-11-17 用户拍板）
    # ============ v3.7.11：双栏不扣分 + 绿标边界 B（2026-11-17 用户拍板） ============
    _cols = ParsedResume(file_type="docx", file_name="x.docx", full_text="工作经历\n主导订单系统重构",
                         paragraphs=["工作经历"], has_columns=True)
    _a4c = next(i for i in evaluate_layer_a(_cols).items if i.code == "A4")
    check(_a4c.score == 5 and "不扣分" in _a4c.detail,
          "v3.7.11：docx 分栏不扣分，依据里注明「双栏排版（不扣分）」", _a4c.detail)
    _pcols = ParsedResume(file_type="pdf", file_name="x.pdf", full_text="工作经历", paragraphs=["工作经历"],
                          pdf_gutters=[(0, 206.0)])
    check(next(i for i in evaluate_layer_a(_pcols).items if i.code == "A4").score == 5,
          "v3.7.11：PDF 双栏同样不扣分")
    _bq = ParsedResume(file_type="pdf", file_name="x.pdf",
                       full_text="工作经历\n协助协调三个职能团队的日常沟通与项目进度跟进工作",
                       paragraphs=[])
    _fb = evaluate_layer_b_offline(_bq)
    _pl = [p for f in _fb.findings if "协助协调" in f.text for p in f.pills]
    check("职责未成果" in _pl and any(p.startswith("弱动词") for p in _pl),
          "v3.7.11：弱动词职责句有数量词（三个）也提示「职责未成果」（绿标边界 B）", str(_pl))
    _b4q = next(i for i in _fb.items if i.code == "B4")
    check(_b4q.score == 10, "v3.7.11：边界 B 只动呈现，B4 计分仍按「职责且无量化」不扣（v3.7.17 满分 10）", str(_b4q.score))
    return locals()


def _s28(anno_res):
    # 小节 28：v3.7.12：JD 技能抽取 / 面试官深挖统一走主网关
    # ============ v3.7.12：JD 技能抽取 / 面试官深挖统一走主网关 ============
    import inspect as _insp

    from scorer import deep_dive as _DD12
    from scorer import layer_b as _LB12
    from scorer import layer_c as _LC12
    from scorer import llm_client as _LLC12
    check("LLM_API_BASE" not in _insp.getsource(_LC12.extract_jd_skills).split('"""', 2)[-1].replace(
              "旧实现直连 LLM_API_BASE", "")
          and "LLM_API_BASE" not in _insp.getsource(_DD12.run_deep_dive).replace("旧实现直连 LLM_API_BASE", ""),
          "v3.7.12：技能抽取与深挖不再直读旧变量 LLM_API_BASE")
    check(not hasattr(_LB12, "call_llm_judge") and not hasattr(_LB12, "build_b_prompt"),
          "v3.7.12：旧「每项一个 prompt、模型直接打分」代码已删除（原则 3）")
    _o12 = (_LLC12.is_enabled, _LLC12.chat_json)
    _jd12 = "岗位职责：负责 Python 与 SQL 数据分析，熟悉 Tableau 报表搭建"
    try:
        _LLC12.is_enabled = lambda: True
        _LLC12.chat_json = lambda *a, **k: {"skills": ["Python", "SQL", "Tableau", "Kubernetes"]}
        _sk = _LC12.extract_jd_skills(_jd12)
        _src_llm = _LC12.LAST_SKILLS_SOURCE
        _LLC12.chat_json = lambda *a, **k: {"items": [{"bullet": "主导订单系统重构", "verdict": "weak",
                                                     "followup": ["数字怎么统计的？"], "fix": "补数据"}]}
        _dd = _DD12.run_deep_dive(anno_res)
        def _boom(*a, **k):
            raise _LLC12.LLMError("网关 503")
        _LLC12.chat_json = _boom
        _sk_off = _LC12.extract_jd_skills(_jd12)
        _src_dict = _LC12.LAST_SKILLS_SOURCE
        _dd_off = _DD12.run_deep_dive(anno_res)
    finally:
        _LLC12.is_enabled, _LLC12.chat_json = _o12
    check(_src_llm == "llm" and _src_dict == "dict",
          "降级留痕：JD 技能清单来源记为 llm / dict，CLI 可见，不静默回落", f"{_src_llm} / {_src_dict}")
    check(_sk == ["Python", "SQL", "Tableau"],
          "v3.7.12：技能抽取走主网关，模型补出的 JD 原文没有的词（Kubernetes）被丢弃", str(_sk))
    check(_dd.mode == "llm" and _dd.items and _dd.items[0].followups == ["数字怎么统计的？"],
          "v3.7.12：面试官深挖走主网关，按 {items: [...]} 解析")
    check(bool(_sk_off) and _dd_off.mode != "llm",
          "v3.7.12：网关失败时技能抽取回落词典、深挖回落模板（不出分的后置项，允许兜底）")
    return locals()


def _s29(LBN, LC, _o_cj, _vlines, llm_client, tempfile):
    # 小节 29：v3.7.13：B8 技能分组三档（2026-11-17 用户拍板）
    # ============ v3.7.13：B8 技能分组三档（2026-11-17 用户拍板） ============
    from scorer.layer_b import skill_grouping
    def _b8(lines):
        return skill_grouping(ParsedResume(file_type="docx", file_name="x.docx",
                                           full_text="\n".join(lines), paragraphs=lines))[0]
    check(_b8(["工作经历", "主导订单系统重构", "专业技能", "语言：Python / Go", "工具：Git / Docker"]) == 2,
          "v3.7.13：技能区块 ≥2 行 → 分组 2 分")
    check(_b8(["工作经历", "主导订单系统重构", "专业技能", "Python、Go、Git、Docker、K8s、SQL"]) == 1,
          "v3.7.13：技能区块只有一行长串 → 1 分")
    check(_b8(["工作经历", "主导订单系统重构", "教育背景", "某大学 本科"]) == 0,
          "v3.7.13：没有技能区块 → 0 分（旧实现白给 1）")
    check(_b8(["技能：Python、Go", "工作经历", "主导订单系统重构"]) == 0,
          "v3.7.13：正文「技能：」字样不算技能区块（旧实现只认这个字样）")

    def _fake_rw(system, user, max_tokens=16000, **_kw):
        return {"lines": [
            {"evidence": "工作经历", "id": "L1", "role": "heading"},
            {"evidence": "某某科技有限公司", "id": "L2", "role": "company"},
            {"evidence": "从 2 万单提升到 8 万单", "id": "L3", "role": "achievement",
             "has_quant": True, "strength": "strong", "outcome": "change", "verb": "主导"},
            {"evidence": "负责门店日常运营管理", "id": "L4", "role": "duty",
             "has_quant": False, "strength": "weak", "outcome": "duty", "verb": "负责",
             "rewrite": "优化门店运营，成本下降 25%"},
            {"evidence": "13800138000", "id": "L5", "role": "personal"},
            {"evidence": "年度预算编制与财务分析", "id": "L6", "role": "duty",
             "has_quant": False, "strength": "weak", "outcome": "duty", "rewrite": "预算编制带来 XX 变化"},
        ], "idioms": [], "summary": {}}
    try:
        LBN.llm_client.chat_json = _fake_rw
        _rw = LBN._annotate_once(_vlines)
    finally:
        LBN.llm_client.chat_json = _o_cj
    check(_rw["rows"]["L4"]["rewrite"] == "" and any("L4 改写方向含原文没有的数字" in p for p in _rw["problems"]),
          "v3.7.5：模型改写编出原文没有的数字（25%）→ 该条改写作废、记 problems")
    check(not _rw["degraded"] and _rw["rows"]["L6"]["rewrite"] == "预算编制带来 XX 变化",
          "v3.7.5：改写作废不算坏标注、不触发整轮降级；「XX」占位的改写保留")

    check(LBN._lines_shape_ok({"lines": [{"id": "L1", "role": "heading"}], "summary": {}})
          and not LBN._lines_shape_ok({"lines": []})
          and not LBN._lines_shape_ok({"lines": [{"id": "L1"}]})
          and not LBN._lines_shape_ok({"lines": [{"id": "L1", "role": "x"}], "summary": "缺"}),
          "v3.7.5：B 层结构校验——lines 非空、每项含 id/role、summary 为对象")
    check(LC._c4_shape_ok({"duties": [{"id": 1, "text": "a"}], "rows": [{"id": 1, "covered": True}]})
          and not LC._c4_shape_ok({"duties": [{"id": 1}], "rows": []})
          and not LC._c4_shape_ok({"duties": [{"id": 1}], "rows": [{"id": 1}]}),
          "v3.7.5：C4 结构校验——duties/rows 非空、rows 每项含 id/covered")
    # 结构不合格的回复视同截断：不缓存、加倍额度重试，取到合格稿
    _o_post5, _o_cfg5, _o_dir5 = llm_client._post, llm_client.get_config, llm_client.CACHE_DIR
    _toks5: list[int] = []

    def _shape_post(cfg, system, user, max_tokens):
        _toks5.append(max_tokens)
        if len(_toks5) == 1:
            return '{"lines": [{"id": "L1"}]}', {}            # 能解析但缺 role：字段边界截断
        return '{"lines": [{"id": "L1", "role": "heading"}], "summary": {}}', {}
    _f5 = llm_client.LLMConfig(base_url="http://x", api_key="sk-x", model="m", max_retries=2)
    try:
        with tempfile.TemporaryDirectory() as _cd5:
            llm_client.CACHE_DIR = Path(_cd5)
            llm_client.get_config = lambda: _f5
            llm_client._post = _shape_post
            _g5 = llm_client.chat_json("s", "u-shape", max_tokens=4000, check=LBN._lines_shape_ok)
            _cached5 = [json.loads(p.read_text(encoding="utf-8"))["content"] for p in Path(_cd5).glob("*.json")]
    finally:
        llm_client._post, llm_client.get_config, llm_client.CACHE_DIR = _o_post5, _o_cfg5, _o_dir5
    check(_g5["lines"][0]["role"] == "heading" and _toks5 == [4000, 8000]
          and len(_cached5) == 1 and '"role"' in _cached5[0],
          "v3.7.5：结构不合格的回复视同截断——不缓存、加倍额度重试", str(_toks5))
    return locals()


def _s30(_F, _manuscript, wr):
    # 小节 30：v3.6.7：改写方向在短语边界截断，不切断引号
    # ============ v3.6.7：改写方向在短语边界截断，不切断引号 ============
    from scorer.layer_b import clip_phrase
    long_fix = "改用「主导/搭建/重构/推动」等动词开头；补数字：规模/增长/效率/金额；回答「带来了什么变化」"
    cp = clip_phrase(long_fix)
    check(len(cp) <= 41 and cp.endswith("…") and cp.count("「") == cp.count("」"),
          "v3.6.7：超长改写方向在短语边界截断，引号成对、不切断", cp)
    check(clip_phrase("补数字：规模/增长/效率/金额") == "补数字：规模/增长/效率/金额",
          "v3.6.7：不超长的改写方向原样保留")
    _ms2, _ = _manuscript(wr, [_F(text="作经验，为之后从事个贷个人经营性贷款业务积累了客群和经验",
                                  pills=["无量化"], fix=long_fix)])
    _adv = re.findall(r'<span class="rw">✎ ([^<]*)</span>', _ms2)
    check(_adv and all(a.count("「") == a.count("」") for a in _adv),
          "v3.6.7：交付版稿件卷的 ✎ 改写方向不出现半个引号", str(_adv))
    return locals()


def _s31(SEC):
    # 小节 31：v3.6.9：B 层全轮退化取最严一轮 + 降级 llm_partial
    # ============ v3.6.9：B 层全轮退化取最严一轮 + 降级 llm_partial ============
    from scorer import layer_b_lines as _LB9
    from scorer.report_delivery import _judge_label

    def _round(q: int, n: int = 10) -> dict:
        rows = {f"L{i + 1}": {"role": "achievement", "has_quant": i < q, "evidence": "x",
                              "strength": "strong", "outcome": "change"} for i in range(n)}
        return {"rows": rows, "idioms": [], "summary": {}, "problems": ["越界"] * 5,
                "conflicts": 0, "missing": 0, "degraded": True}

    _o_once, _o_votes = _LB9._annotate_once, _LB9.VOTES
    _rq = iter([7, 2, 5])
    _fake_lines10 = [{"id": f"L{i + 1}", "text": f"条目{i}" * 5, "rule": SEC.WORK} for i in range(10)]
    try:
        _LB9.VOTES = 3
        _LB9._annotate_once = lambda *a, **k: _round(next(_rq))
        _snap = _LB9.annotate(_fake_lines10)
    finally:
        _LB9._annotate_once, _LB9.VOTES = _o_once, _o_votes
    _sq = sum(1 for v in _snap.lines if v.has_quant)
    check(_sq == 2 and _snap.all_degraded and _snap.votes == 1,
          "v3.6.9 / v3.7.0：3 轮全退化时取量化最少的一轮（边界从严），标 all_degraded", f"quant={_sq}")
    check("部分判定" in _judge_label("llm_partial") and "部分判定" not in _judge_label("llm"),
          "v3.6.9：交付版判定模式标签区分 llm_partial 与 llm")
    return locals()


def _s32(RD, SEC, _ca, anno_res, b_doc, dv, v_doc):
    # 小节 32：v3.6：C4 语义判定 / C5 反堆词 / B10 区块化 / 主交付复核标记
    # ============ v3.6：C4 语义判定 / C5 反堆词 / B10 区块化 / 主交付复核标记 ============
    from scorer import layer_c as LC
    from scorer import llm_client as LCL

    jd_fx = ("招聘：云平台产品总监\n岗位职责：\n"
             "1. 负责企业级 SaaS 平台的产品规划与路线图制定，主导多租户与权限体系设计。\n"
             "2. 推动跨部门协同，带领 10 人以上产品团队落地核心模块。\n"
             "任职要求：本科及以上，8 年以上产品经验。")

    # —— C5：纯堆词不再拿满，真实成果句仍采信
    stack_txt = ("沟通协作领导抗压学习创新责任心跨部门对齐拉齐协同带队攻坚自学首创"
                 "独立负责主动推进，工作经历 2020年至今负责业务推进。")
    stack_res = ParsedResume(file_type="pdf", file_name="堆词夹具.pdf",
                             full_text=stack_txt, paragraphs=[stack_txt])
    c_stack = LC.evaluate_layer_c(stack_res, jd_fx)
    c5_stack = next(i for i in c_stack.items if i.code == "C5")
    check(c5_stack.score == 0 and "纯堆词标签行" in c5_stack.evidence,
          "v3.6：C5 纯堆词标签串不拿分，且排除原因可见")

    real_txt = "带领 10 人团队跨部门协同，将交付周期缩短 30%\n主导订单系统重构，将日均处理量从 2 万单提升到 8 万单"
    real_res = ParsedResume(file_type="pdf", file_name="成果夹具.pdf",
                            full_text=real_txt, paragraphs=real_txt.split("\n"))
    c5_real = next(i for i in LC.evaluate_layer_c(real_res, jd_fx).items if i.code == "C5")
    check(c5_real.score >= 2, "v3.6：C5 有量化事实支撑的成果句仍采信软技能信号")

    # —— C4：模型只标注 covered，分值仍由引擎按覆盖比例算
    _orig_c4_chat, _orig_enabled = LCL.chat_json, LCL.is_enabled
    ev_ok = "将成本减少 7%"       # anno_res.full_text 里的真实原文
    duties3 = [{"id": 1, "text": "负责门店日常运营与成本控制"},
               {"id": 2, "text": "带领团队完成排班与库存管理"},
               {"id": 3, "text": "优化供应链采购流程"}]

    def _c4_ok(system, user, max_tokens=900, use_cache=True, **_kw):
        return {"duties": duties3,
                "rows": [{"id": 1, "covered": True, "evidence": ev_ok},
                         {"id": 2, "covered": False, "evidence": None},
                         {"id": 3, "covered": True, "evidence": ev_ok}]}

    def _c4_fake(system, user, max_tokens=900, use_cache=True, **_kw):
        return {"duties": duties3,
                "rows": [{"id": 1, "covered": True, "evidence": "凭空编造主导过三十个亿级项目"},
                         {"id": 2, "covered": True, "evidence": "凭空编造搭建了海外事业部"},
                         {"id": 3, "covered": False, "evidence": None}]}

    def _c4_bad(system, user, max_tokens=900, use_cache=True, **_kw):
        return {"rows": []}

    try:
        LCL.is_enabled = lambda: True
        LCL.chat_json = _c4_ok
        ratio, note, mode = LC._duty_coverage_llm(anno_res, jd_fx)
        check(abs(ratio - 2 / 3) < 1e-6 and mode == "llm" and "均有原文佐证" in note,
              "v3.6：C4 模型标注 2/3 覆盖，返回 ratio 而非分数，佐证状态可核对")
        c_ok = LC.evaluate_layer_c(anno_res, jd_fx)
        check(next(i for i in c_ok.items if i.code == "C4").score == round(2 / 3 * 7)
              and c_ok.c4_mode == "llm",
              "v3.6：C4 分值由引擎按覆盖比例 × 7 算，模型不直接给分")
        _v_jd = _ca(evaluate_layer_a(anno_res), b_doc, c_ok)
        if _v_jd.jd_skills_note:
            _dv_jd = RD.build_delivery_html(anno_res, _v_jd, b_doc.findings)
            check("岗位匹配 · 技能命中与缺口" in _dv_jd,
                  "v3.7.2：有 JD 时交付版在先修队列后呈现技能命中/缺口清单")

        LCL.chat_json = _c4_fake
        ratio_f, note_f, mode_f = LC._duty_coverage_llm(anno_res, jd_fx)
        check(abs(ratio_f - 2 / 3) < 1e-6 and mode_f == "llm_unverified"
              and "缺原文佐证需人工核对" in note_f,
              "v3.6：C4 证据改写不塌分，但显式标注缺佐证交人工复核（不静默采信）")

        LCL.chat_json = _c4_bad
        try:
            LC._duty_coverage_llm(anno_res, jd_fx)
            raised = False
        except Exception:  # noqa: BLE001
            raised = True
        check(raised, "v3.6：C4 畸形返回（无 duties/rows）抛错，由调用方回落兜底")

        LCL.is_enabled = lambda: False
        _r, _n, m_off = LC._evaluate_c4(anno_res, jd_fx)
        check(m_off == "offline_bigram" and "回落字面重合度" in _n,
              "v3.6：C4 未配置网关时回落 bigram，不中断出分")
    finally:
        LCL.chat_json, LCL.is_enabled = _orig_c4_chat, _orig_enabled

    # 职责句切分交给模型（旧版按 DUTY_VERBS 字面切，JD 同义改写会让分母 3→2）
    check("【任务一】" in LC.C4_USER and "duties" in LC.C4_USER
          and "{duties}" not in LC.C4_USER,
          "v3.6：C4 职责句由模型切分，prompt 不含 .format 花括号占位符（防 KeyError 回归）")

    # —— B10：改用区块角色，不再靠全文 5 词正则
    fake_edu = "2020年至今 负责教育行业客户的产品交付，主导 3 个项目落地，服务 50 家客户。"
    fake_res = ParsedResume(file_type="pdf", file_name="无教育背景.pdf",
                            full_text=fake_edu, paragraphs=[fake_edu])
    b10_fake = next(i for i in evaluate_layer_b_offline(fake_res).items if i.code == "B10")
    check(b10_fake.score == 1 and "未检测到教育/证书区块" in b10_fake.evidence,
          "v3.6：B10 不再被正文「教育行业客户」骗成 2/2")
    b10_doc = next(i for i in b_doc.items if i.code == "B10")
    check(b10_doc.max_score == 2 and "区块" in b10_doc.evidence,
          "v3.6：B10 改按教育/证书区块判呈现，分值上限不变")
    edu_txt = ("教育背景\n深圳大学 本科 软件工程 2010-2014\n专业认证\n"
               "PMP 项目管理专业人士\n工作经历\n"
               "主导订单系统重构，将日均处理量从 2 万单提升到 8 万单")
    edu_res = ParsedResume(file_type="pdf", file_name="教育证书夹具.pdf",
                           full_text=edu_txt, paragraphs=edu_txt.split("\n"))
    b10_edu = next(i for i in evaluate_layer_b_offline(edu_res).items if i.code == "B10")
    check(b10_edu.score == 2 and "呈现简洁" in b10_edu.evidence,
          "v3.6：B10 检测到教育/证书区块且简洁 → 2/2")
    bulky = "教育背景\n" + "\n".join(f"证书{i} 资格认证" for i in range(1, 11))
    bulky_res = ParsedResume(file_type="pdf", file_name="证书堆砌夹具.pdf",
                             full_text=bulky, paragraphs=bulky.split("\n"))
    b10_bulky = next(i for i in evaluate_layer_b_offline(bulky_res).items if i.code == "B10")
    check(b10_bulky.score == 1 and "偏堆砌" in b10_bulky.evidence,
          "v3.6：B10 教育/证书区块超 8 行判堆砌 → 1/2，不再恒定给分")
    # 防回归：短证书条目被标题词表判成 heading（line_kinds 压平为 HEADING），
    # B10 必须照样计入，否则 11 行证书会被当成 0 行「未检测到区块」而非堆砌。
    check(len(SEC.education_certificate_rows(bulky)) == 11
          and SEC.classify_lines(bulky).count(SEC.HEADING) == 11,
          "v3.6：短证书条目被判 heading 仍计入 B10 区块行数（不漏统计）")
    # 防回归：v3.5 尾部作用域会把技能/自评行连坐成 education，
    # B10 只认硬证据、不按作用域传播统计，避免凭空造出「堆砌」扣分。
    tail = "教育背景\n法学博士\n熟练使用 POS 系统\n幽默风趣、精力充沛"
    ec_tail = SEC.education_certificate_rows(tail)
    check(len(ec_tail) == 2 and all("POS" not in x and "幽默" not in x for x in ec_tail),
          "v3.6：B10 不按作用域传播统计，尾部连坐技能/自评行不制造堆砌扣分")

    # —— 主交付：needs_review 此前只在 md / 维度附页可见
    review_items = [it for ax in v_doc.axes for it in ax.items
                    if getattr(it, "needs_review", False)]
    check(dv.count('class="rv"') == len(review_items) and len(review_items) > 0,
          "v3.6：主交付逐项明细标记数 == needs_review 项数，低分不再不可解释")
    check("◆ 需人工复核" in dv and "◆ 人工复核项" in dv,
          "v3.6：主交付图例与口径注齐备，说明复核项含义")
    check(".detail .it .rv" in dv and "var(--ink-3)" in dv
          and ".detail .it .rv{" in dv,
          "v3.6：复核标记用中性墨字形，不借三态语义色（§2.3 白名单不放宽）")
    return locals()


# 小节依赖：{本节: {变量名: 提供它的小节}}，由转换脚本用 symtable 求出
_DEPS: dict[int, dict[str, int]] = {int(k): v for k, v in {"1": {"a": 0, "b": 0, "c": 0}, "3": {"v_gap": 1}, "6": {"Finding": 5, "RH": 3, "anno_res": 5, "b_doc": 5, "html_doc": 3, "v_doc": 5, "v_gap": 1}, "7": {"RD": 6, "anno_res": 5, "b_doc": 5, "dv": 6, "v_doc": 5}, "8": {"RD": 6, "anno_res": 5, "b_doc": 5, "dv": 6, "v_doc": 5}, "10": {"SEC": 9, "_wb": 9}, "11": {"SEC": 9, "_wb": 9}, "13": {"SEC": 9}, "14": {"SEC": 9, "_wb": 9}, "16": {"_wb": 9}, "17": {"_wb": 9}, "18": {"SEC": 9}, "19": {"SEC": 9}, "22": {"LBN": 20, "_o_cj": 20, "_o_v": 20, "_vlines": 20, "_vr": 20}, "25": {"LBN": 20, "_fake_lines": 20, "_o_cj": 20, "_o_v": 20, "_vlines": 20, "_vr": 20, "anno_res": 5}, "26": {"SEC": 9}, "28": {"anno_res": 5}, "29": {"LBN": 20, "LC": 21, "_o_cj": 20, "_vlines": 20, "llm_client": 2, "tempfile": 21}, "30": {"_F": 16, "_manuscript": 16, "wr": 16}, "31": {"SEC": 9}, "32": {"RD": 6, "SEC": 9, "_ca": 5, "anno_res": 5, "b_doc": 5, "dv": 6, "v_doc": 5}}.items()}
_SECS = {int(n[2:]): f for n, f in list(globals().items()) if re.fullmatch(r"_s\d\d", n)}


def _ns(k: int, memo: dict) -> dict:
    """运行第 k 节（先递归运行它依赖的小节），返回该节的局部变量。"""
    if k not in memo:
        args = {}
        for var, prod in _DEPS.get(k, {}).items():
            args[var] = _ns(prod, memo)[var]
        memo[k] = _SECS[k](**args)
    return memo[k]


def _run(k: int) -> None:
    global _SILENT
    memo: dict = {}
    _SILENT = True
    try:
        for prod in sorted({p for p in _DEPS.get(k, {}).values()}):
            _ns(prod, memo)
    finally:
        _SILENT = False
    _FAILS.clear()
    args = {var: memo[prod][var] for var, prod in _DEPS.get(k, {}).items()}
    _SECS[k](**args)
    if _FAILS:
        pytest.fail(f"{len(_FAILS)} 项未通过：\n" + "\n".join(f"  - {f}" for f in _FAILS), pytrace=False)


def test_s00_开头():
    _run(0)


def test_s01_6_v3_0_4_轴聚合契约():
    _run(1)


def test_s02_v3_1_LLM_判定层契约():
    _run(2)


def test_s03_v3_2_HTML_皮肤契约_阶段_3():
    _run(3)


def test_s04_v3_2_1_LLM_输入完整性_表格排版_docx():
    _run(4)


def test_s05_v3_3_批注版简历_稿件中心呈现():
    _run(5)


def test_s06_v3_4_交付版_一条动线_双段总_分_总_I_档_C():
    _run(6)


def test_s07_v3_7_2_交付版最小集_IA_5_4_2026_11_13_拍板():
    _run(7)


def test_s08_v3_7_4_稿件长卷卡片版_窄页主交付_IA_2_原_5_1():
    _run(8)


def test_s09_v3_5_行级区块作用域_证书_教育_技能不参评成果表达():
    _run(9)


def test_s10_v3_5_1_纯拉丁联系信息_语种无关_不误杀英文成果句():
    _run(10)


def test_s11_v3_6_1_猎聘导出档_合并单元格去重_平台模板行():
    _run(11)


def test_s12_v3_6_2_B11_空窗按区间_覆盖按诊断当年():
    _run(12)


def test_s13_v3_6_3_LLM_片段闸门误杀_分号句末_行角色优先_编号边界():
    _run(13)


def test_s14_v3_6_4_个人信息字段_求职意向薪资():
    _run(14)


def test_s15_v3_6_5_资历陈述不打绿标_只动呈现_不动计分():
    _run(15)


def test_s16_v3_6_6_PDF_软折行合并_单独项目符号行不印():
    _run(16)


def test_s17_v3_6_10_PDF_按字坐标判续行():
    _run(17)


def test_s18_v3_6_12_工作经验_等工作类标题切回作用域():
    _run(18)


def test_s19_v3_6_13_PDF_版式标题识别_词表外的同样式标题():
    _run(19)


def test_s20_v3_7_0_规则接行_LLM_逐行标注_mock_模型_不依赖网关():
    _run(20)


def test_s21_v3_7_5_改写方向数字闸门_待办_11_回复结构校验_待办_12():
    _run(21)


def test_s22_v3_7_6_B7_存在分三档_待办_3_用户拍板():
    _run(22)


def test_s23_v3_7_7_A8_页数两处补漏_B5_改占比分档_待办_6_用户拍板():
    _run(23)


def test_s24_v3_7_8_C2_职位名分解比对_四档_待办_5_用户拍板():
    _run(24)


def test_s25_v3_7_9_A10_认现状_标点规范_疑似错字只提示_待办_4_用户拍板():
    _run(25)


def test_s26_v3_7_10_PDF_双栏竖缝切栏_元数据水印_待办_13a_剩余():
    _run(26)


def test_s27_v3_7_11_双栏不扣分_绿标边界_B_2026_11_17_用户拍板():
    _run(27)


def test_s28_v3_7_12_JD_技能抽取_面试官深挖统一走主网关():
    _run(28)


def test_s29_v3_7_13_B8_技能分组三档_2026_11_17_用户拍板():
    _run(29)


def test_s30_v3_6_7_改写方向在短语边界截断_不切断引号():
    _run(30)


def test_s31_v3_6_9_B_层全轮退化取最严一轮_降级_llm_partial():
    _run(31)


def test_s32_v3_6_C4_语义判定_C5_反堆词_B10_区块化_主交付复核标记():
    _run(32)


def test_s33_离线产物标明不得交付():
    """2026-11-18 方案 A：离线（链路调试）不是交付口径，交付版与 md 都必须写明，文件名另加「_调试版」。"""
    from scorer import report_delivery as _RD33
    from scorer import report_markdown as _RP33
    from scorer.parser import ParsedResume as _PR33
    global _SILENT
    _SILENT = True
    try:
        ns = _ns(1, {})        # 静默重跑依赖小节，不重复计入断言数
    finally:
        _SILENT = False
    v = ns["v_gap"]
    v.judge_mode = "offline_heuristic"
    dv = _RD33.build_delivery_html(_PR33(file_type="pdf", file_name="x.pdf", full_text="负责日常运营"), v, [])
    md = _RP33.build_report(_PR33(file_type="pdf", file_name="x.pdf", full_text="负责日常运营"), v)
    assert "链路调试模式" in dv and "不得交付" in dv, "离线交付版必须有不得交付横幅"
    assert "不得交付" in md and "未接入 LLM" in md, "离线 md 必须写明不得交付"


def test_s34_档位边界():
    """2026-11-18 变异测试发现：档线挪一挪，现有检查全拦不住（语料里没有落在档线附近的样本）。
    这里直接钉住 B1 的分档函数。"""
    from scorer.layer_b_lines import B1_EDGES, _band
    edges = B1_EDGES
    cases = {0.00: 0, 0.10: 0, 0.20: 1, 0.40: 2, 0.60: 3, 1.00: 3}
    for v, want in cases.items():
        assert _band(v, edges) == want, f"B1 比例 {v} 应得档位 {want}，实得 {_band(v, edges)}"
    # 正落在档线上（或差 < 0.05）按从严取低档：这是「贴近档线按低档」的既有口径
    assert [_band(e, edges) for e in edges] == [0, 1, 2], "档线 0.15/0.30/0.50 正落点时取低一档"
    # B2 已于 v3.7.17 并入 B4：B4 满分 10，每条「只写职责且无量化」扣 2（≥5 条即 0 分）
    from scorer.facts import BFacts as _BF34
    from scorer.facts import LineFacts as _LF34
    from scorer.layer_b import B_SPEC as _BS34
    from scorer.layer_b import BItem as _BI34
    from scorer.score_b import score_b as _sb34
    _base = [_BI34(x["code"], x["name"], x["max"], x["max"], "依据", "")
             for x in _BS34 if x["code"] not in ("B1", "B3", "B4", "B5", "B7")]
    def _b4(duty: int) -> int:
        lines = [_LF34(f"L{i}", "一段足够长的职责描述文字", "duty", has_quant=False, outcome="duty")
                 for i in range(duty)]
        if not duty:
            lines = [_LF34("L1", "主导项目上线，转化率提升 20%", "achievement", has_quant=True,
                           strength="strong", outcome="change")]
        return next(i.score for i in _sb34(_BF34(lines=lines), _base).items if i.code == "B4")
    assert [_b4(n) for n in (0, 1, 3, 5)] == [10, 8, 4, 0], "B4 每条职责扣 2，满分 10"



def test_s35_项目经验提示_不计分():
    """2026-11-18 用户拍板：项目经验栏只出诊断提示，不进任何分项（国内平台常单列此栏）。"""
    from scorer import sections as _S35
    from scorer.layer_b import _project_hint as _PH35
    from scorer.parser import ParsedResume as _PR35
    st = _S35.project_section_stats("个人信息\n项目经验\n项目一：主导上线，GMV +30%\n项目二：重构结算\n教育背景\n某大学")
    assert st["present"] and st["lines"] == 2, f"应识别项目栏 2 行，实得 {st}"
    st2 = _S35.project_section_stats("工作经历\n负责日常运营")
    assert not st2["present"], "没有项目栏时不应误报"
    r1 = _PR35(file_type="pdf", file_name="a.pdf", full_text="项目经验\n项目一：主导上线")
    r2 = _PR35(file_type="pdf", file_name="b.pdf", full_text="工作经历\n负责运营")
    assert "检测到" in _PH35(r1) and "未检测到" in _PH35(r2), "提示文案随有无项目栏切换"


def test_s36_事实与评分分离():
    """第三批（ADR-1）：A/B/C 三层的事实抽取与评分分开，评分是只吃事实的纯函数。"""
    from scorer.layer_a import AFacts, extract_a, score_a
    from scorer.layer_c import CFacts, score_c
    from scorer.parser import ParsedResume as _PR36
    r = _PR36(file_type="pdf", file_name="x.pdf", full_text="个人信息\n张三 13800138000 a@b.com\n教育背景\n某大学 本科")
    assert score_a(extract_a(r)).items[0].code == "A1", "A1 是首项"
    assert [i.code for i in score_a(AFacts()).items] == [f"A{i}" for i in range(1, 11)], "空事实也能评分（不依赖简历对象）"
    f = CFacts(skills=["Python", "SQL"], hits=["Python"], hit_ratio=0.5)
    out = score_c(f)
    assert [i.code for i in out.items] == ["C1", "C2", "C3", "C4", "C5"], "C 层五项齐全"
    assert out.items[0].score == 3 and "1/2" in out.items[0].evidence, "C1 命中 1/2 得 3 分（6 × 0.5）"


def test_s37_呈现层关键契约():
    """2026-11-18：把变异测试漏掉的 5 个呈现类判据钉进契约（此前只能靠 golden 发现）。"""
    from scorer import analysis as _RP37
    from scorer import registry as _REG37
    from scorer import report_delivery as _RD37
    from scorer import report_markdown as _RM37
    from scorer.axes import compute_axes as _AX37
    from scorer.layer_a import AItem as _AI37
    from scorer.layer_a import LayerAResult as _AL37
    from scorer.layer_b import B_SPEC as _BS37
    from scorer.layer_b import BItem as _BI37
    from scorer.layer_b import LayerBResult as _BL37
    from scorer.layer_c import CItem as _CI37
    from scorer.layer_c import LayerCResult as _CL37
    from scorer.parser import ParsedResume as _PR37

    a_items = [_AI37(d.code, d.name, True, d.max, d.max, "依据")
               for d in _REG37.ITEMS if d.axis and d.code.startswith("A")]
    b_items = [_BI37(s["code"], s["name"], s["max"], s["max"], "依据", "") for s in _BS37]
    next(i for i in b_items if i.code == "B11").score = 0      # 不可改项（履历事实）
    next(i for i in b_items if i.code == "B1").score = 0       # 可修项
    next(i for i in b_items if i.code == "B8").score = 0       # 不计分诊断提示
    c = _CL37(items=[_CI37("C1", "硬技能覆盖", 6, 6, "依据"),
                     _CI37("C2", "职位名匹配", 5, 5, "依据"),
                     _CI37("C3", "职级对齐", 2, 4, "JD 要求 5 年+"),
                     _CI37("C4", "经验对齐", 7, 7, "依据"),
                     _CI37("C5", "软技能词", 3, 3, "依据")])
    v = _AX37(_AL37(items=a_items), _BL37(items=b_items), c)

    assert "B11" in _REG37.UNFIXABLE and _REG37.BY_CODE["B11"].cost_min is None, \
        "B11 必须属于不可改项且不进先修队列（履历事实，补不了分）"
    gaps = _RP37._collect_gaps(v)
    assert all(g["code"] != "B11" for g in gaps), "先修队列必须排除不可改项（B11）"
    r = _PR37(file_type="pdf", file_name="测试.pdf", full_text="负责日常运营")
    dv = _RD37.build_delivery_html(r, v, [])
    assert '<span class="v">不计分</span>' in dv, "交付版的不计分项必须显示「不计分」，不能显示分数"
    assert "<b>岗位硬约束（不计分标签）</b>" in dv, "交付版必须保留岗位硬约束标签文案"
    md = _RM37.build_report(r, v)
    assert "（可补 +" in md, "md 报告必须写「可补 +N 分」"
    # 自动转义：简历原文里的 HTML 片段必须被转义（模板环境关掉 autoescape 时这条会失败）
    evil = _PR37(file_type="pdf", file_name="<script>x</script>.pdf", full_text="负责日常运营")
    dv2 = _RD37.build_delivery_html(evil, v, [])
    assert "&lt;script&gt;" in dv2 and "<script>x" not in dv2, "交付版必须转义文件名等原文里的 HTML"


def test_s38_A9_只比经历起点():
    """v3.7.18：A9 只比各段经历的起点；同段「起 < 止」、嵌在上段内的子项目都不算未倒序。"""
    from scorer.layer_a import _a9_reverse_ok as ok
    m = lambda y, mo=1: y * 12 + mo - 1
    assert ok([(m(2021, 10), m(2026, 11)), (m(2024, 9), m(2025, 1)), (m(2018, 1), m(2021, 10)), (m(2014), m(2018))]), \
        "倒序简历（含嵌套子项目）必须判通过"
    assert not ok([(m(2003, 7), m(2009, 12)), (m(2009, 12), m(2013, 12)), (m(2014), m(2018))]), \
        "正序简历必须判未倒序"


def test_s39_C1_语义命中与并列组(monkeypatch):
    """v3.7.19：C1 语义命中须有原文佐证；「A、B、C 等」任选其一的并列项按一组计。"""
    from scorer import layer_c as LC
    from scorer import llm_client as LL
    from scorer.parser import ParsedResume as _PR39
    r = _PR39(file_type="pdf", file_name="x.pdf",
              full_text="工作经历\n用 Grafana 看板监控交付进度\n证书：PMP、ACP")
    skills = ["数据看板", "PMP", "PRINCE2", "ACP", "低代码"]
    reply = {"groups": [[2, 3, 4]],
             "rows": [{"id": 1, "hit": True, "evidence": "Grafana 看板"},
                      {"id": 2, "hit": True, "evidence": "PMP"},
                      {"id": 3, "hit": False, "evidence": None},
                      {"id": 4, "hit": True, "evidence": "ACP"},
                      {"id": 5, "hit": True, "evidence": "钉钉宜搭搭建审批流"}]}   # 原文没有 → 必须作废
    monkeypatch.setattr(LL, "is_enabled", lambda: True)
    monkeypatch.setattr(LL, "chat_json", lambda *a, **k: reply)
    f = LC.CFacts(skills=list(skills))
    LC._evaluate_c1(f, r, "持有 PMP、PRINCE2、ACP 等证书者优先", r.full_text.lower())
    assert f.c1_mode == "llm" and f.c1_dropped == 1, "佐证在原文找不到的语义命中必须作废并计数"
    assert f.c1_units == 3 and f.c1_met == 2, "PMP/PRINCE2/ACP 合并为 1 组，分母 3、命中 2（数据看板 + 证书组）"
    assert "数据看板" in f.hits and "低代码" not in f.hits, "同义命中采信、无佐证命中不采信"
    assert f.missing == ["低代码"], "所在组已满足的 PRINCE2 不得再记缺口"
    item = next(i for i in LC.score_c(f).items if i.code == "C1")
    assert item.score == round(2 / 3 * 6) == 4, "分值仍按命中比例 × 6 由规则算"


def test_s40_C1_LLM失败回落字面(monkeypatch):
    """v3.7.19：C1 调用失败回落字面口径，标 c1_mode，不中断出分。"""
    from scorer import layer_c as LC
    from scorer import llm_client as LL
    from scorer.parser import ParsedResume as _PR40

    def boom(*a, **k):
        raise LL.LLMError("网关 503")
    monkeypatch.setattr(LL, "is_enabled", lambda: True)
    monkeypatch.setattr(LL, "chat_json", boom)
    r = _PR40(file_type="pdf", file_name="x.pdf", full_text="熟练使用 Python 与 SQL")
    f = LC.CFacts(skills=["Python", "Java"])
    LC._evaluate_c1(f, r, "熟悉 Python、Java", r.full_text.lower())
    assert f.c1_mode.startswith("literal[") and f.hits == ["Python"] and f.c1_units == 2, \
        "失败时按字面命中、分母按技能数，并在 c1_mode 留痕"
