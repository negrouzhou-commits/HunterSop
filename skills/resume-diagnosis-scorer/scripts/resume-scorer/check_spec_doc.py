#!/usr/bin/env python3
"""
规格文档 ↔ 代码 一致性校验器
--------------------------------------------------------------------------
起因：105 分 BUG 的本质不是算式错，是「文档说 40、代码算 45、run.py 分母写 100」
三处各自为政。只修数字不修流程，下次还会错。

本脚本把对齐变成可执行检查：
  1. 规格 md 表格里的分值  ==  代码运行时各项 max_score
  2. 各层求和 == 32 / 43 / 25，总和 == 100（L1 判定引擎口径）
  3. 4 轴构成 == scorer/axes.py（v3.0 对外口径）：轴项互斥完备、轴上限 28/15/30/21 = 94
  4. 每个 md 行都填了「分值依据」，且引用了 P1–P4 原则（或显式标注违反）
  5. 口径版本戳一致（version.py ↔ 规格文档头部 v3.0）
  （原第 6 条「代码双副本同源」已随开发源迁入 skill-box 仓库删除：只剩一份代码）

位置：skills/resume-diagnosis-scorer/scripts/resume-scorer/check_spec_doc.py
规格：skills/resume-diagnosis-scorer/references/闲鱼简历诊断评分体系v2规格.md（唯一一份）
语料：RESUME_CORPUS_DIR（默认 ~/persona/jobhunter/素材/简历数据集，递归取 pdf/docx 任一份）

用法：python3 check_spec_doc.py
退出码 0 = 全过，1 = 有失败项
"""
from __future__ import annotations

import glob
import os
import re
import sys
from pathlib import Path

SCORER = Path(__file__).resolve().parent                    # scripts/resume-scorer
SKILL_ROOT = SCORER.parent.parent                           # skills/resume-diagnosis-scorer
SPEC = SKILL_ROOT / "references" / "闲鱼简历诊断评分体系v2规格.md"

LAYER_TOTAL = {"A": 32, "B": 43, "C": 25}
GRAND_TOTAL = 100
SCORER_VERSION = "3.0"

# 4 轴构成（唯一口径源：scorer/axes.py；此处只写预期值用于比对）
AXES_EXPECT = {
    "机器可读": ({"A1", "A2", "A3", "A4", "A5", "A6", "A7", "A9", "A10"}, 28),
    "结构完整": ({"A8", "B7", "B9", "B10", "B11"}, 15),
    "成果表达": ({"B1", "B3", "B4", "B5", "B6"}, 30),
    "岗位匹配": ({"C1", "C2", "C4", "C5"}, 21),
}
TAG_EXPECT = {"C3", "B8"}                    # 不计分：C3 标签、B8 诊断提示（v3.7.14）

fails: list[str] = []
warns: list[str] = []


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def bad(msg: str) -> None:
    fails.append(msg)
    print(f"  ✗ {msg}")


def warn(msg: str) -> None:
    warns.append(msg)
    print(f"  ! {msg}")


# ---------------------------------------------------------------- 1. 文档侧
def parse_spec() -> dict[str, dict[str, dict]]:
    """从 md 的三张明细表里抽出 {层: {项码: {name, score, src, basis}}}"""
    text = SPEC.read_text(encoding="utf-8")
    out: dict[str, dict[str, dict]] = {"A": {}, "B": {}, "C": {}}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6:
            continue
        m = re.fullmatch(r"([ABC])(\d+)", cells[0])
        if not m:
            continue
        layer, code = m.group(1), cells[0]
        try:
            score = int(cells[3])
        except ValueError:
            bad(f"文档 {code} 的分值列不是整数：{cells[3]!r}")
            continue
        out[layer][code] = {
            "name": cells[1],
            "score": score,
            "src": cells[4],
            "basis": cells[5],
        }
    return out


# ---------------------------------------------------------------- 2. 代码侧
def parse_code() -> dict[str, dict[str, int]]:
    """跑一次完整评估，拿运行时真值（最可靠，不受源码排版影响）"""
    sys.path.insert(0, str(SCORER))
    from scorer.layer_a import evaluate_layer_a
    from scorer.layer_b import evaluate_layer_b_offline
    from scorer.layer_c import evaluate_layer_c
    from scorer.parser import parse_file

    # 语料目录：RESUME_CORPUS_DIR 覆盖，默认 ~/persona/jobhunter/素材/简历数据集（2026-11-13 用户指定）
    corpus = Path(os.environ.get(
        "RESUME_CORPUS_DIR",
        Path.home() / "persona" / "jobhunter" / "素材" / "简历数据集")).expanduser()
    pdfs = sorted(glob.glob(str(corpus / "**" / "*.pdf"), recursive=True)) + \
        sorted(glob.glob(str(corpus / "**" / "*.docx"), recursive=True))
    if not pdfs:
        raise RuntimeError(f"找不到简历样本（{corpus} 下无 pdf/docx），无法取运行时真值；"
                           "先设 RESUME_CORPUS_DIR 指向语料根目录")
    r = parse_file(pdfs[0])
    a = evaluate_layer_a(r)
    b = evaluate_layer_b_offline(r)
    jd_file = SCORER / "示例输出" / "示例JD.txt"
    c = evaluate_layer_c(r, jd_file.read_text(encoding="utf-8")) if jd_file.exists() else None

    out: dict[str, dict[str, int]] = {}
    for tag, layer in (("A", a), ("B", b), ("C", c)):
        if layer is None:
            continue
        out[tag] = {it.code: it.max_score for it in layer.items}
    return out


# ---------------------------------------------------------------- 3. 比对
def main() -> int:
    print("=" * 62)
    print("  规格文档 ↔ 代码 一致性校验")
    print("=" * 62)

    spec = parse_spec()
    code = parse_code()

    for layer in ("A", "B", "C"):
        print(f"\n【{layer} 层】")
        s_map, c_map = spec[layer], code.get(layer, {})

        if not s_map:
            bad(f"{layer} 层在文档中未解析到任何项")
            continue
        if not c_map:
            bad(f"{layer} 层在代码中未产出任何项")
            continue

        # 3.1 项集合一致
        only_doc = set(s_map) - set(c_map)
        only_code = set(c_map) - set(s_map)
        if only_doc:
            bad(f"文档有、代码无：{sorted(only_doc)}")
        if only_code:
            bad(f"代码有、文档无：{sorted(only_code)}")
        if not only_doc and not only_code:
            ok(f"项集合一致（{len(c_map)} 项）")

        # 3.2 逐项分值一致
        diffs = [
            f"{k}: 文档 {s_map[k]['score']} vs 代码 {c_map[k]}"
            for k in sorted(set(s_map) & set(c_map))
            if s_map[k]["score"] != c_map[k]
        ]
        if diffs:
            for d in diffs:
                bad(f"分值不一致 → {d}")
        else:
            ok("逐项分值全部一致")

        # 3.3 层内求和
        s_sum = sum(v["score"] for v in s_map.values())
        c_sum = sum(c_map.values())
        tgt = LAYER_TOTAL[layer]
        if s_sum == c_sum == tgt:
            ok(f"层内求和 {c_sum} = 标称 {tgt}")
        else:
            bad(f"层内求和不符：文档 {s_sum} / 代码 {c_sum} / 标称 {tgt}")

        # 3.4 每项都有分值依据，且能追溯到 P1–P4
        miss = [k for k, v in s_map.items() if len(v["basis"]) < 8]
        if miss:
            bad(f"分值依据缺失或过短：{miss}")
        else:
            ok("每项均有分值依据")

        no_principle = [
            k for k, v in s_map.items()
            if not re.search(r"P[1-4]", v["basis"]) and "违反" not in v["basis"]
        ]
        if no_principle:
            warn(f"未标注遵循/违反哪条原则（可接受但降低可审计性）：{no_principle}")
        else:
            ok("分值依据均可追溯到 P1–P4")

        # 3.5 出处列不能写成分值来源
        suspicious = [
            k for k, v in s_map.items()
            if v["src"] and re.search(r"\d+\s*分|权重最高", v["src"])
        ]
        if suspicious:
            bad(f"出处列混入了分值表述（v2.0 的老毛病）：{suspicious}")

    # 3.6 L1 引擎总分（判定引擎口径不变）
    print("\n【L1 引擎总分】")
    total = sum(sum(v["score"] for v in spec[L].values()) for L in ("A", "B", "C"))
    if total == GRAND_TOTAL:
        ok(f"A+B+C = {total} = {GRAND_TOTAL}（25 项判定口径）")
    else:
        bad(f"总分 {total} ≠ {GRAND_TOTAL}")

    # 3.6b 4 轴构成（v3.0 对外口径）
    print("\n【4 轴构成】")
    try:
        sys.path.insert(0, str(SCORER))
        from scorer.axes import (
            AX_MAX,
            AXES,
            AXES_ORDER,
            GRAND_MAX,
            NO_JD_MAX,
            TAG_ITEMS,
        )
    except Exception as e:                                  # noqa: BLE001
        AXES = None
        bad(f"无法加载 scorer/axes.py：{e}")
    if AXES is not None:
        all_codes = set()
        for name in AXES_ORDER:
            codes, expect_max = AXES_EXPECT[name]
            got = AXES.get(name, set())
            if got != codes:
                bad(f"轴「{name}」构成不符：代码 {sorted(got)} vs 规格 {sorted(codes)}")
            else:
                ok(f"轴「{name}」构成一致（{len(codes)} 项）")
            if AX_MAX.get(name) != expect_max:
                bad(f"轴「{name}」上限不符：代码 {AX_MAX.get(name)} vs 规格 {expect_max}")
            else:
                ok(f"轴「{name}」上限 = {expect_max}")
            overlap = all_codes & got
            if overlap:
                bad(f"轴「{name}」与先前轴重叠：{sorted(overlap)}")
            all_codes |= got
        if set(TAG_ITEMS) == TAG_EXPECT:
            ok("不计分项 = C3 + B8")
        else:
            bad(f"标签项不符：代码 {sorted(TAG_ITEMS)} vs 规格 {sorted(TAG_EXPECT)}")
        if all_codes | TAG_EXPECT == {f"A{i}" for i in range(1, 11)} | {f"B{i}" for i in (1, 3, 4, 5, 6, 7, 8, 9, 10, 11)} | {f"C{i}" for i in range(1, 6)}:
            ok("4 轴 + 标签覆盖全部 25 项")
        else:
            bad("4 轴 + 标签未覆盖全部 25 项")
        if GRAND_MAX == 94 and NO_JD_MAX == 73:
            ok("能力分上限 94 ｜ 无 JD 基数 73")
        else:
            bad(f"能力分上限 {GRAND_MAX} / 无 JD 基数 {NO_JD_MAX} ≠ 94/73")

    # 3.7 无 JD 归一化基数
    print("\n【无 JD 归一化基数】")
    no_jd = LAYER_TOTAL["A"] + LAYER_TOTAL["B"]
    # 引擎层 A+B = 75，减去 B 层不计分的 B8（2）= 对外无 JD 基数 73
    if no_jd - 2 == 73:
        ok("引擎层 A+B = 75，减不计分 B8 2 分 = 73；对外口径 = 94 − 岗位匹配 21 = 73，两者一致")
    else:
        bad(f"A+B − B8 = {no_jd - 2} ≠ 73")

    # 3.75 文档里的项数必须与注册表一致（26→25 这类改动曾漏改 SKILL/README）
    print("\n【文档项数】")
    from scorer import registry as REGISTRY
    n_items = len(REGISTRY.ITEMS)
    for f, pat in ((
            SKILL_ROOT / "SKILL.md", r"三层 (\d+) 项"), (
            SCORER / "README.md", r"三层 (\d+) 项"), (
            SPEC, r"总体结构：三层 (\d+) 项")):
        text = f.read_text(encoding="utf-8")
        m = re.search(pat, text)
        if not m:
            bad(f"{f.name} 里找不到「三层 N 项」")
        elif int(m.group(1)) != n_items:
            bad(f"{f.name} 写「三层 {m.group(1)} 项」，注册表是 {n_items} 项")
        else:
            ok(f"{f.name} 项数一致（{n_items}）")

    # 3.8 口径版本戳
    print("\n【口径版本】")
    try:
        sys.path.insert(0, str(SCORER))
        from scorer import version as V
        if V.SPEC_VERSION == SCORER_VERSION:
            ok(f"代码口径 v{V.SPEC_VERSION} = 校验器预期 v{SCORER_VERSION}")
        else:
            bad(f"代码口径 v{V.SPEC_VERSION} ≠ 校验器预期 v{SCORER_VERSION}")
        if (V.A_MAX_TOTAL, V.B_MAX_TOTAL, V.C_MAX_TOTAL) == (
                LAYER_TOTAL["A"], LAYER_TOTAL["B"], LAYER_TOTAL["C"]):
            ok("version.py 三层标称与校验器一致")
        else:
            bad(f"version.py 标称 {(V.A_MAX_TOTAL, V.B_MAX_TOTAL, V.C_MAX_TOTAL)} "
                f"≠ 校验器 {tuple(LAYER_TOTAL.values())}")
    except Exception as e:                                  # noqa: BLE001
        bad(f"无法读取 version.py：{e}")

    header_ver = re.search(r"版本：(v[\d.]+)", SPEC.read_text(encoding="utf-8"))
    if header_ver and header_ver.group(1).lstrip("v") == SCORER_VERSION:
        ok(f"规格文档头部版本 v{SCORER_VERSION}")
    else:
        bad(f"规格文档头部版本 {header_ver.group(1) if header_ver else '缺失'} ≠ v{SCORER_VERSION}")

    # 原 3.9「代码双副本同源」已删除（2026-11-13）：开发源迁入 skill-box 仓库后只剩一份代码，
    # 双副本这个病根本身不存在了，sync_skill.py 随之退役。

    print("\n" + "=" * 62)
    if fails:
        print(f"  ❌ {len(fails)} 项失败" + (f"、{len(warns)} 项警告" if warns else ""))
        print("=" * 62)
        return 1
    print("  ✅ 全部通过" + (f"（{len(warns)} 项警告）" if warns else ""))
    print("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())