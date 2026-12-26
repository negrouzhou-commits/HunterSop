#!/bin/bash
# 并发细抓模板（2026-12-25 用户拍板：并发可行，间隔必须随机）
# 用法: resume_batch_parallel.sh <ids文件> <并发数> <输出前缀> [日期] [--api]
#   ids 文件: 每行 "rid|seq|描述"（来自 hlc_resume_ids.py gen，机器直拷）
#   输出:     candidates/_raw/<日期>_<输出前缀>_A<seq>.json
#   --api:    API 模式（不开页面、零渲染），需常驻浏览器在跑；失败自动回退页面模式
# 机制:
#   - N 个 worker 按行号取模分片；启动错峰（worker i 延迟 i*3~i*3+5s）
#   - 每 worker 独立随机间隔 5-15s（各自 RANDOM 序列，不同步、无规律指纹）
#   - 断点续跑: 已存在且三校验通过的文件跳过
#   - 三校验: ok=true + text>500 + url 含 rid 且非登录页；不过=删档重抓（下轮）
#   - 风控/登录/崩溃错误: touch STOP 文件 → 所有 worker 每份前检查即退
#     （2026-12-26 扩充：加 TargetClosedError/Connection closed/Browser closed——
#      Chrome 渲染进程崩了继续发请求只会空转烧配额）
#   - 成功即 closetab（只关自己的 rid，多进程安全）
#   - ⚠️ 2026-12-26 起 hlc resume 自带节奏（resume_pace.json：30-90s 随机间隔 +
#     每日 150 上限 + 冷却 + 账号总量 300 上限）；并发数建议 ≤3，间隔已由 hlc
#     内部控制，脚本里的 sleep 10-15s 是兜底（hlc 内部 sleep 会叠加）
#   - API 模式更省：不开标签页、不驻留不滚动，但仍走同一套节奏（resume_pace.json）
set -u
IDS_FILE="${1:?ids 文件}"; N="${2:-3}"; PREFIX="${3:?输出前缀}"; DATE="${4:-$(date +%F)}"
# 检查 --api 参数（可放任意位置）
API_FLAG=""
for arg in "$@"; do [ "$arg" = "--api" ] && API_FLAG="--api"; done
cd /Users/zachchou/proj/Hunter || exit 1
RAW="candidates/_raw"; STOP="/tmp/resume_stop_${PREFIX}"
BASE="https://h.liepin.com/resume/showresumedetail/?res_id_encode="
rm -f "$STOP"

valid_one() { # $1=out $2=rid
  [ -f "$1" ] || return 1
  python3 - "$1" "$2" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1])); url = d.get("url") or ""
    ok = bool(d.get("ok")) and len(d.get("text") or "") > 500 and sys.argv[2] in url and "account/login" not in url
except Exception:
    ok = False
sys.exit(0 if ok else 1)
PY
}

worker() { # $1=worker_id
  local wid=$1
  sleep $(( wid * 3 + RANDOM % 6 ))   # 启动错峰
  local i=0
  while IFS='|' read -r rid seq desc; do
    i=$((i+1))
    [ $(( i % N )) -ne $(( wid % N )) ] && continue    # 取模分片
    [ -f "$STOP" ] && { echo "[w$wid] STOP 文件出现，退出"; return; }
    local out="$RAW/${DATE}_${PREFIX}_A${seq}.json"
    if valid_one "$out" "$rid"; then continue; fi
    rm -f "$out"
    echo "[w$wid] $(date '+%H:%M:%S') [$seq] $desc"
    hlc resume --json $API_FLAG "${BASE}${rid}" > "$out" 2>/tmp/resume_err_w${wid}.txt
    if ! grep -q '"ok": *true' "$out" 2>/dev/null; then
      echo "[w$wid] !! [$seq] 失败:"; tail -2 /tmp/resume_err_w${wid}.txt; head -c 200 "$out"; echo
      # 2026-12-26 扩充：加进程崩溃/连接断开类错误——浏览器死了就全员停，别空转
      if grep -qE '风控|验证码|未登录|账号|停止记录|TargetClosedError|Connection closed|Browser closed|browser has been closed|Target page.*closed' "$out" /tmp/resume_err_w${wid}.txt 2>/dev/null; then
        echo "[w$wid] !! 命中风控/登录/崩溃类错误 → 置 STOP，全员终止"; touch "$STOP"; return
      fi
    else
      [ -z "$API_FLAG" ] && hlc closetab "$rid" >/dev/null 2>&1 || true  # API 模式不开页面，无需关
    fi
    sleep $(( RANDOM % 6 + 10 ))      # 每 worker 独立随机间隔 10-15s（2026-12-26：配合 hlc 内部 30-90s 节奏，外层兜底）
  done < "$IDS_FILE"
}

pids=()
for w in $(seq 0 $((N-1))); do worker $w & pids+=($!); done
for p in "${pids[@]}"; do wait "$p"; done

# 汇总
ok=$(python3 - "$IDS_FILE" "$RAW" "$DATE" "$PREFIX" <<'PY'
import json, sys
ids_file, raw, date, prefix = sys.argv[1:5]
n = 0
for line in open(ids_file):
    parts = line.strip().split('|')
    if len(parts) < 2: continue
    rid, seq = parts[0], parts[1]
    try:
        d = json.load(open(f'{raw}/{date}_{prefix}_A{seq}.json')); url = d.get('url') or ''
        if d.get('ok') and len(d.get('text') or '') > 500 and rid in url and 'account/login' not in url: n += 1
    except Exception: pass
print(n)
PY
)
total=$(grep -c '|' "$IDS_FILE")
echo "== 完成: valid $ok/$total（STOP=$([ -f "$STOP" ] && echo yes || echo no)）；不足的直接重跑本脚本断点续抓"
