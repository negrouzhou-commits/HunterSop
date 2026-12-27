#!/bin/bash
# supervisor：车泰斗私域 A组151 细抓断点续跑（三校验口径）
# ⚠️ 只 hlc risk --clear，绝不 daemon restart（2026-12-24 两次 restart 丢登录 cookie 教训）；daemon 真死了才 start
cd /Users/zachchou/proj/Hunter || exit 1
LOG=/tmp/hlc_pd151_fine.log
count_valid() {
python3 - <<'PY'
import json, glob, re
ids = {}
for line in open('scripts/细抓_车泰斗私域_A组151.sh'):
    m = re.match(r'\s*"([0-9A-Za-z]{20,})\|(\d+)\|', line)
    if m: ids[m.group(2)] = m.group(1)
n = 0
for seq, rid in ids.items():
    f = f'candidates/_raw/2026-12-25_hlc细抓_车泰斗私域_A{seq}.json'
    try:
        d = json.load(open(f))
        url = d.get('url') or ''
        if d.get('ok') and len(d.get('text') or '') > 500 and rid in url and 'account/login' not in url:
            n += 1
    except Exception:
        pass
print(n)
PY
}
for round in $(seq 1 30); do
  bash "scripts/细抓_车泰斗私域_A组151.sh" >> "$LOG" 2>&1
  valid=$(count_valid)
  mem=$(memory_pressure 2>/dev/null | tail -1 | tr -s ' ')
  echo "[supervisor] $(date '+%H:%M:%S') round=$round valid=$valid/151 mem=[$mem]" >> "$LOG"
  if [ "$valid" -ge 151 ]; then echo "[supervisor] ALL DONE" >> "$LOG"; break; fi
  hlc risk --clear >/dev/null 2>&1
  if ! hlc daemon status 2>/dev/null | grep -q '"running": true'; then
    echo "[supervisor] daemon 不在，start（不是 restart）" >> "$LOG"
    hlc daemon start >/dev/null 2>&1; sleep 8
  fi
  sleep 20
done
