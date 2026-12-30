"""配置加载：hlc/config/hliepin.json（接口/选择器全部外置，改版改配置不改代码）"""

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = BASE_DIR / "state"
PROFILE_DIR = STATE_DIR / "profile"
CONFIG_PATH = BASE_DIR / "config" / "hliepin.json"

DEFAULTS = {
    "base_url": "https://h.liepin.com",
    "login_url": "https://h.liepin.com/account/login",
    "search": {
        "page": "https://h.liepin.com/",
        "input_selectors": [
            "input[placeholder*='搜索']",
            "input[placeholder*='关键字']",
            "input[placeholder*='关键词']",
            "input[type='text']",
        ],
        "card_selectors": [
            "[class*='candidate']",
            "[class*='resume-item']",
            "[class*='talent'] li",
            "[class*='search-result'] li",
        ],
        "api_patterns": ["search", "candidate", "resume", "talent", "recommend"],
        "wait_results_s": 8,
    },
    "pace": {"min_delay_s": 0.6, "max_delay_s": 1.8, "search_min_interval_s": 15,
             "batch_rest_every": 3, "batch_rest_min_s": 360, "batch_rest_max_s": 720,
             "captcha_backoff_min_s": 1800, "captcha_backoff_max_s": 3600},
    "limits": {"max_interactive_logins_per_24h": 3, "login_timeout_s": 180},
}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    user_cfg = {}
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"警告: 配置文件解析失败，使用默认值：{e}")
    return deep_merge(DEFAULTS, user_cfg)


def state_path(name: str) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR / name


def read_state_json(name: str, default):
    """读状态（2026-12-29 加共享锁：与 write 的独占锁配合，把并发 read-modify-write
    窗口串行化——audit B-12 的 lost update 根治）。"""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    p = state_path(name)
    if not p.exists():
        return default
    if fcntl:
        tl, flock_fd, _ = _state_lock(name)
        tl.acquire()
        try:
            fcntl.flock(flock_fd.fileno(), fcntl.LOCK_SH)
        except OSError:
            pass
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default
        finally:
            try:
                fcntl.flock(flock_fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            tl.release()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


_STATE_LOCKS: dict = {}
import threading as _threading


def _state_lock(name: str):
    """双层锁（audit B-12 根治）：同进程多线程用 threading.Lock（flock 同进程不互斥），
    跨进程用 flock（独立锁文件，替换数据文件时锁不失效）。Windows 无 fcntl → 只剩进程内锁。"""
    import fcntl
    key = str(state_path(name))
    if key not in _STATE_LOCKS:
        lock_path = Path(str(state_path(name)) + ".lock")
        _STATE_LOCKS[key] = (_threading.Lock(), open(lock_path, "a"), lock_path)
    return _STATE_LOCKS[key]  # (threading.Lock, flock fd, path)


def write_state_json(name: str, data) -> None:
    """原子写 + 双层锁（同进程 threading.Lock + 跨进程 flock；2026-12-29 audit B-12 修复）。
    写临时文件（pid+线程 id 唯一）后 os.replace 原子替换，崩溃不留半截 JSON。"""
    import os as _os
    try:
        import fcntl
    except ImportError:
        fcntl = None  # Windows：退化为进程内锁 + 原子替换
    tl, flock_fd, _ = _state_lock(name)
    tl.acquire()
    if fcntl:
        try:
            fcntl.flock(flock_fd.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass
    try:
        target = state_path(name)
        tmp = target.with_suffix(f".json.{_os.getpid()}-{_threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        _os.replace(tmp, target)
    finally:
        if fcntl:
            try:
                fcntl.flock(flock_fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        tl.release()



def update_state_json(name: str, updater, default=None):
    """带锁的 read-modify-write 原语（2026-12-29 audit B-12/P1 根治）。
    updater(dict) -> dict 在锁内执行；跨进程安全（flock 覆盖整个读改写窗口）。
    pace/count/activity 类「计数器/节流」状态一律改用本函数，禁止裸 read+write。"""
    import os as _os
    try:
        import fcntl
    except ImportError:
        fcntl = None
    tl, flock_fd, _ = _state_lock(name)
    tl.acquire()
    if fcntl:
        flock_fd.seek(0)
        try:
            fcntl.flock(flock_fd.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass
    try:
        target = state_path(name)
        data = default if default is not None else {}
        if target.exists():
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 损坏文件按 default 重置
                data = default if default is not None else {}
        data = updater(data)
        tmp = target.with_suffix(f".json.{_os.getpid()}-{_threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        _os.replace(tmp, target)
        return data
    finally:
        if fcntl:
            try:
                fcntl.flock(flock_fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        tl.release()
