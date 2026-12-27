#!/bin/bash
# 国投证券案 A 组增量细抓（轮 2 新增 4 人）
set -u
RAW=/Users/zachchou/proj/Hunter/candidates/_raw
D=2026-12-20
LIST=(
"6ede966272H7000567af161|22|刘-华创传媒"
"65d2966571D72035675f161|23|徐-东兴煤炭"
"65de956a73J72005577f468|24|李-光大固收"
"67dd90687cI710b5075f260|25|韩-财通金工"
)
ok=0; fail=0
for item in "${LIST[@]}"; do
  IFS='|' read -r rid seq name <<< "$item"
  out="$RAW/${D}_hlc细抓_国投证券_${seq}_${name}.json"
  echo "== [$seq] $name res_id=$rid"
  if hlc resume "https://h.liepin.com/resume/showresumedetail/?res_id_encode=${rid}" --json > "$out" 2>>/tmp/hlc_guotou_resume.log; then
    echo "   saved $(wc -c < "$out" | tr -d ' ') bytes"
    ok=$((ok+1))
  else
    echo "   FAILED: $name (res_id=$rid)"; fail=$((fail+1))
  fi
  sleep $((RANDOM % 8 + 5))
done
echo "== DONE ok=$ok fail=$fail"
