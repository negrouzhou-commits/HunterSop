#!/usr/bin/env python3
"""通用 match-scorer 批量派工清单生成器。

把指定 candidates/*.md 文件组装成 manifest.json + N 个 _match_batch{K}_list.md，
供 match-scorer sub-agent 接单（替代案件专用的 pd151_split_batches.py 和 pd151_postprocess.py）。

用法:
    # 全部：案件目录下所有带 res_id_encode 的 md
    python3 scripts/build_match_manifest.py --prefix 长河硅基 --batches 2 --out candidates/_lists

    # 指定 glob（灵活过滤）
    python3 scripts/build_match_manifest.py --glob 'candidates/2026-12-27_*.md' --prefix 长河硅基 --batches 2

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


def collect_entries(pattern: str, prefix: str) -> list[dict]:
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


def split_batches(entries: list[dict], n: int, prefix: str, out_dir: str, start: int = 1) -> list[str]:
    """均分 entries → n 个批次清单 md，返回文件路径列表。"""
    os.makedirs(out_dir, exist_ok=True)
    total = len(entries)
    base, rem = divmod(total, n)
    paths = []
    idx = 0
    for b in range(n):
        size = base + (1 if b < rem else 0)
        chunk = entries[idx: idx + size]
        idx += size
        batch_no = b + start
        path = os.path.join(out_dir, f'_{prefix}_batch{batch_no}_list.md')
        with open(path, 'w', encoding='utf-8') as w:
            w.write(f'# 批次 {batch_no}/{n}（{len(chunk)} 人）— {prefix}\n\n')
            w.write('格式：seq|姓名|当前公司|当前职位|候选人档案路径|res_id_encode\n\n')
            for e in chunk:
                w.write(f"{e['seq']}|{e['name']}|{e['company']}|{e['title']}|{e['out']}|{e['rid']}\n")
        paths.append(path)
        print(f'  批次 {batch_no}: {len(chunk)} 人 → {path}')
    return paths


def main() -> None:
    ap = argparse.ArgumentParser(description='通用 match-scorer 批量派工清单生成器')
    ap.add_argument('--glob', default='candidates/*.md',
                    help='md 文件 glob（默认 candidates/*.md）')
    ap.add_argument('--prefix', required=True,
                    help='案件前缀（如「长河硅基」），用于过滤来源路径和输出文件名')
    ap.add_argument('--batches', type=int, default=2,
                    help='拆分批次数（默认 2；建议每批 ≥10 人，rubric 一致性更好）')
    ap.add_argument('--out', default='candidates/_lists',
                    help='输出目录（默认 candidates/_lists）')
    ap.add_argument('--start', type=int, default=1,
                    help='批次起始编号（默认 1；滚动追加时设为 max(已有批次)+1）')
    args = ap.parse_args()

    # 确保在项目根目录运行
    os.chdir(BASE_DIR)

    entries = collect_entries(args.glob, args.prefix)
    if not entries:
        print(f'未找到匹配的候选人档案（prefix={args.prefix!r}, glob={args.glob!r}）', file=sys.stderr)
        sys.exit(1)

    print(f'收录 {len(entries)} 人 → 拆成 {args.batches} 批')

    # 写 manifest.json
    os.makedirs(args.out, exist_ok=True)
    manifest_path = os.path.join(args.out, f'{args.prefix}_manifest.json')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    print(f'manifest → {manifest_path}')

    # 写批次清单
    split_batches(entries, args.batches, args.prefix, args.out, args.start)

    # 打印接单 prompt 模板（直接复制给 agent）
    print()
    print('=' * 60)
    print('▼ 以下可直接作为 sub-agent 接单 prompt（每批各发一条）')
    print('=' * 60)
    for b in range(args.batches):
        batch_no = b + args.start
        list_path = os.path.join(args.out, f'_{args.prefix}_batch{batch_no}_list.md')
        print(f"""
── 批次 {batch_no} ──
你是 match-scorer sub-agent。读以下文件后**按照 match-scorer SKILL.md 的流程（Step 0–5）**逐人输出候选池条目：
1. `skills/match-scorer/SKILL.md` — 完整流程
2. `skills/match-scorer/references/matching-rubric.md` — rubric v3.0
3. `skills/match-scorer/references/entry-format-sample-v3.md` — 输出格式样例
4. 案件档案 `案件/案件档案_{args.prefix}_*.md` — §1 客户与岗位 + §2 岗位卡（能力权重/红绿线）
5. 批次清单 `{list_path}` — 本批 N 人的档案路径（逐行读对应 md）

产出写入 `candidates/_lists/_{args.prefix}_match_part{batch_no}.md`（### Cxx — 姓名格式）。
完成后跑 `python3 skills/match-scorer/scripts/match_gate_check.py candidates/_lists/_{args.prefix}_match_part{batch_no}.md`，有 FAIL 先修再报告完成。
""")


if __name__ == '__main__':
    main()
