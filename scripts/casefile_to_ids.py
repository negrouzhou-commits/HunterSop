#!/usr/bin/env python3
"""从案件档案粗筛表直接产 ids 文件（2026-12-30 A24 案根治：消灭手拼环节）。

背景：A24 案根因不是「忘了规则」，是 gen 的产物（按底稿顺序编号、4 段格式）
与消费端需要的格式（A 组接续编号、3 段）对不上，人工对齐成本高于手拼 → 手拼。
真源头其实是案件档案 §3 粗筛表——粗筛结论（谁进 A 组、序号几号）在那里，
res_id 也在那里（粗筛时写回的）。本脚本把「档案表 → ids 文件」这一步机器化，
让机器直拷的覆盖面从「gen 全量抽取」扩到「按粗筛结果精确抽取」。

用法：
  python3 scripts/casefile_to_ids.py 案件/案件档案_X_Y_日期.md [--out <ids文件>] [--check]

行为：
  默认：抽 §3 粗筛表 A 组行（| A## | 姓名 | 岁 | 侧写 | res_id | 优先 |），
        产出 <案件简称>_粗筛A组_ids.txt 到 candidates/_lists/（或 --out 指定路径）
  --check：不写文件，只校验现有 ids 文件与档案表逐字一致（防漂移）
退出码：0 一致/已产出；1 有不一致
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROW_RE = re.compile(
    r"^\|\s*A(\d+)\s*\|\s*([^|]+?)\s*\|\s*\d+\s*\|\s*([^|]*?)\s*\|\s*([0-9A-Za-z]{20,})\s*\|",
    re.M,
)


def extract(case_file: Path) -> list[tuple[str, str, str]]:
    """返回 [(seq, rid, desc)]，desc=姓名·公司缩写（取侧写首段前 20 字）。"""
    src = case_file.read_text(encoding="utf-8")
    rows = []
    for m in ROW_RE.finditer(src):
        seq, name, profile, rid = m.group(1), m.group(2), m.group(3), m.group(4)
        # desc 取侧写第一段截断，去 | 残留
        desc = (profile or name).strip().split("；")[0][:24] or name
        rows.append((seq, rid, desc.replace("|", "/")))
    # seq 去重保序
    seen, out = set(), []
    for seq, rid, desc in rows:
        if seq not in seen:
            out.append((seq, rid, desc))
            seen.add(seq)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("case_file")
    ap.add_argument("--out", default=None)
    ap.add_argument("--check", action="store_true", help="只校验现有 ids 与档案一致，不写")
    a = ap.parse_args()

    cf = Path(a.case_file)
    if not cf.exists():
        print(f"案件档案不存在: {cf}", file=sys.stderr)
        return 2
    rows = extract(cf)
    if not rows:
        print("档案里没抽到粗筛 A 组行（表格式变了？检查 ROW_RE）", file=sys.stderr)
        return 2

    out_path = Path(a.out) if a.out else (
        REPO / "candidates/_lists" / f"{cf.stem.replace('案件档案_', '')}_粗筛A组_ids.txt"
    )

    if a.check:
        if not out_path.exists():
            print(f"ids 文件不存在: {out_path}", file=sys.stderr)
            return 1
        have = {}
        for ln in out_path.read_text(encoding="utf-8").splitlines():
            p = ln.split("|")
            if len(p) >= 2 and p[1].strip().isdigit():
                have[p[1].strip()] = p[0].strip()
        bad = [(s, r) for s, r, _ in rows if have.get(s) != r]
        if bad:
            print(f"不一致 {len(bad)} 条（档案为真相源）:")
            for s, r in bad:
                print(f"  A{s}: 档案={r} ids={have.get(s, '缺失')}")
            return 1
        print(f"OK：{len(rows)} 条与档案逐字一致")
        return 0

    lines = [f"{rid}|{seq}|{desc}" for seq, rid, desc in rows]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"已产出 {out_path.name}（{len(lines)} 条，源头=案件档案粗筛表，零手拼）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
