#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""搜索底稿 → 合并去重池 → 粗筛分流（A/B/X）→ 细抓 ids 文件（质量排序）。

2027-01-02 法务案四段手写逻辑的沉淀（会话内一次性 python → 可复用工具）。
覆盖当天踩过的坑：半截 JSON 竞态、他案已抓复用剔除、双优排序、三档分流标注。

用法（法务案示例）:
    # ① 合并多轮底稿 → 去重池
    python3 scripts/triage_pool.py merge 'candidates/_lists/2027-01-02_hlc搜索_*.json' \
        --out candidates/_lists/<日期>_<案件>_合并池_R0-R3b.json --case <案件名>

    # ② 粗筛分流（默认法务向特征词；--law-regex 可换案种特征）
    python3 scripts/triage_pool.py triage candidates/_lists/<合并池>.json \
        --out candidates/_lists/<日期>_<案件>_粗筛分流.json \
        [--max-age 35] [--flex-age 40] [--city 广州] [--city-field 广州]

    # ③ A 组 → 细抓 ids（质量排序 + 剔除他案已抓）
    python3 scripts/triage_pool.py ids candidates/_lists/<粗筛分流>.json \
        --out candidates/_lists/<日期>_<案件>_细抓ids_A<N>.txt \
        --done-ids candidates/_lists/<他案已抓ids>.txt [--done-ids ...]
"""
import argparse
import glob as _glob
import json
import re

LAW_RE_DEFAULT = r'法务|律师|法律|合规|风控|尽调|法学|法考|司法考试|法律职业资格'
LAW_TITLE_RE = r'法务|律师|法律'
LAW_EDU_RE = r'[·\s](法学|法律|知识产权|民商法|国际法|经济法|法律硕士|律师)[·\s]'
LAW_QUAL_RE = r'法律职业资格|法考|司法考试|律师执业'


def _load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def cmd_merge(args):
    pool, order = {}, []
    for pat in args.inputs:
        for p in sorted(_glob.glob(pat)):
            d = _load(p)
            tag = re.sub(r'.*_hlc搜索_', '', re.sub(r'\.json$', '', p))[:40]
            for c in d.get('cards', []):
                rid = c.get('resume_id')
                if not rid:
                    continue
                if rid in pool:
                    pool[rid]['rounds'].append(tag)
                else:
                    e = dict(c)
                    e['rounds'] = [tag]
                    pool[rid] = e
                    order.append(rid)
    out = {'case': args.case, 'date': args.date, 'note': f'{len(args.inputs)} 组 glob 合并去重',
           'count': len(pool), 'cards': [pool[r] for r in order]}
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    raw_n = sum(len(_load(p).get('cards', [])) for pat in args.inputs for p in _glob.glob(pat))
    print(f'合并 {raw_n} 卡 → 去重 {len(pool)} 人 → {args.out}')


def _head(text, n=600):
    return text[:n] if text else ''


def _title_from_text(head_text):
    """底稿卡片无 cur_title 字段（hlc 搜索底稿只有 text/resume_id）——从卡面首条经历行提取。"""
    m = re.search(r'\n(.+?)\n\d{4}\.\d{2}', head_text)
    return m.group(1).strip() if m else ''


def _co_from_text(head_text):
    """从卡面「公司 · 职位」或独立公司行提取公司名。"""
    m = re.search(r'\n(.{2,30}?) · ', head_text)
    if m:
        return m.group(1).strip()
    m2 = re.search(r'\n([^\n·]{2,30})\n\d{4}\.\d{2}', head_text)
    return m2.group(1).strip() if m2 else ''


def cmd_triage(args):
    d = _load(args.pool)
    law_re = re.compile(args.law_regex)
    title_re = re.compile(args.law_title)
    edu_re = re.compile(args.law_edu)
    qual_re = re.compile(args.law_qual)
    A, B, X = [], [], []
    for c in d['cards']:
        t, full = _head(c.get('text')), c.get('text') or ''
        m = re.findall(r'\n(\S{2,8})\n求职期望', t)
        city = m[0] if m else '?'
        am = re.search(r'(\d{2})岁', t)
        age = int(am.group(1)) if am else None
        name = c.get('name') or re.findall(r'\n(.{1,4})\n\d{2}岁', t)
        name = name[0] if isinstance(name, list) and name else (name if isinstance(name, str) else '?')
        base = dict(name=name, age=age, city=city,
                    title=(c.get('cur_title') or _title_from_text(t))[:24],
                    co=(c.get('cur_co') or _co_from_text(t))[:20],
                    resume_id=c.get('resume_id') or '', src=','.join(c.get('rounds', []))[:40])
        edu = bool(edu_re.search(full))
        qual = bool(qual_re.search(full))
        reason = []
        if age and age > args.flex_age:
            reason.append(f'年龄{age}>{args.flex_age}红线')
        if not law_re.search(full):
            reason.append('无条线特征（溢出噪音）')
        if reason:
            base['note'] = '；'.join(reason)
            X.append(base)
            continue
        if age and args.max_age < age <= args.flex_age:
            base['note'] = f'{age}岁弹性档（资质{"✓" if qual else "✗"}）'
            B.append(base)
        elif args.city not in city:
            base['note'] = f'{city}非{args.city}（挂起：base/意愿待核）'
            B.append(base)
        elif not (edu or qual or title_re.search(t[:250])):
            base['note'] = '特征弱（仅全文沾边）需人工核'
            B.append(base)
        else:
            base['note'] = f'{"资质✓" if qual else "资质✗"}{"教育✓" if edu else "教育✗"}'
            A.append(base)
    out = {'A': A, 'B': B, 'X': X,
           'meta': {'pool': args.pool, 'max_age': args.max_age, 'flex_age': args.flex_age,
                    'city': args.city, 'law_regex': args.law_regex}}
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f'A 细抓 {len(A)} / B 挂起 {len(B)} / X 跳过 {len(X)}（合计 {len(A)+len(B)+len(X)}）→ {args.out}')


def cmd_ids(args):
    scr = _load(args.triage)
    done = set()
    for p in args.done_ids:
        with open(p, encoding='utf-8') as f:
            for line in f:
                m = re.match(r'([0-9A-Za-z]{20,})', line.strip())
                if m:
                    done.add(m.group(1))
    rows = []
    for e in scr['A']:
        if e['resume_id'] in done:
            continue
        lv = 0 if ('资质✓' in e['note'] and '教育✓' in e['note']) else (1 if ('✓' in e['note']) else 2)
        rows.append((lv, e))
    rows.sort(key=lambda x: x[0])
    lines = [f"{e['resume_id']}|{i+1:02d}|{e['name']}|{e['co']} · {e['title']}"
             for i, (_, e) in enumerate(rows)]
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    n_double = sum(1 for lv, _ in rows if lv == 0)
    print(f'A 组 {len(scr["A"])} 人 → 剔除他案已抓 {len(scr["A"]) - len(rows)} → ids {len(rows)} 条'
          f'（双优 {n_double} 优先）→ {args.out}')
    if rows:
        print('前 3 条示例:')
        for l in lines[:3]:
            print(' ', l)


def main():
    ap = argparse.ArgumentParser(description='底稿合并/粗筛分流/ids 生成（滚动批次流水线前置三件套）')
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('merge', help='多底稿合并去重')
    m.add_argument('inputs', nargs='+', help='底稿 JSON glob（可多个）')
    m.add_argument('--out', required=True)
    m.add_argument('--case', required=True)
    m.add_argument('--date', default='')
    t = sub.add_parser('triage', help='红线粗筛分流 A/B/X')
    t.add_argument('pool', help='合并池 JSON')
    t.add_argument('--out', required=True)
    t.add_argument('--max-age', type=int, default=35, help='年龄上限（默认 35，JD 红线）')
    t.add_argument('--flex-age', type=int, default=40, help='弹性档上限（默认 40，超出即 X）')
    t.add_argument('--city', default='广州', help='base 城市（默认广州）')
    t.add_argument('--law-regex', default=LAW_RE_DEFAULT, help='条线特征词正则（默认法务向）')
    t.add_argument('--law-title', default=LAW_TITLE_RE, help='title 条线正则')
    t.add_argument('--law-edu', default=LAW_EDU_RE, help='专业教育正则')
    t.add_argument('--law-qual', default=LAW_QUAL_RE, help='资质正则')
    i = sub.add_parser('ids', help='A 组 → 细抓 ids（排序+剔重）')
    i.add_argument('triage', help='粗筛分流 JSON')
    i.add_argument('--out', required=True)
    i.add_argument('--done-ids', nargs='*', default=[], help='他案已抓 ids 文件（剔除复用）')
    args = ap.parse_args()
    {'merge': cmd_merge, 'triage': cmd_triage, 'ids': cmd_ids}[args.cmd](args)


if __name__ == '__main__':
    main()
