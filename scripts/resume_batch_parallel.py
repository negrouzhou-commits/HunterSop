#!/usr/bin/env python3
"""并发细抓（跨平台版，macOS / Linux / Windows）。2026-12-28 由 resume_batch_parallel.sh 移植。

移植自 bash 版的机制（逐条对应，一个不少）：
  - N 个 worker 按行号取模分片；启动错峰（worker i 延迟 i*3 + 随机 0-5s）
  - 每 worker 独立随机间隔 10-15s（各自随机序列，不同步、无规律指纹）
  - 断点续跑: 已存在且三校验通过的文件跳过
  - 三校验: ok=true + text>500 + url 含 rid 且非登录页；不过=删档重抓
  - 风控/登录/崩溃错误: 写 STOP 文件 → 所有 worker 每份前检查即退
    （含 TargetClosedError/Connection closed/Browser closed——Chrome 渲染进程崩了
     继续发请求只会空转烧配额）
  - 成功即 closetab（只关自己的 rid，多进程安全）；--keep-open 时保留页面
    （2027-01-01 加：起因 B 组细抓后 30 分钟人工要复看同 5 人，"抓完即关+回头重开"
    = 同一页面两次平台访问。批量后要当场人工看的批次用 --keep-open）
  - ⚠️ hlc resume 自带节奏（resume_pace.json：最小间隔 30s+随机补齐 + 每日 150 上限 +
    冷却；账号日总量走 activity 分档闸门——敏感期 ≤25 / 常态爬坡档，硬顶 150）；
    并发数建议 ≤3，本脚本的 10-15s sleep 是兜底（hlc 内部 sleep 会叠加）
  - API 模式更省：不开标签页、不驻留不滚动，但仍走同一套节奏（resume_pace.json）

用法:
    python3 scripts/resume_batch_parallel.py <ids文件> <并发数> <输出前缀> [日期] [--api]
    Windows: py -3 scripts\resume_batch_parallel.py ...

  ids 文件: 每行 "rid|seq|描述"（来自 hlc_resume_ids.py gen，机器直拷）
  输出:     candidates/_raw/<日期>_<输出前缀>_A<seq>.json
  --api:    API 模式（不开页面、零渲染），需常驻浏览器在跑；失败自动回退页面模式

STOP 文件位置跨平台安全（tempfile.gettempdir()），也可用环境变量 HUNTER_STOP_FILE 覆盖。
hlc 命令解析：优先 hunter-cli/.venv 里的 hlc，其次 PATH 上的 hlc / hlc.exe / hlc.bat。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW = REPO_ROOT / "candidates" / "_raw"
BASE_URL = "https://h.liepin.com/resume/showresumedetail/?res_id_encode="

# 与 bash 版同源的错误分类：命中即置 STOP 全员终止（2026-12-26 扩充崩溃类）
STOP_PATTERN = re.compile(
    r"风控|验证码|未登录|账号|停止记录|"
    r"TargetClosedError|Connection closed|Browser closed|"
    r"browser has been closed|Target page.*closed"
)


def stop_file_path(prefix: str) -> Path:
    env = os.environ.get("HUNTER_STOP_FILE")
    if env:
        return Path(env)
    return Path(tempfile.gettempdir()) / f"resume_stop_{prefix}"


def find_hlc() -> str:
    """定位 hlc 可执行：venv 优先，其次 PATH（Windows 下 hlc.exe/hlc.bat 也认）。"""
    venv_hlc = REPO_ROOT / "hunter-cli" / ".venv"
    candidates: list[Path] = []
    if os.name == "nt":
        candidates += [
            venv_hlc / "Scripts" / "hlc.exe",
            venv_hlc / "Scripts" / "hlc.bat",
        ]
    else:
        candidates += [venv_hlc / "bin" / "hlc"]
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which("hlc")
    if found:
        return found
    return "hlc"  # 最后让 PATH 自己报错


def hlc_env() -> dict:
    """给 hlc 子进程补 PYTHONPATH（bin/hlc 启动器自己会做，直接调 venv python 时需要）。"""
    env = dict(os.environ)
    pp = str(REPO_ROOT / "hunter-cli")
    env["PYTHONPATH"] = pp if not env.get("PYTHONPATH") else pp + os.pathsep + env["PYTHONPATH"]
    return env


def valid_one(out: Path, rid: str) -> bool:
    """三校验：ok=true + text>500 + url 含 rid 且非登录页。"""
    if not out.is_file():
        return False
    try:
        d = json.loads(out.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError):
        return False
    url = d.get("url") or ""
    return (
        bool(d.get("ok"))
        and len(d.get("text") or "") > 500
        and rid in url
        and "account/login" not in url
    )


def log(wid: int, msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    print(f"[w{wid}] {ts} {msg}", flush=True)


def raw_filename(out_date: str, prefix: str, seq: str) -> str:
    """raw 落盘命名契约：<日期>_<前缀>_A<纯数字序号>.json（对端：convert_raw_to_txt.SEQ_RE）。

    2026-12-30 抽出为函数并由 test_seam_contracts 钉死——生产者与消费者的命名约定
    谁改谁炸（当天 _AA01 静默跳过事故的防复发）。"""
    return f"{out_date}_{prefix}_A{seq}.json"


def parse_ids_lines(lines) -> tuple[list, "str | None"]:
    """ids 文件解析：合法行 → [(rid, seq, 描述)]；序号非纯数字 → ([], 错误消息)。

    2026-12-30 防复发：序号必须纯数字（文件名约定 _A<digits>），字母前缀（如 A01）
    会穿透成 _AA01 让 convert_raw_to_txt 静默跳过——在源头 fail fast。"""
    rows: list[tuple[str, str, str]] = []
    for line in lines:
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) >= 2 and parts[1].strip() and not parts[1].strip().isdigit():
            return [], f"ids 序号必须是纯数字（如 01），收到 {parts[1]!r}（行：{line[:60]}…）"
        if len(parts) >= 3:
            rows.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
        else:
            rows.append((parts[0].strip(), parts[1].strip(), ""))
    return rows, None


def worker(wid: int, rows: list[tuple[str, str, str]], n_workers: int, api: bool,
           stop_file: Path, hlc: str, close_after: bool = False) -> None:
    """单 worker：取模分片（i % N == wid % N），错峰启动，随机间隔。"""
    # 启动错峰：worker i 延迟 i*3 + 随机 0-5s（与 bash 版一致， RANDOM%6）
    time.sleep(wid * 3 + random.randint(0, 5))
    for i, (rid, seq, desc) in enumerate(rows):
        if i % n_workers != wid % n_workers:
            continue
        if stop_file.exists():
            print(f"[w{wid}] STOP 文件出现，退出", flush=True)
            return
        out = RAW / raw_filename(args_date, prefix, seq)
        if valid_one(out, rid):
            continue
        if out.exists():
            out.unlink(missing_ok=True)  # 三校验不过=删档重抓
        log(wid, f"[{seq}] {desc}")
        err_file = Path(tempfile.gettempdir()) / f"resume_err_w{wid}.txt"
        cmd = [hlc, "resume", "--json"]
        if api:
            cmd.append("--api")
        cmd.append(f"{BASE_URL}{rid}")
        with open(out, "wb") as fo, open(err_file, "wb") as fe:
            try:
                # 2026-12-29：加超时——hlc resume 挂起时曾让批处理空转 40 分钟（audit B-4）。
                # 上限 180s：hlc 内部含 30-90s 节奏 + 页面渲染，正常 <120s；超时=当次失败（可断点续跑）。
                proc = subprocess.run(cmd, stdout=fo, stderr=fe, env=hlc_env(), timeout=180)
            except subprocess.TimeoutExpired:
                proc = None
                log(wid, f"!! [{seq}] hlc resume 超时 180s（挂起杀掉，断点续跑可重试）")
        out_text = ""
        try:
            out_text = out.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        err_text = ""
        try:
            err_text = err_file.read_text(encoding="gbk" if os.name == "nt" else "utf-8",
                                          errors="replace")
        except OSError:
            pass
        if proc is None or proc.returncode != 0 or not valid_one(out, rid):
            log(wid, f"!! [{seq}] 失败: {err_text[-200:]} {out_text[:200]}")
            if STOP_PATTERN.search(out_text) or STOP_PATTERN.search(err_text):
                log(wid, "!! 命中风控/登录/崩溃类错误 → 置 STOP，全员终止")
                stop_file.write_text(
                    f"{time.strftime('%F %T')} w{wid} seq={seq}\n", encoding="utf-8")
                return
        else:
            if not api and close_after:  # API 模式不开页面；默认保留，--close-after 才关
                try:
                    subprocess.run([hlc, "closetab", rid], capture_output=True,
                                   env=hlc_env(), timeout=30)
                except subprocess.TimeoutExpired:
                    log(wid, f"!! [{seq}] closetab 超时 30s（忽略，不阻塞批次）")
        # 每 worker 独立随机间隔 10-15s（配合 hlc 内部 30-90s 节奏，外层兜底）
        time.sleep(random.randint(10, 15))


def main() -> int:
    global args_date, prefix
    ap = argparse.ArgumentParser(description="并发细抓（跨平台版）")
    ap.add_argument("ids_file")
    ap.add_argument("workers", type=int, nargs="?", default=3)
    ap.add_argument("prefix")
    ap.add_argument("day", nargs="?", default=None, help="日期（默认今天，%%F 即 YYYY-MM-DD）")
    ap.add_argument("--api", action="store_true", help="API 模式（需常驻浏览器在跑）")
    ap.add_argument("--close-after", action="store_true",
                    help="细抓成功后即关标签页（超大批量 >30 人防堆积——车泰斗 67 人案内存教训；"
                    "默认保留供人工复看/评分工作台）")
    ap.add_argument("--keep-open", action="store_true",
                    help="强制保留全部标签页（覆盖 >20 人自动关页规则，内存自负）")
    a = ap.parse_args()

    ids_path = Path(a.ids_file)
    if not ids_path.is_absolute():
        ids_path = REPO_ROOT / ids_path
    if not ids_path.is_file():
        print(f"ids 文件不存在: {ids_path}", file=sys.stderr)
        return 2

    rows, parse_err = parse_ids_lines(ids_path.read_text(encoding="utf-8").splitlines())
    # 批量大小自动切换（2027-01-01 机器判定，不靠人记）：>20 人自动抓完即关
    # （车泰斗 67 人案内存教训），≤20 人默认保留（复看工作台）；--keep-open 显式覆盖。
    if len(rows) > 20 and not a.keep_open and not a.close_after:
        a.close_after = True
        print(f"⚠️ 批量 {len(rows)} 人 >20：自动启用抓完即关（内存保护）。"
              f"要保留复看用 --keep-open（内存自负）", file=sys.stderr)
    if parse_err:
        print(parse_err, file=sys.stderr)
        return 2
    if not rows:
        print("ids 文件为空（每行应为 rid|seq|描述）", file=sys.stderr)
        return 2

    global_vals = {"date": a.day or date.today().isoformat()}
    args_date = global_vals["date"]
    prefix = a.prefix
    n = max(1, a.workers)

    stop_file = stop_file_path(a.prefix)
    if stop_file.exists():
        stop_file.unlink(missing_ok=True)
    RAW.mkdir(parents=True, exist_ok=True)
    hlc = find_hlc()

    import threading
    threads = [threading.Thread(target=worker,
                                args=(w, rows, n, a.api, stop_file, hlc, a.close_after), daemon=False)
               for w in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 汇总（与 bash 版同口径）
    ok = sum(1 for rid, seq, _ in rows if valid_one(RAW / raw_filename(args_date, prefix, seq), rid))
    print(f"== 完成: valid {ok}/{len(rows)}"
          f"（STOP={'yes' if stop_file.exists() else 'no'}）；"
          f"不足的直接重跑本脚本断点续抓", flush=True)
    if ok == 0 and rows:
        # 零产出=失败（2026-12-30 两周复盘 R1）：全零不许退出码 0 静默溜走
        print("ERROR: 本批 0 份有效——全是失败/跳过。先查上面的失败原因"
              "（风控 STOP / hlc 挂起 / ids 契约），查清根因再断点续跑，不要盲目重试", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
