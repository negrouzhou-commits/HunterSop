#!/usr/bin/env python3
"""通用 match-scorer 批量派工清单生成器。

把指定 candidates/*.md 文件组装成 manifest.json + N 个 _match_batch{K}_list.md，
供 match-scorer sub-agent 接单（替代案件专用的 pd151_split_batches.py 和 pd151_postprocess.py）。

用法:
    # 全部：案件目录下所有带 res_id_encode 的 md
    python3 scripts/build_match_manifest.py --prefix 长河硅基 --batches 2 --out candidates/_lists

    # 指定 glob（灵活过滤）
    python3 scripts/build_match_manifest.py --glob 'candidates/2026-12-27_*.md' --prefix 长河硅基 --batches 2

    # 2027-01-02 增：自动批次数（每批 ≥10 纪律下最大化并行）+ 已评剔除 + Cxx 编号衔接
    python3 scripts/build_match_manifest.py --glob 'candidates/法务A_*.md' --prefix 法务A \
        --per-batch 10 --start 2 --skip-done 'candidates/_lists/_法务A_match_part1.md'

输出:
    candidates/_lists/<prefix>_manifest.json         — manifest（seq/rid/name/company/title/out）
    candidates/_lists/_<prefix>_batch1_list.md        — 批次 1 接单须知（供 sub-agent 读）
    candidates/_lists/_<prefix>_batch2_list.md        — 批次 2 …

接单须知格式（每行）:
    <seq>|<name>|<company>|<title>|<md_path>|<rid>
"""
import argparse
import glob as _glob
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _field(text: str, key: str) -> str:
    m = re.search(rf'^{key}: (.+)$', text, re.M)
    return m.group(1).strip() if m else ''


def _extract_seq(source_path: str) -> str:
    """从来源路径（txt/raw 文件名）提取 A序号。"""
    m = re.search(r'[_-]A(\d+)[-_.]', source_path)
    if m:
        return f"A{m.group(1).zfill(2)}"
    # 也试从 md 文件名本身提取（如 2026-12-25_162527-A01-范-…）
    m2 = re.search(r'-A(\d+)-', source_path)
    if m2:
        return f"A{m2.group(1).zfill(2)}"
    return ''


def _rids_from_done(parts: list[str]) -> set[str]:
    """从已有 match part md 提取已评 rid（20+ 位字母数字串），供 --skip-done 剔除。"""
    done = set()
    for pat in parts:
        for p in _glob.glob(pat):
            try:
                text = open(p, encoding='utf-8').read()
            except OSError:
                continue
            done |= set(re.findall(r'[0-9A-Za-z]{20,}', text))
    return done


def collect_entries(pattern: str, prefix: str, skip_rids=None) -> list[dict]:
    """扫描 md 文件，提取 manifest 条目。只收录含 res_id_encode 的文件（即本案产出）。"""
    entries = []
    for md in sorted(_glob.glob(pattern)):
        try:
            head = open(md, encoding='utf-8').read(1500)
        except OSError:
            continue
        rid = _field(head, 'res_id_encode')
        if not rid:
            continue  # 旧文件无 res_id_encode，跳过
        if skip_rids and rid in skip_rids:
            continue  # --skip-done：已评条目剔除（2027-01-02 法务案踩坑：--start 不排已评，重复派单）
        # 过滤：前缀匹配（来源路径含 prefix）
        source = _field(head, '来源')
        base = os.path.basename(md)
        # 允许：来源路径含 prefix，或 md 文件名含 prefix（postprocess 重命名后）
        if prefix and prefix not in source and prefix not in base:
            continue
        seq = _extract_seq(source) or _extract_seq(base)
        name = _field(head, '姓名')
        company = _field(head, '当前公司')
        title = _field(head, '当前职位')
        # raw 路径从来源推断（txt 路径 → raw 路径）
        raw = ''
        m = re.search(r'(_raw[^。\s]+\.json)', source)
        if m:
            raw = m.group(1)
        entries.append(dict(seq=seq, rid=rid, name=name, company=company,
                            title=title, out=os.path.relpath(md, BASE_DIR), raw=raw))
    # 按 seq 排序（A01, A02, …）
    entries.sort(key=lambda e: (int(re.sub(r'\D', '', e['seq']) or '0'), e['seq']))
    return entries


def split_batches(entries: list[dict], n: int, prefix: str, out_dir: str, start: int = 1, c_start: int = 1) -> list[str]:
    """均分 entries → n 个批次清单 md，返回文件路径列表。c_start=本批清单首条的 Cxx 编号（滚动追加防撞号）。"""
    os.makedirs(out_dir, exist_ok=True)
    total = len(entries)
    base, rem = divmod(total, n)
    paths = []
    idx = 0
    c = c_start
    for b in range(n):
        size = base + (1 if b < rem else 0)
        chunk = entries[idx: idx + size]
        idx += size
        batch_no = b + start
        c_end = c + len(chunk) - 1
        path = os.path.join(out_dir, f'_{prefix}_batch{batch_no}_list.md')
        with open(path, 'w', encoding='utf-8') as w:
            w.write(f'# 批次 {batch_no}/{n}（{len(chunk)} 人，条目 C{c:02d}–C{c_end:02d}）— {prefix}\n\n')
            w.write('格式：seq|姓名|当前公司|当前职位|候选人档案路径|res_id_encode\n\n')
            for e in chunk:
                w.write(f"{e['seq']}|{e['name']}|{e['company']}|{e['title']}|{e['out']}|{e['rid']}\n")
        paths.append(path)
        print(f'  批次 {batch_no}: {len(chunk)} 人（C{c:02d}–C{c_end:02d}）→ {path}')
        c = c_end + 1
    return paths


def main() -> None:
    ap = argparse.ArgumentParser(description='通用 match-scorer 批量派工清单生成器')
    ap.add_argument('--glob', default='candidates/*.md',
                    help='md 文件 glob（默认 candidates/*.md）')
    ap.add_argument('--prefix', required=True,
                    help='案件前缀（如「长河硅基」），用于过滤来源路径和输出文件名')
    ap.add_argument('--batches', type=int, default=None,
                    help='拆分批次数（与 --per-batch 二选一；建议每批 ≥10 人，rubric 一致性更好）')
    ap.add_argument('--per-batch', type=int, default=None, metavar='N',
                    help='2027-01-02 增：每批人数下限，自动算最大批次数 n=total//N（如 --per-batch 10 → 80 人拆 8 批，8 sub-agent 并行；尾批不足 N 时 n-1 保证均分后每批 ≥N）')
    ap.add_argument('--skip-done', nargs='*', default=[],
                    help='2027-01-02 增：已有 match part md（可 glob），其内 rid 自动剔除，防重复派单')
    ap.add_argument('--c-start', type=int, default=None, metavar='N',
                    help='2027-01-02 增：条目 Cxx 起始编号（滚动追加时防撞号；缺省=已评人数+1，需 --skip-done）')
    ap.add_argument('--out', default='candidates/_lists',
                    help='输出目录（默认 candidates/_lists）')
    ap.add_argument('--start', type=int, default=1,
                    help='批次起始编号（默认 1；滚动追加时设为 max(已有批次)+1）')
    args = ap.parse_args()

    if args.batches and args.per_batch:
        print('--batches 与 --per-batch 二选一', file=sys.stderr)
        sys.exit(2)

    # 确保在项目根目录运行
    os.chdir(BASE_DIR)

    skip_rids = _rids_from_done(args.skip_done) if args.skip_done else None
    entries = collect_entries(args.glob, args.prefix, skip_rids)
    if not entries:
        print(f'未找到匹配的候选人档案（prefix={args.prefix!r}, glob={args.glob!r}）', file=sys.stderr)
        sys.exit(1)

    n_batches = args.batches
    if args.per_batch:
        n_batches = max(1, len(entries) // args.per_batch)
        if args.batches and n_batches != args.batches:
            print(f'--per-batch 覆盖 --batches：{len(entries)} 人 → {n_batches} 批', file=sys.stderr)

    # Cxx 起始编号：显式 > 自动（已评数+1）
    c_start = args.c_start
    if c_start is None:
        c_start = (len(skip_rids) + 1) if skip_rids else 1

    print(f'收录 {len(entries)} 人 → 拆成 {n_batches} 批（条目 C{c_start:02d} 起）' if not skip_rids
          else f'收录 {len(entries)} 人（已评剔除 {len(skip_rids) if skip_rids else 0}）→ 拆成 {n_batches} 批（条目 C{c_start:02d} 起）')

    # 写 manifest.json
    os.makedirs(args.out, exist_ok=True)
    manifest_path = os.path.join(args.out, f'{args.prefix}_manifest.json')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    print(f'manifest → {manifest_path}')

    # 写批次清单
    split_batches(entries, n_batches, args.prefix, args.out, args.start, c_start)

    # 打印接单 prompt 模板（直接复制给 agent）
    print()
    print('=' * 60)
    print('▼ 以下可直接作为 sub-agent 接单 prompt（每批各发一条）')
    print('=' * 60)
    c = c_start
    for b in range(n_batches):
        batch_no = b + args.start
        list_path = os.path.join(args.out, f'_{args.prefix}_batch{batch_no}_list.md')
        size = len(entries) // n_batches + (1 if b < len(entries) % n_batches else 0)
        c_end = c + size - 1
        print(f"""
── 批次 {batch_no} ──
你是 match-scorer sub-agent。读以下文件后**按照 match-scorer SKILL.md 的流程（Step 0–5）**逐人输出候选池条目：
1. `skills/match-scorer/SKILL.md` — 完整流程
2. `skills/match-scorer/references/matching-rubric.md` — rubric v3.0
3. `skills/match-scorer/references/entry-format-sample-v3.md` — 输出格式样例
4. 案件档案 `案件/案件档案_{args.prefix}_*.md` — §1 客户与岗位 + §2 岗位卡（能力权重/红绿线）。⚠️ 若此路径不存在，手动替换为真实案卷路径（prefix 未必等于案卷名——2027-01-02 法务案踩坑）。
5. 批次清单 `{list_path}` — 本批 {size} 人的档案路径（逐行读对应 md）

**编号：本批条目从 C{c:02d} 起编**（C{c:02d}–C{c_end:02d}，勿与其他批次撞号）。
产出写入 `candidates/_lists/_{args.prefix}_match_part{batch_no}.md`（### Cxx — 姓名格式）。
完成后跑 `python3 skills/match-scorer/scripts/match_gate_check.py candidates/_lists/_{args.prefix}_match_part{batch_no}.md`，有 FAIL 先修再报告完成。
""")
        c = c_end + 1


if __name__ == '__main__':
    main()
