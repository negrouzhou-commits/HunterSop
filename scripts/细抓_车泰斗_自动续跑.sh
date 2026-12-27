#!/bin/bash
# 2026-12-24 车泰斗 A组67 细抓自动续跑：Chrome 渲染进程会周期性崩页(TargetClosedError)，
# 每轮结束后若未满 67，则清本地熔断 + 重启 daemon 后再续（断点续跑跳过已 ok 文件）。
cd /Users/zachchou/proj/Hunter || exit 1
for round in $(seq 1 25); do
  bash "scripts/细抓_车泰斗_A组67.sh" >> /tmp/hlc_chetaidou_fine.log 2>&1
  ok=$(python3 -c "
import json,glob
fs=glob.glob('candidates/_raw/2026-12-24_hlc细抓_车泰斗_A*.json')
n=0
for f in fs:
    try: n+=1 if json.load(open(f)).get('ok') else 0
    except: pass
print(n)")
  echo "[supervisor] round=$round ok=$ok $(date '+%H:%M:%S')"
  if [ "$ok" -ge 67 ]; then echo "[supervisor] all done"; break; fi
  hlc risk --clear >/dev/null 2>&1
  hlc daemon restart >/dev/null 2>&1
  sleep 3
done
