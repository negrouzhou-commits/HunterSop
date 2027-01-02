"""账号维度的今日活动总量（猎聘风控看的是这个，不是分开算）。

search / resume / greet 各自有独立 pace（行为模式不同），但平台眼里这是同一个账号
在同一天点了多少次"候选人相关页面"。本模块提供一个统一计数器，让三个命令共享
同一份"今日已发生多少次高频操作"的事实。

2026-12-30 v2 增补（D-20261230-01 决策卡）：
- `manual` 计数：真人浏览 / Hunter Capture 插件用量。hlc 自己不产生它，
  只提供记账与读取接口——堵「会计黑洞」：穿插越认真、报数越低估的问题。
- `budget()`：当前档位日预算（budget.json，爬坡 20→30→40，升档是用户决策）。
  三命令闸门在 max_daily_activity 之前先查它。
- `report()`：执行前报数（#9 教训①），返回「今日已用 N/当档顶」文案。
"""


import time
from datetime import datetime

from . import config

FILE = "today_activity.json"
BUDGET_FILE = "budget.json"

# 常态日爬坡档位（v2：起点 2027-01-04；升档须窗内 ≥2 个批量日且零风控信号）
BUDGET_TIERS = (20, 30, 40, 50, 120, 150)  # 2027-01-02：恢复 50（state 事实运行态）+ 增 150 硬顶档（三层节奏表明文硬顶；仅用户明示授权时用，2027-01-02 法务案 A 档全量细抓首用）；+120（2027-01-02 用户指令：LinkedIn 渠道扩档，法本产研副总裁案触达批量）
# 敏感期（风控事件后 3 天内）日顶，独立于爬坡档
SENSITIVE_CAP = 25


def _state() -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    st = config.read_state_json(FILE, {}) or {}
    if st.get("date") != today:
        st = {"date": today, "search": 0, "resume": 0, "greet": 0,
              "search_pages": 0, "manual": 0, "first_ts": time.time(), "last_ts": 0}
    st.setdefault("search", 0)
    st.setdefault("resume", 0)
    st.setdefault("greet", 0)
    st.setdefault("search_pages", 0)
    st.setdefault("manual", 0)
    st.setdefault("first_ts", time.time())
    st.setdefault("last_ts", 0)
    return st


def bump(kind: str, n: int = 1) -> dict:
    """kind ∈ {search, resume, greet, search_pages, manual}。返回更新后的 state。
    2026-12-29：改 update_state_json（锁内读改写）——并发细抓时计数曾 lost update（audit B-12）。"""

    def _up(st: dict) -> dict:
        today = datetime.now().strftime("%Y-%m-%d")
        if not st or st.get("date") != today:
            st = {"date": today, "search": 0, "resume": 0, "greet": 0,
                  "search_pages": 0, "manual": 0, "first_ts": time.time(), "last_ts": 0}
        st.setdefault("search", 0)
        st.setdefault("resume", 0)
        st.setdefault("greet", 0)
        st.setdefault("search_pages", 0)
        st.setdefault("manual", 0)
        st.setdefault("first_ts", st.get("first_ts") or time.time())
        st.setdefault("last_ts", 0)
        key = {"search_pages": "search_pages"}.get(kind, kind)
        st[key] = int(st.get(key, 0)) + n
        st["last_ts"] = time.time()
        return st

    return config.update_state_json(FILE, _up, default={})


def total() -> int:
    """今日账号口径总量：hlc 三命令+翻页 + 人工/插件用量（manual）。

    平台风控按账号总量记账；manual 不入账就是报数系统性低估（会计黑洞）。
    """
    st = _state()
    return (int(st.get("search", 0)) + int(st.get("resume", 0)) +
            int(st.get("greet", 0)) + int(st.get("search_pages", 0)) +
            int(st.get("manual", 0)))


def budget() -> int:
    """当前档位日预算。读 state/budget.json（用户升档时写入），缺省最低档 20。

    敏感期判断（risk.json blocked/最近风控事件 3 天内）由调用方叠加 SENSITIVE_CAP。
    """
    st = config.read_state_json(BUDGET_FILE, {}) or {}
    tier = int(st.get("tier", BUDGET_TIERS[0]))
    return max(1, tier)


def set_budget(tier: int, note: str = "") -> dict:
    """设置当前档位（`hlc budget 30`）。只接受爬坡档位值，防手滑写进离谱数。"""
    if tier not in BUDGET_TIERS:
        raise ValueError(f"档位只能是 {BUDGET_TIERS} 之一，收到 {tier}")
    data = {"ok": True, "message": f"档位已设为 {tier}（{note or '无备注'}）",
            "tier": tier, "set_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "note": note}
    config.write_state_json(BUDGET_FILE, data)
    return data


def effective_cap() -> tuple[int, str]:
    """(当日有效上限, 依据)。敏感期取 SENSITIVE_CAP 与档位较小者。

    2027-01-02 修正：敏感期只看 sensitive_at（真风控信号：验证码/安全拦截/账号受限），
    不再看 stopped_at——本地浏览器/网络异常（TimeoutError/ERR_ABORTED 等）也会写
    stopped_at，把它们算进敏感期当天两起误伤（STOP 连锁、goto 超时把 150 档误压到 25）。
    """
    tier = budget()
    st = config.read_state_json(config.state_path("risk.json"), {}) or {}
    sensitive = False
    sens = st.get("sensitive_at") or ""
    if sens:
        try:
            from datetime import datetime as _dt
            t = _dt.strptime(sens[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
            if time.time() - t < 3 * 86400:
                sensitive = True
        except Exception:
            pass
    if sensitive:
        return min(tier, SENSITIVE_CAP), f"敏感期 3 天内（min(档位 {tier}, {SENSITIVE_CAP})）"
    return tier, f"常态日档位 {tier}"


def report() -> str:
    """执行前报数（#9 教训①）：「今日已用 N 次/当档 M」。"""
    cap, why = effective_cap()
    st = _state()
    return (f"今日已用 {total()}/{cap} 次（hlc {st.get('search',0) + st.get('resume',0) + st.get('greet',0) + st.get('search_pages',0)}"
            f" + 人工/插件 {st.get('manual',0)}）；{why}。"
            f"超量请走人工浏览+Hunter Capture 插件通道（不占 hlc 记账，但仍需 bump manual）。")


def summary() -> dict:
    st = _state()
    st["total"] = total()
    st["budget"] = budget()
    st["effective_cap"], st["cap_basis"] = effective_cap()
    return st
