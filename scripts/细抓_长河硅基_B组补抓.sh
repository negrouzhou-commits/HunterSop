#!/bin/bash
# 长河硅基 · 业务总监案 — B组补抓（2026-12-26，R3/R4 连续止损后从 R2b 未细抓卡中挑出）
# res_id 来自 _lists/ R2b 底稿 JSON，已过 scripts/hlc_resume_ids.py check
BASE="https://h.liepin.com/resume/showresumedetail/?res_id_encode="
RAW="/Users/zachchou/proj/Hunter/candidates/_raw"
IDS=(
  "69df916771E7a055173f868|13|何**·建华建材(中国)投资市场总监/设计院推广"
  "63d29c6a7fZ76035170f364|14|沟**·建华建材副总经理"
)
for row in "${IDS[@]}"; do
  IFS='|' read -r rid seq name <<< "$row"
  out="$RAW/2026-12-26_hlc细抓_长河硅基_A${seq}.json"
  if grep -q '"ok": *true' "$out" 2>/dev/null; then
    echo "== [$seq] $name 已存在，跳过"
    continue
  fi
  echo "== [$seq] $name res_id=$rid"
  hlc resume --json "${BASE}${rid}" > "$out" 2>/tmp/hlc_resume_err.txt
  if ! grep -q '"ok": *true' "$out" 2>/dev/null; then
    echo "!! [$seq] 抓取失败，停止"
    cat /tmp/hlc_resume_err.txt
    exit 1
  fi
done
echo "== B组补抓完成"
