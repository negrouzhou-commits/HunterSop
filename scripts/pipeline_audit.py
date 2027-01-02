#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""滚动批次流水线收口工具：rid 圈定简历 md / 前缀副本 / 四数对账 / 分位数检查。

2027-01-02 法务案收口手写逻辑的沉淀。四数对账防静默丢人（GLM-5.4 评审指出的硬缺口）；
分位数检查防跨批 rubric 漂移（各批「录用档」占比差 >2 倍即告警）。

用法（法务案示例）:
    # ① 圈定本案简历 md（防同日他案污染）+ 前缀副本
    python3 scripts/pipeline_audit.py circle --ids candidates/_lists/<ids>.txt \
        [--extra-rid 6ede976b7eY...] --prefix 法务A [--copy]

    # ② 四数对账（ids = raw 有效 = 结构化 md = 候选池条目）
    python3 scripts/pipeline_audit.py audit --ids candidates/_lists/<ids>.txt \
        --raw-glob 'candidates/_raw/<日期>_<前缀>_A*.json' --prefix 法务A \
        --pool candidates/_lists/_<前缀>_候选池.md [--extra-rid ...]

    # ③ 分位数检查（各 part 的录用/初试占比）
    python3 scripts/pipeline_audit.py quantile --parts 'candidates/_lists/_<前缀>_match_part*.md'
"""
import argparse
import glob as _glob
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RID_RE = re.compile(r'[0-9A-Za-z]{20,}')


def _ids_from_file(paths, extra):
    rids = set(extra or [])
    for p in paths:
        with open(p, encoding='utf-8') as f:
            for line in f:
                m = re.match(r'([0-9A-Za-z]{20,})', line.strip())
                if m:
                    rids.add(m.group(1))
    return rids


def cmd_circle(args):
    rids = _ids_from_file(args.ids, args.extra_rid)
    hits = []
    for p in sorted(_glob.glob('candidates/*.md')):
        base = os.path.basename(p)
        if base.startswith(args.prefix + '_'):
            continue
        try:
            head = open(p, encoding='utf-8', errors='ignore').read(600)
        except OSError:
            continue
        if any(r in head for r in rids):
            hits.append(p)
            if args.copy:
                dst = f'candidates/{args.prefix}_{base}'
                if not os.path.exists(dst):
                    import shutil
                    shutil.copy2(p, dst)
    copies = len(_glob.glob(f'candidates/{args.prefix}_*.md'))
    print(f'本案 rid {len(rids)}，圈定简历 md {len(hits)} 份'
          f'{"，已复制前缀副本" if args.copy else ""}（前缀副本现存 {copies}）')
    for h in hits[:args.show]:
        print(' ', os.path.basename(h))
    if len(hits) > args.show:
        print(f'  …（另 {len(hits) - args.show} 份略）')


def cmd_audit(args):
    rids = _ids_from_file(args.ids, args.extra_rid)
    # raw 有效数（可解析 + 三校验轻量版）
    raw_ok = set()
    for p in _glob.glob(args.raw_glob):
        try:
            d = json.load(open(p, encoding='utf-8'))
            text = d.get('text') or d.get('content') or ''
            url = d.get('url') or d.get('detail_url') or ''
            if len(text) > 500 and 'account/login' not in url:
                m = RID_RE.search(os.path.basename(p))
                # raw 文件名无 rid，按 rid 从 json 内容回找
                rid = d.get('res_id_encode') or (RID_RE.search(url).group(0) if RID_RE.search(url) else None)
                if rid:
                    raw_ok.add(rid)
        except Exception:
            pass
    # 结构化 md（前缀副本即本案圈定）
    md_rids = set()
    for p in _glob.glob(f'candidates/{args.prefix}_*.md'):
        head = open(p, encoding='utf-8', errors='ignore').read(600)
        m = re.search(r'res_id_encode[\"\'：:\s]+([0-9A-Za-z]{20,})', head)
        if m:
            md_rids.add(m.group(1))
    # 候选池条目
    pool_rids = set()
    if args.pool and os.path.exists(args.pool):
        text = open(args.pool, encoding='utf-8', errors='ignore').read()
        pool_rids = set(RID_RE.findall(text)) & (rids | raw_ok | md_rids)
    rows = [('ids 总数（含他案复用）', len(rids)),
            ('raw 三校验有效（本案抓取）', len(raw_ok)),
            ('结构化 md（前缀副本）', len(md_rids)),
            ('候选池条目（含 rid）', len(pool_rids))]
    n_extra = len(args.extra_rid)
    # 合法差异：ids - raw = 复用者数（其简历在他案 raw，本案 md/池仍应计入）
    ok = (len(rids) == len(md_rids) == len(pool_rids)) and (len(rids) - len(raw_ok) == n_extra)
    for name, n in rows:
        print(f'  {name}: {n}')
    print('对账：' + ('✅ 相等（raw 差值 = 复用者数）' if ok else '❌ 不等——查缺口（part 截断/漏派/convert 漏轮/粗筛重复 rid）'))
    if not ok:
        if rids - raw_ok - set(args.extra_rid):
            print(f'  ids 有 raw 无（非复用者）: {len(rids - raw_ok - set(args.extra_rid))}')
        if raw_ok - md_rids:
            print(f'  raw 有 md 无（convert/结构化漏轮）: {len(raw_ok - md_rids)}')
        if md_rids - pool_rids:
            print(f'  md 有池无（part 截断/漏派）: {len(md_rids - pool_rids)}')
        sys.exit(1)


def cmd_quantile(args):
    parts = []
    for pat in args.parts:
        parts += sorted(_glob.glob(pat))
    stats = []
    for p in parts:
        text = open(p, encoding='utf-8', errors='ignore').read()
        entries = re.findall(r'^### (C\d+)', text, re.M)
        offer = len(re.findall(r'录用建议[：:]*\s*录用', text))
        trial = len(re.findall(r'录用建议[：:]*\s*初试', text))
        total = len(entries) or (offer + trial + len(re.findall(r'录用建议[：:]*\s*淘汰', text)))
        stats.append((os.path.basename(p), total, offer, trial))
    rates = []
    for name, total, offer, trial in stats:
        r = (offer + trial) / total * 100 if total else 0
        rates.append(r)
        print(f'  {name}: {total} 条，录用 {offer} + 初试 {trial} = 存活率 {r:.0f}%')
    if len(rates) >= 2:
        hi, lo = max(rates), min(rates)
        flag = '⚠️ 超 2 倍——人工复评边界卡' if hi > 2 * lo else '✅ 批间一致'
        print(f'存活率极差：{lo:.0f}% ~ {hi:.0f}%（{hi/lo:.1f}x）{flag}')
        if hi > 2 * lo:
            sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description='流水线收口：rid 圈定/前缀副本/四数对账/分位数检查')
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('circle', help='圈定本案简历 md（防同日他案污染）')
    c.add_argument('--ids', nargs='+', required=True)
    c.add_argument('--extra-rid', nargs='*', default=[], help='追加 rid（如他案复用者）')
    c.add_argument('--prefix', required=True)
    c.add_argument('--copy', action='store_true', help='同时复制前缀副本')
    c.add_argument('--show', type=int, default=10)
    a = sub.add_parser('audit', help='四数对账')
    a.add_argument('--ids', nargs='+', required=True)
    a.add_argument('--extra-rid', nargs='*', default=[])
    a.add_argument('--raw-glob', required=True)
    a.add_argument('--prefix', required=True)
    a.add_argument('--pool', default=None)
    q = sub.add_parser('quantile', help='各 part 存活率分位数检查（rubric 漂移）')
    q.add_argument('--parts', nargs='+', required=True)
    args = ap.parse_args()
    os.chdir(BASE_DIR)
    {'circle': cmd_circle, 'audit': cmd_audit, 'quantile': cmd_quantile}[args.cmd](args)


if __name__ == '__main__':
    main()
