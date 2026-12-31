#!/usr/bin/env python3
"""并行结构化 runner：pd151_profile_runner.py 的并发版。

细抓 → convert_raw_to_txt → **本脚本（并行 batch_api.py）** → postprocess → split_batches → match-scorer。
结构化是无风控的纯 API 环节（haiku），并行安全；真正的瓶颈（hlc resume 风控节奏）不受影响。

断点续跑语义与串行版一致：
- 输入：candidates/_txt/*.txt（convert_raw_to_txt.py 产出，含 res_id_encode 头）
- 已结构化判定：candidates/*.md frontmatter 含同 res_id_encode
- 成功：txt 挪到 candidates/_txt_done/
- 失败：重试 1 次后跳过记录，可反复重跑

用法:
    python3 scripts/profile_runner_parallel.py [--workers 4] [--model claude-haiku-5-5] [--env server/.env]

env 需已 source（或脚本自动 source server/.env）：ANTHROPIC_API_KEY 或 ANTHROPIC_BASE_URL+ANTHROPIC_AUTH_TOKEN
"""
import argparse
import concurrent.futures
import glob
import os
import re
import subprocess
import sys
import threading
import time

# venv python 路径按平台选：POSIX 是 bin/python，Windows 是 Scripts\python.exe
_VENV_PY = ('server/.venv/Scripts/python.exe' if os.name == 'nt'
            else 'server/.venv/bin/python')
PY = _VENV_PY if os.path.exists(_VENV_PY) else ('server/.venv/bin/python'
                                                if os.path.exists('server/.venv/bin/python')
                                                else _VENV_PY)
BATCH = 'skills/candidate-profile/scripts/batch_api.py'
TXT = 'candidates/_txt'
DONE = 'candidates/_txt_done'
os.makedirs(DONE, exist_ok=True)

_print_lock = threading.Lock()


def _log(msg: str) -> None:
    with _print_lock:
        print(msg, flush=True)


def _load_env(path: str) -> None:
    """source .env 风格文件到 os.environ（不覆盖已存在的）。"""
    if not os.path.exists(path):
        return
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _require_env() -> None:
    """凭据硬校验（2026-12-30 两周复盘 R1/R3）：env 缺凭据时在启动前炸出来，
    不许静默跑空批——三环案 --env 指错文件曾 14/14 全败（nginx HTML 错误页）才被发现。"""
    has_key = bool(os.environ.get('ANTHROPIC_API_KEY'))
    has_gateway = (bool(os.environ.get('ANTHROPIC_BASE_URL'))
                   and bool(os.environ.get('ANTHROPIC_AUTH_TOKEN')))
    if not (has_key or has_gateway):
        print('ERROR: 缺少 API 凭据——--env 文件不存在或没写全。'
              '需要 ANTHROPIC_API_KEY，或 ANTHROPIC_BASE_URL+ANTHROPIC_AUTH_TOKEN（三环案教训：'
              'env 路径抄错会静默跑空整批，先核对文件再跑）', file=sys.stderr)
        sys.exit(2)


def _preflight(model: str, timeout: int = 30) -> None:
    """最小 API 预检（2026-12-30 三环案教训③：批量前先一发最小请求验网关）。
    402=欠费、504/HTML=网关不对——当场炸出，不许 14/14 全败后才发现。"""
    import json as _json
    import urllib.error
    import urllib.request
    base = os.environ.get('ANTHROPIC_BASE_URL', 'https://api.anthropic.com').rstrip('/')
    url = base + '/v1/messages'
    token = os.environ.get('ANTHROPIC_AUTH_TOKEN')
    key = os.environ.get('ANTHROPIC_API_KEY')
    headers = {'content-type': 'application/json', 'anthropic-version': '2023-06-01'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    elif key:
        headers['x-api-key'] = key
    body = _json.dumps({'model': model, 'max_tokens': 1,
                        'messages': [{'role': 'user', 'content': 'ping'}]}).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            _log(f'preflight ✓ {url} (HTTP {resp.status})')
    except urllib.error.HTTPError as e:
        detail = (e.read() or b'')[:200].decode('utf-8', 'replace')
        print(f'ERROR: preflight 失败 HTTP {e.code} {url}\n  {detail}\n'
              f'  402=欠费；404/HTML=网关不对或模型名错——先修 --env/--model 再批量'
              f'（三环案教训③）。跳过预检用 --no-preflight。', file=sys.stderr)
        sys.exit(2)
    except Exception as e:  # noqa: BLE001
        print(f'ERROR: preflight 连不上 {url}: {type(e).__name__}: {e}'
              f'——先修 env/网络再批量（跳过用 --no-preflight）。', file=sys.stderr)
        sys.exit(2)


def rids_with_profile(pattern: str = 'candidates/*.md') -> set:
    """扫已结构化 md 的 res_id_encode（frontmatter 头 900 字符内）。"""
    s = set()
    for md in glob.glob(pattern):
        try:
            head = open(md, encoding='utf-8').read(900)
        except OSError:
            continue
        m = re.search(r'res_id_encode[=:]\s*([0-9A-Za-z]{20,})', head)
        if m:
            s.add(m.group(1))
    return s


def txt_rid(path: str) -> str:
    try:
        head = open(path, encoding='utf-8').read(300)
    except OSError:
        return ''
    m = re.search(r'res_id_encode: (\S+)', head)
    return m.group(1) if m else ''


def process_one(tf: str, idx: int, total: int, model: str, timeout: int) -> tuple[str, bool, str]:
    """单份 txt → batch_api.py subprocess。返回 (txt路径, ok, 备注)。"""
    rid = txt_rid(tf)
    base = os.path.basename(tf)
    ok = False
    note = ''
    for attempt in (1, 2):
        t0 = time.time()
        try:
            cmd = [PY, BATCH, tf, '--out', 'candidates', '--model', model]
            # 2026-12-30 三环案 A11 修：客户端超时透传（此前写死 120s，长简历必死）。
            # 客户端拿 90% 预算，留 10% 给后置加工，避免 runner 计时器先杀掉进程。
            cmd += ['--timeout', str(max(120, int(timeout * 0.9)))]
            if rid:
                cmd += ['--rid', rid]
            r = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
            if r.returncode == 0 and '✓' in r.stdout:
                ok = True
                note = f'{time.time()-t0:.0f}s'
                break
            note = f'attempt{attempt} rc={r.returncode} {r.stdout[-150:]} {r.stderr[-150:]}'
        except subprocess.TimeoutExpired:
            note = f'attempt{attempt} TIMEOUT {timeout}s'
        _log(f'  [{idx}/{total}] {base} {note}')
    return tf, ok, note


def main() -> None:
    ap = argparse.ArgumentParser(description='并行结构化 runner（batch_api.py 并发封装）')
    ap.add_argument('--workers', type=int, default=4, help='并发数（默认 4；API 限流时降到 2-3）')
    ap.add_argument('--model', default='claude-haiku-5-5', help='模型（默认 claude-haiku-5-5）')
    ap.add_argument('--timeout', type=int, default=240, help='单份超时秒（默认 240）')
    ap.add_argument('--env', default='server/.env', help='env 文件（默认 server/.env）')
    ap.add_argument('--glob', default='candidates/*.md', help='已结构化判定的 md glob')
    ap.add_argument('--no-preflight', action='store_true',
                    help='跳过批量前的最小 API 预检（默认开）')
    args = ap.parse_args()

    _load_env(args.env)
    _require_env()
    if not args.no_preflight:
        _preflight(args.model)

    done_rids = rids_with_profile(args.glob)
    todo = [t for t in sorted(glob.glob(f'{TXT}/*.txt')) if txt_rid(t) not in done_rids]
    _log(f'todo {len(todo)} (已结构化 {len(done_rids)} rid, workers={args.workers}, model={args.model})')
    if not todo:
        _log('DONE: nothing to do')
        return 0

    fails = []
    total = len(todo)
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(process_one, tf, i + 1, total, args.model, args.timeout): tf
                for i, tf in enumerate(todo)}
        for fut in concurrent.futures.as_completed(futs):
            tf, ok, note = fut.result()
            if ok:
                dst = os.path.join(DONE, os.path.basename(tf))
                try:
                    os.rename(tf, dst)
                except OSError as e:
                    _log(f'  ✗ rename 失败 {tf}: {e}')
                    fails.append(tf)
                    continue
                _log(f'  [{total}] ✓ {os.path.basename(tf)} → _txt_done ({note})')
            else:
                fails.append(tf)
                _log(f'  [{total}] ✗ {os.path.basename(tf)} 两次失败，跳过（{note}）')

    elapsed = time.time() - t_start
    _log(f'DONE: 成功 {total - len(fails)}/{total}，失败 {len(fails)}，耗时 {elapsed:.0f}s ({elapsed/max(total-len(fails),1):.0f}s/份)')
    if fails:
        _log(f'fails={fails}')
    if len(fails) == total:
        # 零产出=失败（2026-12-30 两周复盘 R1）：全败不许退出码 0 静默溜走
        print('ERROR: 本批全失败——先看 fails 与 preflight/网关，查清根因再重试，不要盲目重跑', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
