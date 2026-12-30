#!/usr/bin/env python3
"""增量结构化 runner：逐份调 batch_api.py（subprocess timeout 硬杀防挂死），
成功即挪 txt → _txt_done，失败重试 1 次后跳过记录。可反复重跑（断点续）。
用法: pd151_profile_runner.py（env 需已 source server/.env）
"""
import glob, os, re, subprocess, sys, time

# venv python：Windows 是 Scripts\python.exe（2026-12-28 跨平台）
PY = ('server/.venv/Scripts/python.exe' if os.name == 'nt'
      else 'server/.venv/bin/python')
BATCH = 'skills/candidate-profile/scripts/batch_api.py'
TXT, DONE = 'candidates/_txt', 'candidates/_txt_done'
os.makedirs(DONE, exist_ok=True)

def rids_with_profile():
    s = set()
    for md in glob.glob('candidates/2026-12-25_*.md'):
        head = open(md, encoding='utf-8').read(900)
        m = re.search(r'res_id_encode[=:]\s*([0-9A-Za-z]{20,})', head)
        if m: s.add(m.group(1))
    return s

def txt_rid(path):
    m = re.search(r'res_id_encode: (\S+)', open(path, encoding='utf-8').read(300))
    return m.group(1) if m else ''

done_rids = rids_with_profile()
todo = [t for t in sorted(glob.glob(f'{TXT}/*.txt')) if txt_rid(t) not in done_rids]
print(f'todo {len(todo)} (已结构化 {len(done_rids)})', flush=True)
fails = []
for i, tf in enumerate(todo, 1):
    rid = txt_rid(tf)
    ok = False
    for attempt in (1, 2):
        t0 = time.time()
        try:
            r = subprocess.run([PY, BATCH, tf, '--out', 'candidates', '--model', 'claude-haiku-5-5'],
                               timeout=240, capture_output=True, text=True)
            if r.returncode == 0 and '✓' in r.stdout:  # batch_api 成功标记（初始 md 无 res_id，不能用 rid 对账）
                ok = True
                break
            print(f'  [{i}/{len(todo)}] attempt{attempt} rc={r.returncode} {r.stdout[-200:]} {r.stderr[-200:]}', flush=True)
        except subprocess.TimeoutExpired:
            print(f'  [{i}/{len(todo)}] attempt{attempt} TIMEOUT 240s', flush=True)
    if ok:
        os.rename(tf, os.path.join(DONE, os.path.basename(tf)))
        print(f'  [{i}/{len(todo)}] ✓ {os.path.basename(tf)} ({time.time()-t0:.0f}s)', flush=True)
    else:
        fails.append(tf)
        print(f'  [{i}/{len(todo)}] ✗ {os.path.basename(tf)} 两次失败，跳过', flush=True)
print(f'DONE: fails={fails}', flush=True)
