#!/usr/bin/env python3
"""生成 大象机器人·嵌入式软件测试主管 A组细抓脚本（res_id 机器直拷自 /tmp/hunter_A_final2.json）。"""
import json
import re

with open('/tmp/hunter_A_final2.json', encoding='utf-8') as _fh:
    A = json.load(_fh)

L = []
L.append('#!/bin/bash')
L.append('# 大象机器人·嵌入式软件测试主管——A组细抓（2026-12-23 粗筛定稿）')
L.append('# res_id 全部来自 _lists/ 底稿 JSON 机器直拷，已过 scripts/hlc_resume_ids.py check')
L.append('# 串行执行；风控/掉登录即停；输出落 candidates/_raw/')
L.append('BASE="https://h.liepin.com/resume/showresumedetail/?res_id_encode="')
L.append('RAW="/Users/zachchou/proj/Hunter/candidates/_raw"')
L.append('IDS=(')
for i, r in enumerate(A, 1):
    label = re.sub(r'["|/]', '', f"{r['comp']}_{r['name']}")
    L.append(f'  "{r["rid"]}|{i:02d}|{label}"')
L.append(')')
L.append('N=${#IDS[@]}')
L.append('for row in "${IDS[@]}"; do')
L.append("  IFS='|' read -r rid seq name <<< \"$row\"")
L.append('  out="$RAW/2026-12-23_hlc细抓_大象测试主管_A${seq}_${name}.json"')
L.append('  if grep -q \'"ok": *true\' "$out" 2>/dev/null; then')
L.append('    echo "== [$seq/$N] $name 已存在，跳过"; continue')
L.append('  fi')
L.append('  echo "== [$seq/$N] $name res_id=$rid"')
L.append('  hlc resume --json "${BASE}${rid}" > "$out" 2>/tmp/hlc_resume_err.txt')
L.append('  if ! grep -q \'"ok": *true\' "$out" 2>/dev/null; then')
L.append('    echo "!! [$seq] $name 抓取失败："')
L.append('    tail -3 /tmp/hlc_resume_err.txt')
L.append('    head -c 400 "$out"; echo')
L.append('    if grep -qE \'风控|验证码|未登录|账号\' "$out" /tmp/hlc_resume_err.txt 2>/dev/null; then')
L.append('      echo "!! 命中风控/登录类错误，批量终止（剩余人等修复后续跑）"')
L.append('      exit 2')
L.append('    fi')
L.append('  fi')
L.append('  sleep $((RANDOM % 25 + 12))')
L.append('done')
L.append('echo "== 全部完成"')

out = '/Users/zachchou/proj/Hunter/scripts/细抓_大象测试主管_A组.sh'
with open(out, 'w', encoding='utf-8') as _fh:
    _fh.write('\n'.join(L) + '\n')
print('已生成', out, '共', len(A), '人')
