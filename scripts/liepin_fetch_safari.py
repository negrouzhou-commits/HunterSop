#!/usr/bin/env python3
"""Safari 猎聘简历详情串行采集器（统一走 liepin_pace 节奏与风控熔断）。

相对 /tmp 临时脚本的修复：
  - 节奏由 scripts/liepin_pace.py 的 LIEPIN_PACE 唯一定义（5–15s / 批≤8 / 每分钟≤10）
  - 不再「一次开 8 个标签再逐个激活」，改为单标签串行：一份请求 → 抽取 → 下一份
  - 每份页面先过 check_response()，命中 captcha/安全中心立即写 STOP 并停机
  - 每份成功即落盘，断点续跑自动跳过已抓 rid

用法（人工确认已过验证后执行）：
  python3 scripts/liepin_fetch_safari.py \
      --ids 案件/惠集_电气岗_AB档名单_2026-12-26.json \
      --out 案件/惠集_电气岗_AB档简历全文_2026-12-26.json \
      --window 43492
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from liepin_pace import CONSERVATIVE_PACE, PaceGuard, RiskControlError  # noqa: E402

DETAIL_URL = "https://h.liepin.com/resume/showresumedetail/?res_id_encode="
JS_EXTRACT = (
    'JSON.stringify({url:location.href,title:document.title,txt:document.body.innerText})'
)


def osa(code: str) -> str:
    r = subprocess.run(["osascript", "-e", code], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


class SafariDetailTab:
    """在指定窗口复用单个详情标签，避免突发批量开标签。"""

    def __init__(self, window_id: int):
        self.window_id = window_id
        self.tab_index = 2  # tab 1 保留给搜索/安全中心页
        self._ensure_tab()

    def _ensure_tab(self):
        n = int(osa(f"tell application \"Safari\" to get count of tabs of window id {self.window_id}"))
        if n < 2:
            osa(
                f'tell application "Safari"\n'
                f'set w to window id {self.window_id}\n'
                f'make new tab at end of tabs of w\n'
                f'end tell'
            )
            time.sleep(0.3)
        # 关掉第 2 个之后的标签，防止历史突发窗口残留
        osa(
            f'tell application "Safari"\n'
            f'set w to window id {self.window_id}\n'
            f'repeat with i from (count of tabs of w) to 3 by -1\n'
            f'  close tab i of w\n'
            f'end repeat\n'
            f'end tell'
        )

    def open(self, rid: str) -> dict:
        self._ensure_tab()  # 每份前自检：外部关掉 tab 2 时自动重建，避免中断后续
        url = DETAIL_URL + rid
        osa(
            f'tell application "Safari"\n'
            f'set w to window id {self.window_id}\n'
            f'set t to tab {self.tab_index} of w\n'
            f'set current tab of w to t\n'
            f'set URL of t to "{url}"\n'
            f'end tell'
        )
        # 轮询等待详情标题出现（正常为 NO.xxx），不额外发请求
        d = {}
        for _ in range(20):
            time.sleep(0.5)
            raw = osa(
                f'tell application "Safari" to do JavaScript "{JS_EXTRACT}" '
                f'in current tab of window id {self.window_id}'
            )
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                continue
            # 标题 NO.xxx 先于正文渲染；且 Safari 偶发残留上一位候选人的正文。
            # 必须同时满足：标题 NO. + 正文 >=300 字 + 简历编号与目标 rid 一致
            # （2026-12-27 实测修复：曾出现 f7ef8e... 串成 f1e88d... 正文）
            if "captcha" in str(d.get("url", "")):
                break
            txt = str(d.get("txt", ""))
            if (
                str(d.get("title", "")).startswith("NO.")
                and len(txt) >= 300
                and f"简历编号：{rid}" in txt
            ):
                break
        return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True, help="候选名单 JSON 数组（含 res_id）")
    ap.add_argument("--out", required=True, help="简历全文 dict JSON（断点续跑）")
    ap.add_argument("--window", type=int, required=True, help="Safari 窗口 id")
    ap.add_argument("--dry-run", action="store_true", help="仅打印节奏策略与待抓数量，不访问平台")
    ap.add_argument("--conservative", action="store_true",
                    help="风控解除后的保守节奏：20–40s/份、每批≤4、每分钟≤3")
    ap.add_argument("--limit", type=int, default=0,
                    help="本轮最多抓取份数（会话级上限，0=不限）；用于小批冒烟与分批推进")
    args = ap.parse_args()

    guard = PaceGuard(pace=CONSERVATIVE_PACE if args.conservative else None)
    print("[PACE]", guard.summary(), flush=True)

    ids = [r["res_id"] for r in json.load(open(args.ids, encoding="utf-8"))]
    data = json.load(open(args.out, encoding="utf-8")) if os.path.exists(args.out) else {}
    todo = [rid for rid in ids if rid not in data]
    if args.limit > 0:
        todo = todo[: args.limit]
    print(f"[TODO] 名单 {len(ids)}｜已抓 {len(data)}｜本轮待抓 {len(todo)}"
          f"（会话上限 {args.limit or '不限'}）", flush=True)
    if args.dry_run or not todo:
        return 0
    if guard.is_blocked():
        print("[BLOCKED] 仍处于熔断/冷却中，拒绝启动。先人工验证再 --clear", flush=True)
        return 2

    tab = SafariDetailTab(args.window)
    done_batch = 0
    for i, rid in enumerate(todo, 1):
        delay = guard.before_request()
        print(f"[{i}/{len(todo)}] wait {delay:.1f}s -> {rid}", flush=True)
        try:
            d = tab.open(rid)
        except Exception as e:
            print(f"  !! 打开失败 {str(e)[:120]}；停机（不继续发请求）", flush=True)
            return 3
        try:
            guard.check_response(d.get("url", ""), d.get("title", ""), d.get("txt", ""))
        except RiskControlError as e:
            print(str(e), flush=True)
            return 4
        if (
            not str(d.get("title", "")).startswith("NO.")
            or len(d.get("txt", "")) < 300
            or f"简历编号：{rid}" not in d.get("txt", "")
        ):
            print(
                f"  !! 非有效简历（title={d.get('title')!r}, len={len(d.get('txt', ''))}）；"
                f"停机待人工检查，不继续发请求",
                flush=True,
            )
            return 5
        data[rid] = d["txt"]
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        done_batch += 1
        if done_batch % guard.pace["batch_max"] == 0:
            print(f"  -- 已完成本批 {guard.pace['batch_max']} 份（累计 {len(data)}）", flush=True)

    print(f"[DONE] 本轮新增 {done_batch} 份，累计 {len(data)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
