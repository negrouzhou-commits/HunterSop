"""B 层事实快照对比：证明「事实没变」。

  python3 check_facts.py --record     # 录当前代码的事实快照
  python3 check_facts.py              # 与快照逐字段比较，任何差异退出码 1

重构 B 层的验证工具：分数、md、HTML 已经由 check_golden 逐字节兜住，
本工具补的是「事实对象本身有没有在拆分中悄悄改变」。快照存 ~/.cache/resume-scorer/facts/（含简历原文）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))
from check_regression import CORPUS

OUT = Path.home() / ".cache" / "resume-scorer" / "facts" / "llm_facts.json"
FIELDS = ("role", "has_quant", "strength", "outcome", "verb", "rewrite", "typo")


def _norm(snap) -> dict:
    """把 annotate 的返回归一成可比较的纯数据（兼容 dict 与 dataclass 两种形态）。"""
    rows = snap["rows"] if isinstance(snap, dict) else snap.lines
    items = rows.items() if isinstance(rows, dict) else ((r.id, r) for r in rows)
    lines = []
    for lid, v in items:
        g = (lambda k, d=None, _v=v: _v.get(k, d)) if isinstance(v, dict) else (lambda k, d=None, _v=v: getattr(_v, k, d))
        rec = {"id": lid, "text": g("text", "")}
        rec.update({k: (list(g(k)) if k == "typo" and g(k) else g(k)) for k in FIELDS})
        lines.append(rec)
    n = (lambda k, d=None: snap.get(k, d)) if isinstance(snap, dict) else (lambda k, d=None: getattr(snap, k, d))
    return {"lines": lines, "idioms": n("idioms", []), "summary": n("summary", {}),
            "votes": n("votes", 0), "degraded_rounds": n("degraded_rounds", 0),
            "all_degraded": n("all_degraded", False), "round_quant": n("round_quant", []),
            "problems": len(n("problems", [])), "conflicts": n("conflicts", 0)}


def _canon(rec: dict) -> dict:
    """旧快照里非成果行的字段是 None（dict 无键），新事实对象是类型默认值 —— 归一后再比。"""
    for x in rec.get("lines", []):
        x["has_quant"] = bool(x.get("has_quant"))
        for k in ("strength", "outcome", "verb", "rewrite"):
            x[k] = x.get(k) or ""
        x["typo"] = list(x["typo"]) if x.get("typo") else None
    return rec


def collect() -> dict:
    from scorer.layer_b_lines import annotate, build_lines
    from scorer.parser import parse_file
    out = {}
    for p in CORPUS:
        if not p.exists():
            continue
        r = parse_file(str(p))
        out[p.stem] = _norm(annotate(build_lines(r)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    cur = collect()
    if a.record and not cur:
        # 与 check_regression 同一口径：0 份语料录出「空快照」会让后续对比假绿。
        from check_regression import CORPUS_ROOT
        print(f"❌ 语料 0/{len(CORPUS)} 可用（{CORPUS_ROOT}），拒绝录空快照。")
        print("   先设 RESUME_CORPUS_DIR 指向语料根目录。")
        return 2
    if a.record:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        print(f"已录 {len(cur)} 份事实快照 → {OUT}")
        return 0
    if not OUT.exists():
        sys.exit("没有快照：先在重构前跑 --record")
    base = {k: _canon(v) for k, v in json.loads(OUT.read_text(encoding="utf-8")).items()}
    cur = {k: _canon(v) for k, v in cur.items()}
    bad = []
    for name, rec in base.items():
        got = cur.get(name)
        if got != rec:
            if got is None:
                bad.append(f"{name}：当前代码没有这份语料的事实")
                continue
            for key in rec:
                if key == "lines":
                    b_ids = [x["id"] for x in rec["lines"]]
                    c_ids = [x["id"] for x in got["lines"]]
                    if b_ids != c_ids:
                        bad.append(f"{name}：行号序列变了（{len(b_ids)} → {len(c_ids)}）")
                    for b, c in zip(rec["lines"], got["lines"], strict=False):
                        if b != c:
                            diff = {k: (b[k], c[k]) for k in b if b[k] != c[k]}
                            bad.append(f"{name} {b['id']}：{diff}")
                elif rec[key] != got.get(key):
                    bad.append(f"{name}：{key} 变了 {rec[key]!r} → {got.get(key)!r}")
    for line in bad:
        print("  ✗", line)
    print("✅ 事实逐字段一致" if not bad else f"❌ {len(bad)} 处事实差异")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
