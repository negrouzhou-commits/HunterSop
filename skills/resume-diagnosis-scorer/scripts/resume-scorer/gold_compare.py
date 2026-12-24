"""金标对比：用户人工标注 vs 引擎判定，回答「引擎和人一致吗」「人自己稳不稳」。

  python3 gold_compare.py <标注结果.json> <_engine.json>

输出四块，全部列出、不截断：
  1. 自我一致性：第 1 轮 vs 第 2 轮（复标那一份），逐题 Cohen's kappa 与一致率
  2. 引擎 vs 人（第 1 轮）：逐题 kappa、一致率、混淆矩阵
  3. 整份分档：人 vs 引擎，翻转几份
  4. 分歧清单：每条不一致的行（行号 + 题目 + 人 / 引擎），供逐条复核

判读（预先写定，不看结果再定）：
  - 自我一致 kappa < 0.6 → 标准本身不稳，先定标准，不评引擎
  - 引擎 vs 人 kappa ≥ 0.6 且分档翻转 ≤ 1 份 → 引擎可用，在现有代码上迭代
  - 否则 → 列出分歧集中的题目，是判定标准问题还是实现问题逐条看
kappa 只在两边都至少出现两种取值时有意义；全同一类时如实标「不可算」，不报假数。
"""
from __future__ import annotations

import json
import sys
from collections import Counter

FIELDS = [("work", "是经历条目"), ("outcome", "写了结果"), ("has_quant", "可验证数字"), ("strength", "动词强弱")]


def _eng_val(e: dict, k: str):
    if k == "work":
        return "y" if e["work"] else "n"
    if not e["work"]:
        return None
    v = e[k]
    if k == "has_quant":
        return "y" if v else "n"
    return v


def kappa(a: list, b: list):
    """Cohen's kappa：(p_o − p_e) / (1 − p_e)。两边合计只有一种取值时返回 None。"""
    n = len(a)
    if n == 0 or len(set(a) | set(b)) < 2:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb[c] for c in set(a) | set(b)) / (n * n)
    return None if pe == 1 else (po - pe) / (1 - pe)


def _pairs(h: dict, other: dict, other_is_engine: bool, k: str):
    pa, pb, ids = [], [], []
    for lid, hv in h.items():
        if lid.startswith("_"):
            continue
        ov = other.get(lid)
        if ov is None:
            continue
        a = hv.get(k)
        b = _eng_val(ov, k) if other_is_engine else ov.get(k)
        if k != "work" and (hv.get("work") != "y" or (b is None)):
            continue          # 子问题只在双方都认为是经历条目时比
        if k != "work" and not other_is_engine and ov.get("work") != "y":
            continue
        pa.append(a)
        pb.append(b)
        ids.append(lid)
    return pa, pb, ids


def _fmt(kp, a, b) -> str:
    agree = sum(x == y for x, y in zip(a, b))
    ks = "不可算（一边只有一种取值）" if kp is None else f"{kp:.2f}"
    return f"kappa {ks}｜一致 {agree}/{len(a)}"


def _guard(lab: dict, eng: dict) -> None:
    """输入自检：这些情况会静默产出无意义结论（0/0、键对不上），必须直接报错。"""
    names = {t for t in lab["labels"].get("r1", {})}
    if not names:
        raise SystemExit("第 1 轮标注为空：导出的文件不对，或标注页被重置")
    if not lab["labels"].get("r2"):
        raise SystemExit("第 2 轮标注为空：尚未复标；对比需要两轮才能判断标准稳不稳")
    if not (set(lab["labels"]["r2"]) & names):
        raise SystemExit(f"两轮的语料名对不上：{sorted(lab['labels']['r2'])} vs {sorted(names)}"
                         "（多半是浏览器编码问题导致键乱码）")
    if not {lab.get("recheck", "") for _ in [0]} <= names:
        raise SystemExit(f"复标对象 {lab.get('recheck')!r} 不在第 1 轮的语料里")
    missing = names - set(eng)
    if missing:
        raise SystemExit(f"引擎快照缺语料：{sorted(missing)}")


def main() -> int:
    with open(sys.argv[1], encoding="utf-8") as _fh:
        lab = json.load(_fh)
    with open(sys.argv[2], encoding="utf-8") as _fh:
        eng = json.load(_fh)
    _guard(lab, eng)
    r1, r2, re_name = lab["labels"]["r1"], lab["labels"].get("r2", {}), lab["recheck"]

    print(f"== 1. 自我一致性（第 1 轮 vs 第 2 轮，复标「{re_name}」）")
    self_ok = None
    if re_name in r2 and re_name in r1:
        ks = []
        for k, label in FIELDS:
            a, b, _ = _pairs(r1[re_name], r2[re_name], False, k)
            kp = kappa(a, b)
            ks.append(kp)
            print(f"  {label}：{_fmt(kp, a, b)}")
        g1, g2 = r1[re_name].get("_grade"), r2[re_name].get("_grade")
        print(f"  整份分档：第 1 轮 {g1}，第 2 轮 {g2}" + ("（一致）" if g1 == g2 else "（不一致）"))
        valid = [x for x in ks if x is not None]
        self_ok = bool(valid) and min(valid) >= 0.6
    else:
        print("  第 2 轮还没做，自我一致性不可算")

    print("\n== 2. 引擎 vs 人（第 1 轮）")
    diffs = []
    eng_ks = []
    for k, label in FIELDS:
        A, B = [], []
        for name, h in r1.items():
            if name not in eng:
                continue
            a, b, ids = _pairs(h, eng[name]["lines"], True, k)
            A += a
            B += b
            diffs += [(name, lid, label, x, y) for lid, x, y in zip(ids, a, b) if x != y]
        kp = kappa(A, B)
        eng_ks.append(kp)
        cm = Counter(zip(A, B))
        print(f"  {label}：{_fmt(kp, A, B)}　混淆（人→引擎）：" +
              "，".join(f"{x}→{y} {c}" for (x, y), c in sorted(cm.items(), key=str)))

    print("\n== 3. 整份分档")
    flips = 0
    for name, h in r1.items():
        if name in eng:
            hg, eg = h.get("_grade"), eng[name]["grade"]
            flips += hg != eg
            print(f"  {name}：人 {hg}｜引擎 {eg}（{eng[name]['score']} 分）" + ("" if hg == eg else "　← 翻转"))

    print(f"\n== 4. 分歧清单（{len(diffs)} 条，全部列出）")
    for name, lid, label, x, y in diffs:
        print(f"  {name} {lid}　{label}：人 {x}｜引擎 {y}")

    print("\n== 判读（规则见文件头，预先写定）")
    valid = [x for x in eng_ks if x is not None]
    if self_ok is False:
        print("  自我一致 kappa < 0.6：标准本身不稳，先定标准，暂不评引擎")
    elif valid and min(valid) >= 0.6 and flips <= 1:
        print("  引擎与人一致（各题 kappa ≥ 0.6、分档翻转 ≤ 1）：在现有代码上迭代")
    else:
        print("  引擎与人不一致：看第 4 块分歧集中在哪道题，逐条判是标准问题还是实现问题")
    if self_ok is None:
        print("  注意：第 2 轮未做，上面的结论缺「标准稳不稳」这一前提")
    return 0


if __name__ == "__main__":
    sys.exit(main())
