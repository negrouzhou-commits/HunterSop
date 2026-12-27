#!/bin/bash
# 长河硅基 · 业务总监案 — A组12人首批细抓（2026-12-26）
# res_id 来自 _lists/ 三轮底稿 JSON，已过 scripts/hlc_resume_ids.py check
# 串行执行；风控/掉登录即停；输出落 candidates/_raw/
BASE="https://h.liepin.com/resume/showresumedetail/?res_id_encode="
RAW="/Users/zachchou/proj/Hunter/candidates/_raw"
IDS=(
  "65d9906e71Y720a5070f667|01|龚**·华新水泥中部区域市场总监"
  "62d7966e72J73015671f163|02|王**·建华建材集团营销总监"
  "63db9e6274I76075e74f563|03|李**·建华建材集团副总经理/区域销售副总监"
  "6cd3966d7f62P77065677f164|04|陈**·建华建材营销总监"
  "69dd9e6b77C7a0b5e72f261|05|林**·福建建华建材营销副总监"
  "6ed2966278H70035672f460|06|赵**·建华建材(中国)市场总监"
  "6dd29f6d786bU75035f7bf463|07|徐**·汉德邦建材营销总监"
  "6bdb9e6172V77075e76f967|08|潘**·三源特种建材区域销售总监"
  "69d3906576T7a065073f565|09|罗**·武汉三源广东省销售总监"
  "6ddf92617cA7b055271f769|10|郑**·建华建材(中国)投资副总经理"
  "68db946279S74075572f468|11|刘**·深圳市浩盛建设副总经理"
  "62d5976b74R73025772f465|12|肖**·浙江兆弟控股副总经理"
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
    echo "!! [$seq] $name 抓取失败："
    tail -3 /tmp/hlc_resume_err.txt
    head -c 400 "$out"; echo
    if grep -qE '风控|验证码|未登录|账号' "$out" /tmp/hlc_resume_err.txt 2>/dev/null; then
      echo "!! 命中风控/登录类错误，批量终止（剩余人等修复后续跑）"
      exit 2
    fi
  fi
  sleep $((RANDOM % 15 + 8))
done
echo "== 全部完成"
