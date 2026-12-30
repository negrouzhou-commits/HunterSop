#!/usr/bin/env python3
"""在常驻 Chrome（hlc daemon CDP 8799）逐个打开简历详情页标签供人工查看（保留标签，不关闭）。

用法:
  python3 scripts/open_resume_tabs.py --list <json 文件：[{seq,name,score,touch,rid}]> \
      [--interval-min 20] [--interval-max 50] [--log <日志路径>]

行为:
  - 按 touch(A→B→C) + score 降序排序后逐个 new_page → goto 详情页
  - 每个标签保留（人工工作台）；每次开页后随机 sleep [interval-min, interval-max] 秒
  - 页面出现 account/login → 停（登录态丢失）；safe.liepin/captcha → 停（风控）
  - 结束时把开页数记入 hlc activity（resume 维度）——账号总量记账
"""
import argparse
import json
import random
import sys
import time

from patchright.sync_api import sync_playwright

DETAIL_URL = "https://h.liepin.com/resume/showresumedetail/?res_id_encode="


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", required=True)
    ap.add_argument("--interval-min", type=float, default=20)
    ap.add_argument("--interval-max", type=float, default=50)
    ap.add_argument("--log", default="candidates/_lists/开页日志.log")
    ap.add_argument("--cdp", default="http://127.0.0.1:8799")
    args = ap.parse_args()

    items = json.load(open(args.list, encoding="utf-8"))
    order = {"A": 0, "B": 1, "C": 2}
    items.sort(key=lambda x: (order.get(x.get("touch", "C"), 9), -int(x.get("score", 0))))

    logf = open(args.log, "a", encoding="utf-8")

    def p(*a):
        msg = " ".join(str(x) for x in a)
        print(time.strftime("%H:%M:%S"), msg, flush=True)
        print(time.strftime("%H:%M:%S"), msg, file=logf, flush=True)

    pw = sync_playwright().start()
    conn = pw.chromium.connect_over_cdp(args.cdp, timeout=15000)
    ctx = conn.contexts[0]
    p(f"connected, pages before={len(ctx.pages)}, list={len(items)}, interval={args.interval_min}-{args.interval_max}s")

    opened = 0
    for i, m in enumerate(items, 1):
        url = DETAIL_URL + m["rid"]
        pg = ctx.new_page()
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:  # noqa: BLE001
            p(f"[{i}/{len(items)}] goto err {m['seq']} {type(e).__name__}: {str(e)[:120]}")
        time.sleep(2)
        cur = pg.url or ""
        if "account/login" in cur:
            p(f"LOGIN LOST at {m['seq']} → 停"); break
        if "safe.liepin" in cur or "captcha" in cur:
            p(f"CAPTCHA/RISK at {m['seq']} → 停 {cur[:100]}"); break
        opened += 1
        p(f"[{i}/{len(items)}] opened {m['seq']} {m['name']} score={m['score']} touch={m['touch']} | {cur[:80]} | pages={len(ctx.pages)}")
        if i < len(items):
            time.sleep(random.uniform(args.interval_min, args.interval_max))

    p(f"done, opened {opened}/{len(items)}")
    conn.close()
    # 记账：账号维度总量（开页 = 简历详情页访问）
    try:
        sys.path.insert(0, "hunter-cli")
        from hlc import activity
        activity.bump("resume", opened)
        p(f"activity bumped resume +{opened}")
    except Exception as e:  # noqa: BLE001
        p(f"activity bump failed: {e}")


if __name__ == "__main__":
    main()
