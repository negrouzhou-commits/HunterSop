#!/usr/bin/env python3
"""车泰斗私域 A组151：manifest → 8 个批次清单（打分+招呼语共用）。
用法: python3 scripts/pd151_split_batches.py <manifest.json> <n_batches>
输出: candidates/_lists/_车泰斗私域_batch{N}_list.md（每行 seq|name|profile_md 路径）
"""
import json, sys

manifest_path, n = sys.argv[1], int(sys.argv[2])
start = int(sys.argv[3]) if len(sys.argv) > 3 else 1  # 起始批次编号（滚动分批防覆盖）
manifest = json.load(open(manifest_path))
# 均分（前 r 批多 1 个）
total = len(manifest)
base, rem = divmod(total, n)
idx = 0
for b in range(n):
    size = base + (1 if b < rem else 0)
    chunk = manifest[idx:idx+size]; idx += size
    path = f'candidates/_lists/_车泰斗私域_batch{b+start}_list.md'
    with open(path, 'w', encoding='utf-8') as w:
        w.write(f'# 批次 {b+start}（{len(chunk)} 人）— 车泰斗私域运营专家\n\n')
        for it in chunk:
            w.write(f"{it['seq']}|{it['name']}|{it['company']}|{it['title']}|{it['out']}|{it['rid']}\n")
    print(path, len(chunk))
