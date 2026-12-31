from typing import Optional

"""常驻浏览器守护：一个长期开着的 Chrome，命令经 CDP 复用，不再每次冷启动。

设计（2026-12-19，应用户要求从「每命令一开关」改为常驻模式）：
- `hlc daemon start` 后台直接拉起系统 Chrome：同一持久 profile（登录态共享）+ CDP 端口
- browser.open_browser() 优先 connect_over_cdp 复用常驻浏览器；守护不在则回退老逻辑
- 用户手动关掉 Chrome 窗口 = 守护进程检测到退出，自动清 daemon.json
- 由真人启动的 Chrome 零自动化指纹，反检测属性优于 Playwright 拉起
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime

from . import config
from .browser import find_system_chrome

CDP_PORT = int(os.environ.get("HLC_CDP_PORT", "8799"))
# 双平台端口分离（2026-12-31 方案阶段一①）：同机可同时跑两个平台的常驻浏览器，
# 各用各的 profile 与登录态；HLC_CDP_PORT 环境变量仍可覆盖（--serve 子进程传递用）。
CDP_PORT_LIEPIN = CDP_PORT
CDP_PORT_LINKEDIN = int(os.environ.get("HLC_CDP_PORT_LINKEDIN", "8798"))


def cdp_port() -> int:
    """当前平台的 CDP 端口（liepin=8799 / linkedin=8798）。"""
    return CDP_PORT_LINKEDIN if config.current_platform() == "linkedin" else CDP_PORT_LIEPIN


def _ensure_platform_from_env() -> None:
    """--serve 子进程没有继承 CLI 的 --platform 参数（进程内状态不跨进程）。

    父进程 start() 把平台写进 HLC_PLATFORM 环境变量传给子进程；
    子进程在 serve() 开头调本函数恢复平台上下文。
    """
    env_p = os.environ.get("HLC_PLATFORM", "").strip().lower()
    if env_p and env_p != config.current_platform():
        config.set_platform(env_p)


def _daemon_file():
    return config.state_path("daemon.json")


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def status() -> dict:
    f = _daemon_file()
    if not f.exists():
        return {"running": False}
    try:
        info = json.loads(f.read_text())
    except Exception:  # noqa: BLE001
        f.unlink(missing_ok=True)
        return {"running": False}
    port_ok = _port_open(info.get("port", cdp_port()))
    daemon_alive = _pid_alive(info.get("daemon_pid"))
    # 2026-12-31：包装进程退出但 Chrome 仍在（端口开着、登录态在）时也算常驻——
    # 否则会误判为「无常驻」去拉新浏览器，与旧 Chrome 抢同一 profile 而失败
    ok = port_ok and (daemon_alive or _pid_alive(info.get("chrome_pid")))
    if not ok:
        f.unlink(missing_ok=True)  # 残局清理：Chrome 被关/守护被杀
        return {"running": False, "stale_cleaned": True}
    return {"running": True, "port": info["port"],
            "daemon_pid": info.get("daemon_pid") if daemon_alive else None,
            "chrome_pid": info.get("chrome_pid"), "started_at": info.get("started_at")}


def start() -> dict:
    cur = status()
    if cur.get("running"):
        return {"ok": True, "message": f"常驻浏览器已在运行（端口 {cur['port']}）", **cur}
    chrome = find_system_chrome()
    if not chrome:
        return {"ok": False, "error": "未找到系统 Chrome/Chromium/Edge"}
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    log = open(config.state_path("daemon.log"), "ab")  # noqa: SIM115  # 交给子进程的长期日志句柄
    port = cdp_port()
    subprocess.Popen(
        [sys.executable, "-m", "hlc.daemon", "--serve"],
        start_new_session=True, stdout=log, stderr=log,
        env={**os.environ, "HLC_CDP_PORT": str(port), "HLC_PLATFORM": config.current_platform()},
    )
    for _ in range(20):  # 最多等 20s 起端口
        time.sleep(1)
        if _port_open(port):
            break
    cur = status()
    if cur.get("running"):
        return {"ok": True, "message": f"常驻浏览器已启动（端口 {port}，平台 {config.current_platform()}，窗口保持打开，登录一次长期复用）", **cur}
    return {"ok": False, "error": "守护进程未能在 20s 内就绪，查看 state/<platform>/daemon.log"}


def stop() -> dict:
    cur = status()
    if not cur.get("running"):
        return {"ok": True, "message": "常驻浏览器未在运行"}
    for pid in (cur.get("daemon_pid"), cur.get("chrome_pid")):
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    for _ in range(10):
        if not _port_open(cur["port"]):
            break
        time.sleep(1)
    _daemon_file().unlink(missing_ok=True)
    return {"ok": True, "message": "常驻浏览器已关闭"}


def restart() -> dict:
    stop()
    time.sleep(1)
    return start()


def serve() -> int:
    """守护主体：独立进程运行；拉起 Chrome 并守到它退出。"""
    _ensure_platform_from_env()  # 平台上下文跨进程恢复（--platform 不传环境变量）
    chrome = find_system_chrome()
    if not chrome:
        print("未找到系统 Chrome", file=sys.stderr)
        return 1
    cfg = config.load_config()
    port = cdp_port()
    args = [
        chrome,
        f"--user-data-dir={config.PROFILE_DIR}",
        f"--remote-debugging-port={port}",
        "--start-maximized",
        "--no-first-run",
        "--no-default-browser-check",
        cfg.get("base_url", "https://h.liepin.com/"),
    ]
    print(f"[daemon] 启动 Chrome：端口 {port}，平台 {config.current_platform()}，profile={config.PROFILE_DIR}", file=sys.stderr)
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _daemon_file().write_text(json.dumps({
        "daemon_pid": os.getpid(), "chrome_pid": proc.pid, "port": port,
        "platform": config.current_platform(),
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }))
    print(f"[daemon] Chrome pid={proc.pid}；关闭窗口即守护退出", file=sys.stderr)

    def _on_term(signum, frame):
        try:
            proc.terminate()
        except OSError:
            pass
    signal.signal(signal.SIGTERM, _on_term)
    try:
        while proc.poll() is None:
            time.sleep(2)
    except KeyboardInterrupt:
        proc.terminate()
    finally:
        _daemon_file().unlink(missing_ok=True)
        print("[daemon] Chrome 已退出，守护结束", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        raise SystemExit(serve())
    print(__doc__)
