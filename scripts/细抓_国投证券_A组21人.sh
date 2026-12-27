#!/bin/bash
# 国投证券首席分析师案 A 组 21 人细抓（hlc resume，页面常驻）
# 命名规范：日期_hlc细抓_案件_N序_姓_公司.json（res_id 全长使用，严禁截断）
set -u
RAW=/Users/zachchou/proj/Hunter/candidates/_raw
D=2026-12-20
LIST=(
"6dd9936d7763V750a5377f463|01|马-东财通信"
"6fd8916a75N75045177f961|02|王-太平ex中银电子"
"6bd5956273L77025572f466|03|徐-万联电子"
"69db906473V7a075076f662|04|吴-国海新时代电子"
"6ede9e6a7bI70005e72f866|05|韩-东北AI算力"
"6ed2916475R70035775f167|06|夏-万联TMT"
"6edd966d7e63J710b5677f563|07|向-东财计算机"
"67d8946a7cX7104547af164|08|李-华福固收"
"68db94657bH74075475f262|09|梁-中邮固收"
"6bdb97607dU77075770f263|10|王-山西固收"
"6ed99f6d7aC700a5f71f562|11|王-天风商社"
"6ddd926b7dM7b0b5271f261|12|徐-国元大消费"
"6edb916572D70075175f161|13|李-首创商社"
"63d790617cV76015076f061|14|刘-建投商社"
"68de96647aL74005676f066|15|嵇-广发社服"
"65d294637cO72035473f161|16|杨-国金传媒"
"63db9f6f78N76075f71f968|17|陈-建投金工"
"6edd94617bI700b5471f361|18|尤-五矿宏观"
"63d39e6f78S76065e70f364|19|王-中泰煤炭"
"6bdb9e6276U77075e72f765|20|刘-脱敏首席"
"6cdb94637b6aX77075476f565|21|王-头部券商"
)
mkdir -p "$RAW"
ok=0; fail=0
for item in "${LIST[@]}"; do
  IFS='|' read -r rid seq name <<< "$item"
  out="$RAW/${D}_hlc细抓_国投证券_${seq}_${name}.json"
  echo "== [$seq/21] $name res_id=$rid"
  if hlc resume "https://h.liepin.com/resume/showresumedetail/?res_id_encode=${rid}" --json > "$out" 2>>/tmp/hlc_guotou_resume.log; then
    sz=$(wc -c < "$out" | tr -d ' ')
    echo "   saved $out ($sz bytes)"
    ok=$((ok+1))
  else
    echo "   FAILED: $name (res_id=$rid)"; fail=$((fail+1))
  fi
  sleep $((RANDOM % 8 + 5))
done
echo "== DONE ok=$ok fail=$fail"
