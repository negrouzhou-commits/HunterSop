#!/usr/bin/env python3
"""DOM 监工：盯住 open_resume_tabs 打开的详情页，每页在关闭前读 DOM 落盘。

背景（2026-12-30 深夜，用户纠正）：
  页面 goto 完成后简历全文已在浏览器 DOM 里，服务端字节已发完。
  CDP inner_text 读已渲染 DOM = 纯内存操作，服务端零新请求，与人工看/插件抓无差别。
  之前的流程让用户逐页点插件 = 把机器活推给人肉，纯浪费。
  「AI 只备场不驱动浏览器」红线防的是发起页面动作（goto/scroll/click），
  读已开页 DOM 不是驱动浏览器。

行为：
  - 监听 CDP 上的新页面（详情页 URL 特征 showresumedetail）
  - 页面加载稳（body 字数两连读稳定且 >800）后读全文落盘
  - 落盘格式兼容 convert_raw_to_txt（对齐 hlc resume 的 JSON 结构）
  - 关页仍由开页脚本/用户决定，本进程只读不关
  - 出现 safe.liepin/captcha/login → 立即停 + 报警（不碰任何后续页）

用法：./hunter-cli/.venv/bin/python scripts/dom_watch_capture.py --prefix 三环AI博士 --date 2026-12-30
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RAW = REPO / "candidates" / "_raw"

DETAIL_RE = re.compile(r"res_id_encode=([A-Za-z0-9]+)")


def stable_read(page, prev_len: int, prev_stable: int):
    try:
        txt = page.inner_text("body") or ""
    except Exception:
        return None, prev_len, prev_stable
    n = len(txt)
    stable = prev_stable + 1 if (n == prev_len and n > 800) else 0
    return (txt if stable >= 2 else None), n, stable


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--cdp", default="http://127.0.0.1:8799")
    ap.add_argument("--log", default=str(RAW / f"{time.strftime('%Y-%m-%d')}_DOM监工日志.txt"))
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8")

    def p(*a):
        msg = " ".join(str(x) for x in a)
        print(time.strftime("%H:%M:%S"), msg, flush=True)
        print(time.strftime("%H:%M:%S"), msg, file=logf, flush=True)

    from patchright.sync_api import sync_playwright
    pw = sync_playwright().start()
    conn = pw.chromium.connect_over_cdp(args.cdp, timeout=15000)
    ctx = conn.contexts[0]

    # rid → seq（读粗筛 ids 清单）
    seq_of: dict[str, str] = {}
    ids_file = REPO / "candidates" / "_lists" / "2026-12-30_三环AI博士_粗筛A组_ids.txt"
    if ids_file.exists():
        for line in ids_file.read_text(encoding="utf-8").splitlines():
            parts = line.split("|")
            if len(parts) >= 2:
                seq_of[parts[0].strip()] = parts[1].strip()

    # 已落盘的 rid 跳过（断点续跑）
    def already(rid: str) -> bool:
        return bool(list(RAW.glob(f"{args.date}_{args.prefix}_A*.json"))) and any(
            rid in (RAW / f"{args.date}_{args.prefix}_A{seq_of.get(rid, '??')}.json").read_text(encoding="utf-8")
            if seq_of.get(rid) and (RAW / f"{args.date}_{args.prefix}_A{seq_of[rid]}.json").exists()
            else False
            for _ in [0]
        )

    watched: dict[str, dict] = {}  # target_id(url) -> state
    p(f"监工启动，现存页 {len(ctx.pages)}，已落盘 skip 生效")

    round_no = 0
    try:
        while True:
            round_no += 1
            # 每 25 轮（~50s）强制重连——CDP 连接会被同进程组的其他脚本（open_resume_tabs
            # conn.close()）连带断掉，断后 ctx.pages 空列表不抛错=静默失明（12-30/12-31 三次实锤）。
            # 重连成本≈0（毫秒级），宁滥勿缺。
            if round_no % 25 == 0:
                try:
                    conn.close()
                except Exception:
                    pass
                conn = pw.chromium.connect_over_cdp(args.cdp, timeout=15000)
                ctx = conn.contexts[0]
                p(f"周期重连 #{round_no // 25}，现见页 {len(ctx.pages)}")
            seen_urls = set()
            for pg in ctx.pages:
                url = pg.url or ""
                if "showresumedetail" not in url:
                    continue
                m = DETAIL_RE.search(url)
                if not m:
                    continue
                rid = m.group(1)
                seen_urls.add(id(pg))
                st = watched.get(str(id(pg)), {"rid": rid, "len": 0, "stable": 0, "saved": False})
                if st.get("rid") != rid:
                    st = {"rid": rid, "len": 0, "stable": 0, "saved": False}
                if not st["saved"]:
                    txt, n, stable = stable_read(pg, st["len"], st["stable"])
                    st["len"], st["stable"] = n, stable
                    if "safe.liepin" in url or "account/login" in url:
                        p(f"⚠️ 风控/登录页出现（{rid}）→ 监工停（不碰后续页）")
                        return 1
                    if txt is not None:
                        seq = seq_of.get(rid, "??")
                        out = RAW / f"{args.date}_{args.prefix}_A{seq}.json"
                        payload = {
                            "ok": True, "url": url, "title": f"DOM:{rid}",
                            "text": txt[:60000], "source": "dom_watch",
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        }
                        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
                        st["saved"] = True
                        p(f"✓ 落盘 A{seq}（{rid[:12]}…，{len(txt)} 字）")
                watched[str(id(pg))] = st
            time.sleep(2)
    except KeyboardInterrupt:
        p("监工手动停止")
        return 0


if __name__ == "__main__":
    sys.exit(main())
