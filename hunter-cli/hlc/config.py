"""配置加载：hlc/config/hliepin.json + hlinkedin.json（接口/选择器全部外置，改版改配置不改代码）

2026-12-31 双平台化（docs/LinkedIn适配设计方案_2026-12-31.md 阶段一①）：
- `--platform liepin|linkedin`（CLI 顶层参数）→ set_platform() 设平台上下文；
- load_config / state_path / PROFILE_DIR / CONFIG_PATH 按当前平台分流；
- state 分账：state/<platform>/ 子目录（存量 liepin 账本首次访问自动迁移，会计不丢账）；
- profile 分离：state/profile-liepin/ 与 state/profile-linkedin/（两个独立登录态）。
未调 set_platform 时默认 liepin——存量命令零改动兼容。
"""

import json
import shutil
from typing import Optional

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = BASE_DIR / "state"

VALID_PLATFORMS = ("liepin", "linkedin")
# 模块级平台上下文（CLI 进程内单线程使用；测试可 set_platform 切换）
_current_platform = "liepin"


def set_platform(p: str) -> None:
    """设置当前平台上下文（cli.py 在解析 --platform 后立即调用）。"""
    global _current_platform
    p = (p or "").strip().lower()
    if p not in VALID_PLATFORMS:
        raise ValueError(f"未知平台 {p!r}（可选：{'/'.join(VALID_PLATFORMS)}）")
    _current_platform = p


def current_platform() -> str:
    return _current_platform


def _legacy_state_migrate() -> None:
    """存量单账本 → state/liepin/ 一次性迁移（旧文件还在顶层且新目录还没建时执行）。

    会计不丢账（#9 教训）：risk/activity/pace/count 全套迁走；daemon.json 不迁
    （旧 daemon 进程的 profile 路径仍指 state/profile/，由用户显式 daemon stop 后重建）。
    """
    top = STATE_DIR
    if not top.exists():
        return
    legacy = [p for p in top.glob("*.json") if p.name != "daemon.json"]
    if not legacy:
        return
    target = top / "liepin"
    target.mkdir(parents=True, exist_ok=True)
    moved = 0
    for p in legacy:
        dst = target / p.name
        if not dst.exists():
            shutil.move(str(p), str(dst))
            moved += 1
    if moved:
        print(f"[config] 存量账本已迁移 {moved} 个文件 → state/liepin/（双平台分账，2026-12-31）",
              file=__import__("sys").stderr)


def _platform_state_dir() -> Path:
    d = STATE_DIR / _current_platform
    if not d.exists():
        # 首次访问某平台 state 目录时做一次存量迁移（只对 liepin 有意义；
        # linkedin 目录直接建空——它没有历史账本）
        if _current_platform == "liepin":
            _legacy_state_migrate()
        d.mkdir(parents=True, exist_ok=True)
    return d


# 当前平台的动态属性（模块级常量改 property 式函数，保留旧名字兼容——
# 旧代码 `config.PROFILE_DIR` 仍可用，但值随 set_platform 变化）
class _PlatformPaths:
    """平台感知的路径/配置门面。PROFILE_DIR / CONFIG_PATH 的取值随当前平台走。"""

    @property
    def STATE_DIR(self) -> Path:  # noqa: N802  兼容旧大写常量名
        return _platform_state_dir()

    @property
    def PROFILE_DIR(self) -> Path:  # noqa: N802
        return STATE_DIR / f"profile-{_current_platform}"

    @property
    def CONFIG_PATH(self) -> Path:  # noqa: N802
        return BASE_DIR / "config" / f"h{_current_platform}.json"


_paths = _PlatformPaths()

# 兼容门面：旧代码 from . import config 后用 config.STATE_DIR / config.PROFILE_DIR /
# config.CONFIG_PATH / config.BASE_DIR——前三个现在是平台感知 property，BASE_DIR 不变。
# 测试重定向：`config.STATE_DIR = Path(tmp)` 走 __setattr__ 进 _override_state_dir。
def __getattr__(name):
    if name in ("STATE_DIR", "PROFILE_DIR", "CONFIG_PATH"):
        return getattr(_paths, name)
    raise AttributeError(f"module 'hlc.config' has no attribute {name!r}")


def __setattr__(name, value):
    global _override_state_dir
    if name == "STATE_DIR":
        _override_state_dir = value
        return
    raise AttributeError(f"hlc.config 不支持直接赋值 {name}（STATE_DIR 除外——测试重定向协议）")


# —— 猎聘默认配置（历史 DEFAULTS 原样保留，仅作 liepin 的兜底）——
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
    "limits": {"max_interactive_logins_per_24h": 3, "login_timeout_s": 180,
               "browser_deadline_s": 900},
}

# LinkedIn 默认配置（2026-12-31 初值；选择器由真实页面盘点后补进 config/hlinkedin.json，
# 纪律见 docs/LinkedIn开源深读笔记_2026-12-31.md 发现 4：facet 只认数字 URN）
LINKEDIN_DEFAULTS = {
    "base_url": "https://www.linkedin.com",
    "login_url": "https://www.linkedin.com/login",
    "search": {
        # 人搜页（深读笔记发现 4/5：keywords 必填；geoUrn/currentCompany 只认数字 URN，
        # network ∈ {F,S,O}；city 参数内部经 geo_urns 映射表转 URN，查不到直接报错不导航）
        "page": "https://www.linkedin.com/search/results/people/",
        "url_template": (
            "https://www.linkedin.com/search/results/people/"
            "?keywords={keywords}&geoUrn={geo_urn}&network={network}&currentCompany={company_urn}&page={page}"
        ),
        "card_selectors": [
            "li.reusable-search__result-container",
            "div.entity-result__item",
            ".reusable-search__result-container",
        ],
        "results_per_page": 10,
        "max_results": 1000,
        "wait_results_s": 8,
    },
    "pace": {"min_delay_s": 1.0, "max_delay_s": 2.5, "search_min_interval_s": 20,
             "batch_rest_every": 3, "batch_rest_min_s": 360, "batch_rest_max_s": 720,
             "captcha_backoff_min_s": 1800, "captcha_backoff_max_s": 3600,
             "resume_min_interval_s": 20, "greet_min_interval_s": 120},
    "limits": {"max_interactive_logins_per_24h": 2, "login_timeout_s": 180,
               "max_searches_per_day": 20, "max_resumes_per_day": 60, "max_greets_per_day": 30,
               "max_daily_activity": 150, "browser_deadline_s": 900},
}

DEFAULTS_BY_PLATFORM = {"liepin": DEFAULTS, "linkedin": LINKEDIN_DEFAULTS}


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
    cfg_path = _paths.CONFIG_PATH
    if cfg_path.exists():
        try:
            user_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"警告: 配置文件解析失败（{cfg_path.name}），使用默认值：{e}")
    return deep_merge(DEFAULTS_BY_PLATFORM[_current_platform], user_cfg)


def state_path(name: str) -> Path:
    return _state_file(name)


# 测试重定向钩子：旧测试协议 `config.STATE_DIR = Path(tmp)` 仍工作。
# 非 None 时所有 state 读写走它，绕过平台分账目录。
_override_state_dir: Optional[Path] = None


def _state_file(name: str) -> Path:
    if _override_state_dir is not None:
        return _override_state_dir / name
    d = _platform_state_dir()
    return d / name


def _lock_key(name: str) -> str:
    return str(_state_file(name))


def read_state_json(name: str, default):
    """读状态（2026-12-29 加共享锁：与 write 的独占锁配合，把并发 read-modify-write
    窗口串行化——audit B-12 的 lost update 根治）。

    测试重定向：测试 setUp 里 `config.STATE_DIR = Path(tmp)`（旧协议）仍生效——
    _override_state_dir 非 None 时优先于平台分账目录。"""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    p = _state_file(name)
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
    key = _lock_key(name)
    if key not in _STATE_LOCKS:
        lock_path = Path(key + ".lock")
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
        target = _state_file(name)
        target.parent.mkdir(parents=True, exist_ok=True)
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
        target = _state_file(name)
        target.parent.mkdir(parents=True, exist_ok=True)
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
