#!/usr/bin/env python3
"""合并 match_part*.md → 最终候选池文件（汇总表按综合分降序 + 详情按 seq）。
通用版：从 pd151_assemble_pool.py 改名/去案化，任何案件可用。
用法: python3 scripts/assemble_match_pool.py <out.md> <part1.md> [part2.md ...]
示例: python3 scripts/assemble_match_pool.py candidates/_lists/_长河硅基_候选池.md \\
        candidates/_lists/_长河硅基_match_part1.md candidates/_lists/_长河硅基_match_part2.md
"""
import re, sys

out_path, parts = sys.argv[1], sys.argv[2:]
entries = []
for p in parts:
    text = open(p, encoding='utf-8').read()
    marks = list(re.finditer(r'^###\s+(.+)$', text, re.M))
    for i, mk in enumerate(marks):
        end = marks[i+1].start() if i+1 < len(marks) else len(text)
        title, body = mk.group(1).strip(), text[mk.start():end]
        seq = (re.match(r'(A\d+)', title) or [None, '?'])[1] if re.match(r'A\d+', title) else '?'
        name = (re.search(r'A\d+\s+(\S+?)\s*[—-]', title) or [None, '?'])[1]
        sc = re.search(r'综合\s*(\d{2})\s*/\s*100|综合匹配分[^\d]{0,8}(\d{2})', body)
        score = int(sc.group(1) or sc.group(2)) if sc else -1
        rec = (re.search(r'建议[：:]\s*\**\s*(录用|初试|淘汰)', body) or [None, '?'])[1]
        touch = (re.search(r'触达[：:]\s*\**\s*(A|B|C)', body) or [None, '?'])[1]
        gate = re.search(r'红线判定[^\n]*', body)
        gates = []
        if gate:
            g = gate.group(0)
            for key in ('blocking', 'important', 'soft'):
                m = re.search(key + r'[^；;。]*?=\s*(过|不过|待核实)', g)
                gates.append(m.group(1) if m else '?')
        entries.append(dict(seq=seq, name=name, score=score, rec=rec, touch=touch,
                            gates='/'.join(gates), title=title, body=body))

entries.sort(key=lambda e: e['seq'])
by_score = sorted(entries, key=lambda e: -e['score'])

hdr = """# 候选池（match-scorer 批量产出合并）

> 来源：hlc 搜索 → 粗筛 → 细抓（--api/页面）→ convert_raw_to_txt → profile_runner_parallel（并行结构化）→ build_match_manifest → match-scorer sub-agent 批量评分 → 本脚本合并。
> 评分口径与 rubric 版本见各 part 头部说明。

## 汇总（按综合分降序）

| seq | 姓名 | 综合分 | 录用建议 | 触达 | 红线1/2/3 |
|:--|:--|--:|:--|:--|:--|
"""
lines = [hdr]
for e in by_score:
    lines.append(f"| {e['seq']} | {e['name']} | {e['score']} | {e['rec']} | {e['touch']} | {e['gates']} |")
lines.append('\n## 详情（按 seq）\n')
for e in entries:
    lines.append(e['body'].rstrip() + '\n')
open(out_path, 'w', encoding='utf-8').write('\n'.join(lines))

from collections import Counter
print('entries:', len(entries))
print('rec:', Counter(e['rec'] for e in entries))
print('touch:', Counter(e['touch'] for e in entries))
print('score bands: >=80:', sum(1 for e in entries if e['score']>=80),
      '65-79:', sum(1 for e in entries if 65<=e['score']<80),
      '<65:', sum(1 for e in entries if 0<=e['score']<65),
      'no-score:', sum(1 for e in entries if e['score']<0))
