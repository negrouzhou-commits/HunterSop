"""账号维度的今日活动总量（猎聘风控看的是这个，不是分开算）。

search / resume / greet 各自有独立 pace（行为模式不同），但平台眼里这是同一个账号
在同一天点了多少次"候选人相关页面"。本模块提供一个统一计数器，让三个命令共享
同一份"今日已发生多少次高频操作"的事实。
"""

import time
from datetime import datetime

from . import config

FILE = "today_activity.json"


def _state() -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    st = config.read_state_json(FILE, {}) or {}
    if st.get("date") != today:
        st = {"date": today, "search": 0, "resume": 0, "greet": 0,
              "search_pages": 0, "first_ts": time.time(), "last_ts": 0}
    st.setdefault("search", 0)
    st.setdefault("resume", 0)
    st.setdefault("greet", 0)
    st.setdefault("search_pages", 0)
    st.setdefault("first_ts", time.time())
    st.setdefault("last_ts", 0)
    return st


def bump(kind: str, n: int = 1) -> dict:
    """kind ∈ {search, resume, greet, search_pages}。返回更新后的 state。
    2026-12-29：改 update_state_json（锁内读改写）——并发细抓时计数曾 lost update（audit B-12）。"""

    def _up(st: dict) -> dict:
        today = datetime.now().strftime("%Y-%m-%d")
        if not st or st.get("date") != today:
            st = {"date": today, "search": 0, "resume": 0, "greet": 0,
                  "search_pages": 0, "first_ts": time.time(), "last_ts": 0}
        st.setdefault("search", 0)
        st.setdefault("resume", 0)
        st.setdefault("greet", 0)
        st.setdefault("search_pages", 0)
        st.setdefault("first_ts", st.get("first_ts") or time.time())
        st.setdefault("last_ts", 0)
        key = {"search_pages": "search_pages"}.get(kind, kind)
        st[key] = int(st.get(key, 0)) + n
        st["last_ts"] = time.time()
        return st

    return config.update_state_json(FILE, _up, default={})


def total() -> int:
    """今日候选人相关操作总数（search + resume + greet + 翻页）。"""
    st = _state()
    return (int(st.get("search", 0)) + int(st.get("resume", 0)) +
            int(st.get("greet", 0)) + int(st.get("search_pages", 0)))


def summary() -> dict:
    st = _state()
    st["total"] = total()
    return st
