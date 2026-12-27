#!/bin/bash
# 车泰斗 A组67 续跑 v2：熔断后**只清 risk、不重启 daemon**（重启 Chrome 会丢登录 cookie）。
cd /Users/zachchou/proj/Hunter || exit 1
for round in $(seq 1 30); do
  bash "scripts/细抓_车泰斗_A组67.sh" >> /tmp/hlc_chetaidou_fine.log 2>&1
  ok=$(python3 -c "
import json,glob
fs=glob.glob('candidates/_raw/2026-12-24_hlc细抓_车泰斗_A*.json'); n=0
for f in fs:
    try: n+=1 if json.load(open(f)).get('ok') else 0
    except: pass
print(n)")
  echo "[supervisor2] round=$round ok=$ok $(date '+%H:%M:%S')"
  [ "$ok" -ge 67 ] && { echo "[supervisor2] all done"; break; }
  hlc risk --clear >/dev/null 2>&1
  if ! hlc daemon status 2>/dev/null | grep -q '"running": true'; then echo "[supervisor2] daemon dead, start"; hlc daemon start >/dev/null 2>&1; sleep 3; fi
  sleep 2
done
