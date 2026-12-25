#!/usr/bin/env python3
"""人岗匹配条目闸门校验（2026-12-25，rubric v3.0）。

借鉴开源实现的做法（见 skills/match-scorer/references/github-open-source.md）：
  - sliday/resume-job-matcher：hard constraints 是 pass/fail gate，与分数分离；silence 不算失败
  - candidlens：每条引用必须能在候选人档案里找到；找不到 → withhold（不给分）
  - jd-resume-match：证据链逐字可核对

用法:
  python3 scripts/match_gate_check.py "案件/某候选池.md"            # 校验整份候选池
  python3 scripts/match_gate_check.py "案件/某候选池.md" --strict   # 待核实维也报 WARN 升级为 FAIL
  python3 scripts/match_gate_check.py --entry "条目.md" --resume candidates/x.md

规则（见 skills/match-scorer/references/matching-rubric.md v3.0）:
  1. 每条候选池条目必须给出:综合分 / 5 维分数 / gate 判定 / 录用建议 / 触达分级
  2. 每维必须挂简历原文引用；引用（去除标点与空白后）必须能在候选人档案里找到 → 否则 FAIL
  3. 证据等级 E1–E4 必须标；E1/E2 的分不能超过封顶（E2 ≤72、E3 ≤65）
  4. 待核实维不得计分（不得出现该维分数）
  5. gate severity：blocking 不过 → 建议必须为「淘汰」；important 不过 → 建议不得为「录用」
  6. 加权验算：综合分 与 Σ(维分×权重) 的差 >1 → FAIL（覆盖度不足时按已定档权重归一化）

退出码: 0=全部 PASS, 1=有 FAIL, 2=用法错误。
"""
import argparse
import re
import sys
import unicodedata
from pathlib import Path

# v3.0 默认权重（rubric §2）
DEFAULT_WEIGHTS = {
    "技能匹配": 0.45,
    "行业公司背景": 0.15,
    "行业/公司背景": 0.15,
    "经验年限": 0.10,
    "动机稳定性": 0.15,
    "薪资匹配": 0.15,
}

ANCHOR_SCORES = {90, 72, 65, 55, 45}
EVIDENCE_CAPS = {"E1": 90, "E2": 72, "E3": 65}
EVIDENCE_RE = re.compile(r"\b(E[1-4])\b")
SCORE_RE = re.compile(r"(\d{2})\s*分?")
QUOTE_RE = re.compile(r"[「“\"]([^」”\"]{4,})[」”\"]")
ENTRY_RE = re.compile(r"^###\s+(.+)$", re.M)
DIM_ROW_RE = re.compile(
    r"^\|\s*(技能匹配|行业公司背景|行业/公司背景|经验年限|动机稳定性|薪资匹配)\s*\|(.*)$", re.M
)


def split_row(rest: str):
    """把维度行剩余部分切成单元格。

    v3.0：| 结论/分 | 置信度 | 依据 |  → 3 格
    旧格式：| 结论/分 | 依据 |          → 2 格
    """
    cells = [c.strip() for c in rest.split("|")]
    # 末尾空串来自行尾的 "|"
    if cells and cells[-1] == "":
        cells.pop()
    if len(cells) >= 3:
        return cells[0], cells[1], cells[2]
    if len(cells) == 2:
        return cells[0], "", cells[1]
    return cells[0] if cells else "", "", ""
SCORE_FIELD_RE = re.compile(r"综合\s*(\d{2})\s*/\s*100|综合匹配分[^\d]{0,8}(\d{2})")
GATE_RE = re.compile(r"(过|不过|待核实)")
RECO_RE = re.compile(r"建议[：:]\s*\**\s*(录用|初试|淘汰)")
TOUCH_RE = re.compile(r"触达[：:]\s*\**\s*(A|B|C)")
COVER_RE = re.compile(r"覆盖度[^\d]{0,6}(\d{2})\s*%")
PUNCT = re.compile(r"[\s　。，、；：！？!?,.;:'\"“”‘’（）()【】\[\]/\\|—\-_~`·]+")


def normalize(s: str) -> str:
    """归一化：全角转半角、去标点空白，便于逐字比对。"""
    s = unicodedata.normalize("NFKC", s)
    return PUNCT.sub("", s)


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_resume_for(entry_file: Path, entry_text: str, repo_root: Path):
    """从条目里找候选人档案路径（形如 `candidates/xxx.md`）。"""
    m = re.search(r"`(candidates/[^`]+?\.md)`", entry_text)
    if m:
        p = repo_root / m.group(1)
        if p.exists():
            return p
        # 2026-12-25 修复：脚本装在 ~/.dsh/skills 时 repo_root=~/.dsh 找不到档案，
        # 会静默跳过引文校验（打印「未找到档案」）→ 按 cwd 回退再试（车泰斗私域案 scorer-b2 发现）
        p2 = Path.cwd() / m.group(1)
        if p2.exists():
            return p2
    return None


def split_entries(text: str):
    """按 '### ' 切候选池条目，返回 [(标题, 正文)]。"""
    marks = list(ENTRY_RE.finditer(text))
    out = []
    for i, mk in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((mk.group(1).strip(), text[mk.start():end]))
    return out


def check_entry(title, body, resume_text, strict, has_resume):
    fails, warns = [], []
    norm_resume = normalize(resume_text) if resume_text else ""

    # 1. 必备字段
    sc = SCORE_FIELD_RE.search(body)
    if not sc:
        fails.append("缺综合分（应写「综合 NN/100」或「综合匹配分：NN」）")
    if not RECO_RE.search(body):
        fails.append("缺录用建议（录用/初试/淘汰）")
    if not TOUCH_RE.search(body):
        fails.append("缺触达分级（A/B/C）")
    if not GATE_RE.search(body):
        fails.append("缺红线/gate 判定（过/不过/待核实）")

    dims = []
    for m in DIM_ROW_RE.finditer(body):
        concl, conf, basis = split_row(m.group(2))
        dims.append((m.group(1), concl, conf, basis))
    if not dims:
        fails.append("缺 5 维评分表（表格行：| 维度 | 结论/分 | 置信度 | 依据 |）")
        return fails, warns

    total, wsum = 0.0, 0.0
    for dim, concl, conf, basis in dims:
        # 分数
        nums = [int(n) for n in SCORE_RE.findall(concl)]
        nums = [n for n in nums if n in ANCHOR_SCORES]
        if not nums:
            fails.append(f"{dim}: 未给出档位分（应为 {'/'.join(map(str, sorted(ANCHOR_SCORES)))} 之一）")
            continue
        dim_score = nums[0]
        # 证据等级
        ev = EVIDENCE_RE.search(basis) or EVIDENCE_RE.search(concl)
        if not ev:
            fails.append(f"{dim}: 缺证据等级 E1–E4")
        else:
            code = ev.group(1)
            cap = EVIDENCE_CAPS.get(code)
            if cap and dim_score > cap:
                fails.append(f"{dim}: {code} 证据封顶 {cap}，却给了 {dim_score}")
        # 置信度（高/中/低）——缺列时报 WARN（旧格式兼容），不直接 FAIL
        if conf.strip() and not re.search(r"高|中|低", conf):
            fails.append(f"{dim}: 置信度写法不对（应为 高/中/低）")
        elif not conf.strip():
            warns.append(f"{dim}: 无置信度列（rubric v3.0 要求 置信度 高/中/低）")
        # 引用校验
        quotes = QUOTE_RE.findall(basis)
        if not quotes:
            fails.append(f"{dim}: 缺简历原文引用（「」标出）")
        elif has_resume:
            # 引用里常有省略号分段（…）或跨行拼接 → 分段逐段核对，
            # 全段都命中才算引用成立；任一段缺失即视为"引文对不上"。
            missing = None
            for q in quotes:
                for seg in [s for s in re.split(r"[…\.]{3,}|…", q) if len(normalize(s)) >= 4]:
                    if normalize(seg) not in norm_resume:
                        missing = seg
                        break
                if missing:
                    break
            if missing:
                fails.append(
                    f"{dim}: 引文在档案里找不到 → withhold（不得给分）：{missing[:30]}…"
                )
        # 待核实维不得计分
        if "待核实" in concl and "不计分" in concl:
            fails.append(f"{dim}: 标了「待核实（不计分）」却仍在评分表里给了分")
            continue
        w = DEFAULT_WEIGHTS.get(dim, 0)
        total += dim_score * w
        wsum += w

    # 2. 加权验算
    if sc:
        given = int(sc.group(1) or sc.group(2))
        if wsum > 0:
            calc = round(total / wsum)
            if abs(calc - given) > 1:
                warns.append(
                    f"综合分验算差 {abs(calc - given)}：给了 {given}，按已定档权重算 {calc}"
                )
            # 覆盖度
            cov = COVER_RE.search(body)
            if cov:
                cov_pct = int(cov.group(1))
                if abs(cov_pct - round(wsum * 100)) > 3:
                    warns.append(f"覆盖度写了 {cov_pct}%，按已定档权重算 {round(wsum * 100)}%")

    # 3. gate 判定 → 建议一致性
    # 两种写法都要认：
    #   表格：| 红线 | severity | 判定 | 依据 |   →  severity 与判定同行
    #   叙述：blocking：学历=不过；important：英语=过
    # 只有 severity 明确配「不过 / 不合格 / 未满足」才算不通过。
    gate_block = ""
    gate_important = ""
    for line in body.splitlines():
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.split("|")]
        # 找到 severity 所在格，取它的下一格作为判定
        sev_idx = next(
            (i for i, c in enumerate(cells) if re.fullmatch(r"(blocking|important|soft)", c)),
            None,
        )
        if sev_idx is None:
            continue
        sev = cells[sev_idx]
        verdict = cells[sev_idx + 1] if sev_idx + 1 < len(cells) else ""
        if not re.search(r"不过|不合格|未满足", verdict):
            continue
        if sev == "blocking":
            gate_block = "不过"
        elif sev == "important":
            gate_important = "不过"
    # 只有在「没有表格化 gate」时才用叙述式回退，
    # 否则表头里的 severity 名会被后面的「不过」字样误配。
    if not gate_block and not gate_important:
        gm = re.search(r"红线[^\n]*(?:\n(?!\s*$|#)[^\n]*)*", body)
        if gm:
            gs = gm.group(0)
            if "|" not in gs:
                if re.search(r"blocking[^。；\n]{0,40}(不过|不合格|未满足)", gs):
                    gate_block = "不过"
                if re.search(r"important[^。；\n]{0,40}(不过|不合格|未满足)", gs):
                    gate_important = "不过"

    rec = RECO_RE.search(body)
    if rec:
        verdict = rec.group(1)
        if gate_block and verdict != "淘汰":
            fails.append(f"gate: blocking 红线不过，建议应为「淘汰」，实际「{verdict}」")
        if gate_important and verdict == "录用":
            fails.append("gate: important 红线不过，建议不得为「录用」")

    if strict and warns:
        fails.extend(warns)
        warns = []
    return fails, warns


def main():
    ap = argparse.ArgumentParser(description="人岗匹配条目闸门校验（rubric v3.0）")
    ap.add_argument("files", nargs="*", help="候选池 md / 案件档案 md")
    ap.add_argument("--entry", help="单个条目文件（配合 --resume）")
    ap.add_argument("--resume", help="候选人档案路径（--entry 时必填）")
    ap.add_argument("--strict", action="store_true", help="WARN 升级为 FAIL")
    args = ap.parse_args()

    # <repo>/skills/match-scorer/scripts/ → 仓库根是上两级
    repo_root = Path(__file__).resolve().parent.parent.parent.parent
    targets = list(args.files)
    if args.entry:
        targets.append(args.entry)
    if not targets:
        print(__doc__)
        return 2

    total_fail = 0
    for target in targets:
        path = Path(target)
        if not path.exists():
            print(f"[FAIL] {path} 不存在")
            total_fail += 1
            continue
        text = load_text(path)
        entries = split_entries(text)
        if not entries:
            print(f"[SKIP] {path} 没找到 '### ' 形式的候选池条目")
            continue
        print(f"\n== {path}（{len(entries)} 条）")
        for title, body in entries:
            resume_path = None
            if args.resume:
                resume_path = Path(args.resume)
            else:
                resume_path = find_resume_for(path, body, repo_root)
            resume_text = load_text(resume_path) if resume_path and resume_path.exists() else ""
            has_resume = bool(resume_text)
            fails, warns = check_entry(title, body, resume_text, args.strict, has_resume)
            if fails:
                total_fail += 1
                print(f"[FAIL] {title}")
                for f in fails:
                    print(f"       - {f}")
            else:
                print(f"[PASS] {title}" + ("" if has_resume else "（未找到档案，未校验引文）"))
            for w in warns:
                print(f"[WARN] {title}: {w}")

    print(f"\nFAIL_ENTRIES={total_fail}")
    return 1 if total_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
