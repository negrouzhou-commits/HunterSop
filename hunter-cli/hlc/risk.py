"""本地风控熔断 + 登录频率限制（参考 liepin-cli 的保守设计）"""

import time

from . import config

RISK_FILE = "risk.json"
LOGINS_FILE = "logins.json"


class RiskBlocked(RuntimeError):
    pass


def status() -> dict:
    return config.read_state_json(RISK_FILE, {"blocked": False})


def stop(command: str, message: str) -> None:
    """落一条本地停止记录。任何「页面异常跳转 / 连接断开 / 行为异常」都先刹车。"""
    config.write_state_json(
        RISK_FILE,
        {
            "blocked": True,
            "stopped_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "command": command,
            "message": message,
        },
    )


def guard(command: str) -> None:
    st = status()
    if st.get("blocked"):
        raise RiskBlocked(
            f"自动化已被本地停止记录阻止（{st.get('command')} @ {st.get('stopped_at')}）。"
            f"人工核验后用 `hlc risk --clear` 清除。清除只是本地确认，不代表平台解除限制。"
        )


def clear() -> dict:
    config.write_state_json(RISK_FILE, {"blocked": False})
    return {"blocked": False, "message": "本地停止记录已清除（不代表平台解除限制）"}


# ---- 登录频率限制 ----

def recent_logins() -> list:
    return config.read_state_json(LOGINS_FILE, [])


def record_login() -> None:
    logins = [t for t in recent_logins() if time.time() - t < 86400]
    logins.append(time.time())
    config.write_state_json(LOGINS_FILE, logins)


def check_login_quota(max_per_24h: int) -> None:
    logins = [t for t in recent_logins() if time.time() - t < 86400]
    if len(logins) >= max_per_24h:
        raise RiskBlocked(
            f"24 小时内交互式登录已达 {len(logins)} 次（上限 {max_per_24h}）。"
            "登录态通常长期有效，请先尝试直接执行命令；确需重登请手动删除 state/logins.json。"
        )
