"""本地风控熔断 + 登录频率限制（参考 liepin-cli 的保守设计）"""

import time

from . import config

RISK_FILE = "risk.json"
LOGINS_FILE = "logins.json"


class RiskBlocked(RuntimeError):
    pass


def status() -> dict:
    return config.read_state_json(RISK_FILE, {"blocked": False})


def stop(command: str, message: str, sensitive: bool = False) -> None:
    """落一条本地停止记录。任何「页面异常跳转 / 连接断开 / 行为异常」都先刹车。

    2027-01-02 分级（当日两起误伤：STOP 连锁 ERR_ABORTED、Page.goto 超时都被当平台风控
    触发 3 天敏感期 25 上限）：sensitive=True 仅用于真平台风控信号（验证码/安全拦截/
    风控弹窗/账号受限）——此时写 sensitive_at（activity.effective_cap 据此判敏感期）；
    本地浏览器/网络异常（TimeoutError/ERR_ABORTED/按钮不可用）保持 False，只刹车
    不触发敏感期。
    """
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    st = {
        "blocked": True,
        "stopped_at": ts,
        "command": command,
        "message": message,
    }
    if sensitive:
        st["sensitive_at"] = ts
    config.write_state_json(
        RISK_FILE,
        st,
    )


def guard(command: str) -> None:
    st = status()
    if st.get("blocked"):
        if st.get("account_restricted"):
            raise RiskBlocked(
                "账号被平台受限（identity verification），任何登录都解不了（2026-12-31 深读笔记发现 3）。"
                "只能人工在本机浏览器去平台官网处理验证，平台解除后 `hlc risk --clear` 恢复。"
            )
        raise RiskBlocked(
            f"自动化已被本地停止记录阻止（{st.get('command')} @ {st.get('stopped_at')}）。"
            f"人工核验后用 `hlc risk --clear` 清除。清除只是本地确认，不代表平台解除限制。"
        )


def stop_account_restricted(command: str, message: str) -> None:
    """LinkedIn 账号受限专用停止记录（深读笔记发现 3）。

    与普通 stop 的区别：account_restricted=true → guard 的提示改走「仅人工」路径，
    任何重新登录都解不了（对应猎聘 agent_flag 的仅人工解除纪律）。
    """
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    config.write_state_json(
        RISK_FILE,
        {
            "blocked": True,
            "account_restricted": True,
            "stopped_at": ts,
            "sensitive_at": ts,  # 账号受限=真风控，触发敏感期
            "command": command,
            "message": message,
        },
    )


def clear(confirm_agent_flag: bool = False) -> dict:
    """清除本地停止记录。
    若 risk.json 中含 agent_flag=true（账号级 Agent 检测），
    必须传入 confirm_agent_flag=True 才能解除；否则拒绝清除。
    """
    st = status()
    if st.get("agent_flag") and not confirm_agent_flag:
        raise RiskBlocked(
            "该停机态为账号级 Agent 检测标记（agent_flag=true），"
            "不可用普通 --clear 解除。\n"
            "解除条件：(1) 在猎聘官网人工确认无异常并正常使用 ≥ 1 天；"
            "(2) 确认后用 `hlc risk --clear --confirm-agent-flag` 手动解除。\n"
            "在此之前所有自动化命令保持阻塞。"
        )
    if st.get("account_restricted") and not confirm_agent_flag:
        raise RiskBlocked(
            "该停机态为账号受限标记（account_restricted=true，LinkedIn identity verification），"
            "任何登录都解不了，不可用普通 --clear 解除。\n"
            "解除条件：(1) 人工在本机浏览器去平台官网完成身份验证并确认账号可用；"
            "(2) 确认后用 `hlc risk --clear --confirm-agent-flag` 手动解除（同 agent_flag 口径）。\n"
            "在此之前所有自动化命令保持阻塞。"
        )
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
