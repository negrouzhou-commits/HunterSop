#!/usr/bin/env python3
"""猎聘详情页采集的节奏策略与风控熔断（2026-12-26 惠集电气岗风控事件后固化）。

背景：曾用 0.15–0.35 秒/份连开 75 份详情页，第 76 份触发猎聘安全中心
「账号行为异常」图形验证码；且 captcha 后未停机、继续重试，导致会话级风控反复命中。

本模块是唯一权威节奏定义，所有猎聘详情页自动化统一调用，不得在业务脚本里
散写 sleep 覆盖：

  LIEPIN_PACE = {
      "detail_interval": (5, 15),   # 相邻两次详情请求的随机间隔（秒）
      "batch_max": 8,               # 每批最多打开份数
      "per_minute_max": 10,         # 任意 60s 滑窗内请求硬上限
  }

熔断规则：命中 safe.liepin.com / captcha / 安全中心 / 验证码 / 账号行为异常 /
登录页时，立即写 STOP 状态位并抛 RiskControlError；人工在浏览器点「点击验证」
后执行 `python3 scripts/liepin_pace.py --clear` 方可继续，且默认强制冷却 15 分钟。
"""
from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta

LIEPIN_PACE = {
    "detail_interval": (5, 15),
    "batch_max": 8,
    "per_minute_max": 10,
    "cooldown_sec": 900,  # 熔断后强制冷却 15 分钟，防止人工验证后立刻高频重试
    "stop_file": os.environ.get(
        "HUNTER_PACE_STOP",
        os.path.join(tempfile.gettempdir(), "liepin_pace_stop")),  # 跨平台（原 /tmp 硬编码，Windows 无 /tmp）
}

# 2026-12-27 10:55 新增：猎聘在网页端明示「检测到第三方 AI Agent 工具访问猎聘」，
# 属通道级风控升级，必须与 captcha 同级熔断，不得仅靠降速硬顶。
CONSERVATIVE_PACE = {
    "detail_interval": (20, 40),
    "batch_max": 4,
    "per_minute_max": 3,
}

BLOCK_PATTERNS = (
    "safe.liepin.com",
    "captcha",
    "安全中心",
    "验证码",
    "账号行为异常",
    "ai agent",
    "第三方ai agent",
    "停止使用该类工具",
    "自动采集您的账号信息",
    "account/login",
    "请登录",
)


class RiskControlError(RuntimeError):
    """命中猎聘风控/登录拦截，必须立即停止本轮采集。"""


class PaceGuard:
    """滑窗限速 + captcha 熔断 + 会话级冷却状态位。"""

    def __init__(self, pace: dict | None = None, rng: random.Random | None = None,
                 clock=None):
        self.pace = dict(LIEPIN_PACE)
        if pace:
            self.pace.update(pace)
        self.rng = rng or random.Random()
        self.clock = clock or time  # 可注入假时钟做离线单测
        self._window: list[float] = []
        self._last: float | None = None
        lo, hi = self.pace["detail_interval"]
        assert 0 < lo <= hi, "detail_interval 必须为正区间"
        assert self.pace["batch_max"] >= 1 and self.pace["per_minute_max"] >= 1

    # ---- 状态位 ----
    def stop_info(self) -> dict | None:
        p = self.pace["stop_file"]
        if not os.path.exists(p):
            return None
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            return {"raw": open(p, encoding="utf-8", errors="ignore").read()[:200]}

    def is_blocked(self) -> bool:
        info = self.stop_info()
        if not info:
            return False
        until = info.get("cooldown_until")
        if until:
            try:
                return datetime.now() < datetime.fromisoformat(until)
            except ValueError:
                return True
        return True

    def trip(self, reason: str) -> None:
        now = datetime.now()
        until = now + timedelta(seconds=self.pace["cooldown_sec"])
        info = {
            "tripped_at": now.isoformat(timespec="seconds"),
            "cooldown_until": until.isoformat(timespec="seconds"),
            "reason": reason,
            "pace": {k: self.pace[k] for k in ("detail_interval", "batch_max", "per_minute_max")},
            "action": "请在浏览器手动点击「点击验证」，通过后执行 python3 scripts/liepin_pace.py --clear",
        }
        with open(self.pace["stop_file"], "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
        raise RiskControlError(
            f"[风控熔断] {reason}；已停机并写 STOP={self.pace['stop_file']}。\n"
            f"  {info['action']}；冷却至 {info['cooldown_until']}"
        )

    def clear(self) -> None:
        p = self.pace["stop_file"]
        if os.path.exists(p):
            os.remove(p)

    def _assert_not_blocked(self) -> None:
        info = self.stop_info()
        if not info:
            return
        if self.is_blocked():
            raise RiskControlError(
                f"[熔断中，拒绝请求] reason={info.get('reason')} "
                f"cooldown_until={info.get('cooldown_until')}；"
                f"人工验证后执行 python3 scripts/liepin_pace.py --clear"
            )
        self.clear()  # 冷却已过，自动解除

    # ---- 限速 ----
    def before_request(self, wait: bool = True) -> float:
        """返回本次应等待秒数；wait=True 时直接 sleep。"""
        self._assert_not_blocked()
        now = self.clock.monotonic()
        lo, hi = self.pace["detail_interval"]
        target = now + self.rng.uniform(lo, hi) if self._last is not None else now

        # 硬上限：任意 60s 滑窗内不超过 per_minute_max
        cap = self.pace["per_minute_max"]
        self._window = [t for t in self._window if now - t < 60.0]
        if len(self._window) >= cap:
            target = max(target, self._window[0] + 60.0 + 0.2)

        delay = max(0.0, target - now)
        if wait and delay:
            self.clock.sleep(delay)
            self._assert_not_blocked()  # 睡眠中可能人工置 STOP
        self._last = self.clock.monotonic()
        self._window.append(self._last)
        self._window = [t for t in self._window if self._last - t < 60.0]
        return delay

    def check_response(self, url: str = "", title: str = "", text: str = "") -> bool:
        """检查页面是否命中风控/登录拦截。命中即熔断并返回 False（不抛异常的调用方需停机）。"""
        blob = "\n".join((str(url), str(title), str(text)[:600])).lower()
        hit = next((p for p in BLOCK_PATTERNS if p.lower() in blob), None)
        if hit:
            self.trip(f"命中风控特征 {hit!r}（url={str(url)[:100]!r}, title={str(title)[:60]!r}）")
        return True

    def summary(self) -> str:
        lo, hi = self.pace["detail_interval"]
        return (
            f"详情间隔 {lo}–{hi}s｜每批 ≤{self.pace['batch_max']} 份｜"
            f"每分钟 ≤{self.pace['per_minute_max']} 份（60s 滑窗硬限）｜"
            f"熔断冷却 {self.pace['cooldown_sec'] // 60} 分钟｜STOP={self.pace['stop_file']}"
        )


def cli() -> int:
    g = PaceGuard()
    args = set(sys.argv[1:])
    if "--clear" in args:
        g.clear()
        print("STOP 已清除，可恢复采集（仍须遵守节奏策略）")
        return 0
    print(g.summary())
    info = g.stop_info()
    if info:
        print("STOP 状态:", json.dumps(info, ensure_ascii=False))
        print("当前是否阻断:", g.is_blocked())
    else:
        print("STOP 状态: 无（未熔断）")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
