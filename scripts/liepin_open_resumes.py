#!/usr/bin/env python3
"""按节奏策略在 Safari 逐个打开简历详情页供人工查看（保留标签，不关闭）。

与 liepin_fetch_safari.py 的区别：本脚本用途是「在浏览器里打开给人看」，
每份各占一个标签且保留；仍强制走 liepin_pace 的 5–15s 间隔、每分钟 ≤10 与
captcha 熔断，遇风控立即停机。

用法：
  python3 scripts/liepin_open_resumes.py \
      --scores 案件/惠集_电气岗_阶段3打分明细_2026-12-26.json \
      --min-score 75 --batch-size 10 --window 43492
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from liepin_pace import PaceGuard, RiskControlError  # noqa: E402

DETAIL_URL = "https://h.liepin.com/resume/showresumedetail/?res_id_encode="


def osa(code: str) -> str:
    r = subprocess.run(["osascript", "-e", code], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def tab_urls(window_id: int) -> list[str]:
    raw = osa(f"tell application \"Safari\" to get URL of every tab of window id {window_id}")
    return [x.strip() for x in raw.split(",") if x.strip().startswith("http")]


def open_one(window_id: int, rid: str) -> dict:
    url = DETAIL_URL + rid
    # 关键：make new tab 后 Safari 不一定把 current tab 切到新标签，
    # 必须显式绑定新标签对象 t，否则 URL 会覆盖已有标签、新增的是空白标签。
    osa(
        f'tell application "Safari"\n'
        f'set w to window id {window_id}\n'
        f'make new tab at end of tabs of w\n'
        f'set t to tab (count of tabs of w) of w\n'
        f'set URL of t to "{url}"\n'
        f'set current tab of w to t\n'
        f'end tell'
    )
    d = {}
    for _ in range(12):
        time.sleep(0.5)
        raw = osa(
            f'tell application "Safari" to do JavaScript '
            f'"JSON.stringify({{url:location.href,title:document.title}})" '
            f'in current tab of window id {window_id}'
        )
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if str(d.get("title", "")).startswith("NO.") or "captcha" in str(d.get("url", "")).lower():
            break
    return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scores", required=True, help="打分明细 JSON 数组")
    ap.add_argument("--min-score", type=int, default=75)
    ap.add_argument("--batch-size", type=int, default=10, help="每批打开份数（本次覆盖默认 ≤8）")
    ap.add_argument("--interval", default=None, help="覆盖详情间隔，格式 下限,上限（秒），如 10,20")
    ap.add_argument("--window", type=int, required=True)
    ap.add_argument("--log", default="/tmp/hj_elec_open_log.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pace = {"batch_max": args.batch_size}
    if args.interval:
        lo, hi = (int(x) for x in args.interval.split(","))
        pace["detail_interval"] = (lo, hi)
    guard = PaceGuard(pace=pace)
    print("[PACE]", guard.summary(), f"｜本轮批次大小 {args.batch_size}，逐个串行打开", flush=True)

    scores = json.load(open(args.scores, encoding="utf-8"))
    targets = [x for x in scores if x["total"] >= args.min_score]
    targets.sort(key=lambda x: (-x["total"], -(x["yrs"] or 0)))
    log = json.load(open(args.log, encoding="utf-8")) if os.path.exists(args.log) else {}

    already_in_browser = set()
    if not args.dry_run:
        already_in_browser = {
            u.split("res_id_encode=")[-1] for u in tab_urls(args.window) if "res_id_encode=" in u
        }
    todo = [
        x for x in targets
        if x["res_id"] not in log and x["res_id"] not in already_in_browser
    ]
    print(
        f"[TODO] ≥{args.min_score}分共 {len(targets)} 人｜已打开 {len(log)}｜"
        f"浏览器中已存在 {len(already_in_browser)}｜本轮待开 {len(todo)}",
        flush=True,
    )
    if args.dry_run or not todo:
        return 0
    if guard.is_blocked():
        print("[BLOCKED] 熔断/冷却中，拒绝启动；先人工验证再 --clear", flush=True)
        return 2

    for i, x in enumerate(todo, 1):
        rid = x["res_id"]
        delay = guard.before_request()
        print(
            f"[{i}/{len(todo)}] 批{(i-1)//args.batch_size+1} wait {delay:.1f}s | "
            f"{x['total']}分 {x['name'] or '**'} · {x['comp']} · {x['title'][:18]}",
            flush=True,
        )
        before_urls = tab_urls(args.window)
        try:
            d = open_one(args.window, rid)
        except Exception as e:
            print(f"  !! 打开失败：{str(e)[:120]}；立即停机", flush=True)
            return 3
        try:
            guard.check_response(d.get("url", ""), d.get("title", ""), "")
        except RiskControlError as e:
            print(str(e), flush=True)
            return 4
        if not str(d.get("title", "")).startswith("NO."):
            print(
                f"  !! 非有效简历页 title={d.get('title')!r} url={d.get('url')!r}；停机待人工检查",
                flush=True,
            )
            return 5
        # 硬校验：必须真的新增了独立标签，且既有标签 URL 一律未变
        after_urls = tab_urls(args.window)
        if (len(after_urls) != len(before_urls) + 1
                or after_urls[:-1] != before_urls
                or rid not in after_urls[-1]):
            print(
                f"  !! 新标签校验失败（before={len(before_urls)}, after={len(after_urls)}, "
                f"last={after_urls[-1][:80]!r}）；立即停机，不写日志",
                flush=True,
            )
            return 6
        log[rid] = {
            "name": x["name"], "score": x["total"], "comp": x["comp"],
            "title": x["title"], "opened_at": datetime.now().isoformat(timespec="seconds"),
        }
        json.dump(log, open(args.log, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if i % args.batch_size == 0 or i == len(todo):
            print(f"  == 第 {(i-1)//args.batch_size+1} 批完成，累计已开 {i}/{len(todo)}", flush=True)

    print("[DONE] 全部打开完成", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
