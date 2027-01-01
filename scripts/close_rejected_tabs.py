#!/usr/bin/env python3
"""评分后清场：候选池里「淘汰」档的简历标签页自动关闭（2027-01-01 用户方案固化）。

标签生命周期规则（与单发 resume keep_open、批量脚本默认保留配套）：
- 录用 / 初试 / 暂缓 / 备选 → 标签保留（Chrome 标签页 = 人工触达工作台）
- 淘汰 → closetab（评分结论出来后清场；closetab 纯本地 CDP 操作，零平台访问零配额）

用法:
    python3 scripts/close_rejected_tabs.py <候选池.md> [--dry]
    --dry 只打印将关闭的清单，不执行
退出码: 0 = 正常（含无可关）；1 = 文件不存在。
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RID_RE = re.compile(r"res_id_encode[\"':=\s`]*([0-9A-Za-z]{20,})")
REJECT_WORDS = ("淘汰",)
KEEP_HINTS = ("初试", "录用", "暂缓", "备选", "挂起")  # 条目级判定以「建议」行为准


def find_hlc() -> str:
    for c in ("./hunter-cli/bin/hlc", str(REPO / "hunter-cli/bin/hlc")):
        if Path(c).exists():
            return c
    return "hlc"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pool")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    p = Path(a.pool)
    if not p.is_absolute():
        p = REPO / p
    if not p.is_file():
        print(f"候选池不存在: {p}", file=sys.stderr)
        return 1

    text = p.read_text(encoding="utf-8")
    # 按 ### 条目切块；块内判定：含「建议…淘汰」且不含其他保留档词 → 关
    blocks = re.split(r"\n(?=### )", text)
    to_close: list[str] = []
    for b in blocks:
        if not b.startswith("### "):
            continue
        m_suggest = re.search(r"(?:录用建议|建议)[：:]\s*([^\n|]+)", b)
        if not m_suggest:
            continue
        verdict = m_suggest.group(1)
        if any(w in verdict for w in REJECT_WORDS) and not any(w in verdict for w in ("初试", "录用")):
            for m in RID_RE.finditer(b):
                if m.group(1) not in to_close:
                    to_close.append(m.group(1))

    if not to_close:
        print("无淘汰档条目，无需清场")
        return 0

    print(f"淘汰档 {len(to_close)} 人，关闭标签：")
    for rid in to_close:
        print(f"  {rid}")
    if a.dry:
        print("（--dry：未执行）")
        return 0
    r = subprocess.run([find_hlc(), "closetab", *to_close], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
