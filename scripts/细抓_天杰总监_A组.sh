#!/bin/bash
# 天杰渠道发展部总监案——A组23人细抓（2026-12-20 粗筛定稿）
# 串行执行；高成色优先；风控/掉登录即停；输出落 candidates/_raw/
BASE="https://h.liepin.com/resume/showresumedetail/?res_id_encode="
RAW="/Users/zachchou/proj/Hunter/candidates/_raw"
IDs=(
  "6edd97627fV700b5774f364|01|唐|海康海外国家总经理"
  "6bde9e6177N77005e76f264|02|冯|亨通总监亚太大区"
  "63d5926572Q76025275f867|03|顾|通鼎外贸总监"
  "69dd906670P7a0b5076f469|04|张|起帆海外销售总监"
  "6ed797627d65H71015773f763|05|阿|洲明全球渠道总监前海康国家副总"
  "6bdb956771X77075571f660|06|黄|大疆全球渠道前华为渠道总监"
  "6bd8966c78F77045777f966|07|卜|中天印度公司总经理"
  "6dde9e6670O7b005e7bf264|08|杨|兴乐进出口总经理"
  "69df9d617aA7a055271f764|09|张|汉缆中东子公司总经理"
  "6ed292657dZ70035272f566|10|曹|亨通国际产业集团副总"
  "6ed59e627cO70025e72f564|11|戴|金杯电缆产业营销总监"
  "6fde92677dQ75005274f563|12|黄|亨通海外区域总经理"
  "67d9946b7cK710a5572f060|13|刘|大华海外营销总监"
  "6fd59f6173U75025f7af461|14|徐|大华海外区域销售总监"
  "6ddf976570U7b055775f668|15|胡|新华三独联体渠道总监"
  "6edd9e6f70M700b5e70f969|16|晨|杭州安防渠道总监"
  "65dd9f6972A720b5f75f469|17|吴|前海康总部城市运营高级总监"
  "63d7916977V76015175f260|18|孙|亨通巴西商务部主任"
  "62df9a6073Q73055074f964|19|王|起帆区域销售总监"
  "68d9976c7bS740a5672f164|20|吕|汉缆区域销售总监"
  "67d9926f75D710a5272f460|21|潘|宏石激光海外区域总监"
  "69d8916f74U7a045172f662|22|张|海康海外国家经理"
  "6ed7906770N70015076f966|23|陈|海康渠道总监"
)
for row in "${IDs[@]}"; do
  IFS='|' read -r rid seq name comp <<< "$row"
  out="$RAW/2026-12-20_hlc细抓_天杰总监_${seq}_${name}_${comp}.json"
  if grep -q '"ok": *true' "$out" 2>/dev/null; then   # 断点续跑：已成功的跳过
    echo "== [$seq/23] $name 已存在，跳过"
    continue
  fi
  echo "== [$seq/23] $name ($comp) res_id=$rid"
  hlc resume --json "${BASE}${rid}" > "$out" 2>/tmp/hlc_resume_err.txt
  if ! grep -q '"ok": *true' "$out" 2>/dev/null; then
    echo "!! [$seq] $name 抓取失败："
    cat /tmp/hlc_resume_err.txt | tail -3
    head -c 400 "$out"; echo
    if grep -qE '风控|验证码|未登录|账号' "$out" /tmp/hlc_resume_err.txt 2>/dev/null; then
      echo "!! 命中风控/登录类错误，批量终止（剩余人等修复后续跑）"
      exit 2
    fi
  fi
  sleep $((RANDOM % 25 + 12))   # 细抓间隔 12-36s 随机
done
echo "== 全部完成"
