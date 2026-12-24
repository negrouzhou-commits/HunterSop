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
    p = state_path(name)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def write_state_json(name: str, data) -> None:
    state_path(name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
