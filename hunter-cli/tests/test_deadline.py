"""deadline 模块单测：浏览器阶段硬超时（2027-01-02，R2 CDP 僵死 2h 事故后）。

POSIX 走 SIGALRM 路径真验证；Windows 无 SIGALRM，只测 arm(<=0) 的空操作
与配置解析（线程硬退路径不真跑，避免测试进程被 os._exit）。
"""
import signal
import time
import unittest

from hlc import deadline


class TestDeadlinePosix(unittest.TestCase):
    def setUp(self):
        deadline.disarm()

    def tearDown(self):
        deadline.disarm()

    @unittest.skipUnless(hasattr(signal, "SIGALRM"), "需要 SIGALRM（POSIX）")
    def test_arm_fires_and_raises(self):
        deadline.arm(0.3)
        with self.assertRaises(deadline.BrowserDeadlineExceeded):
            time.sleep(2)

    @unittest.skipUnless(hasattr(signal, "SIGALRM"), "需要 SIGALRM（POSIX）")
    def test_disarm_cancels(self):
        deadline.arm(0.3)
        deadline.disarm()
        time.sleep(0.8)  # 未抛即通过

    @unittest.skipUnless(hasattr(signal, "SIGALRM"), "需要 SIGALRM（POSIX）")
    def test_rearm_takes_later_value(self):
        deadline.arm(0.2)
        deadline.arm(30)  # 重武装覆盖，短的那个作废
        time.sleep(0.8)  # 未抛即通过

    def test_arm_zero_is_noop(self):
        deadline.arm(0)
        deadline.arm(-5)
        # 不抛、不武装即通过（Windows 分支也不应启动定时器）
        self.assertIsNone(deadline._TIMER)

    def test_arm_from_config_default_and_override(self):
        deadline.arm_from_config({})  # 空 limits → 默认 900
        if hasattr(signal, "SIGALRM"):
            left = signal.getitimer(signal.ITIMER_REAL)[0]
            self.assertGreater(left, 800)
        deadline.arm_from_config({"limits": {"browser_deadline_s": 30}})
        if hasattr(signal, "SIGALRM"):
            left = signal.getitimer(signal.ITIMER_REAL)[0]
            self.assertLessEqual(left, 30)
        deadline.arm_from_config({"limits": {"browser_deadline_s": "abc"}})  # 坏值回退 900
        if hasattr(signal, "SIGALRM"):
            left = signal.getitimer(signal.ITIMER_REAL)[0]
            self.assertGreater(left, 800)

    def test_disarm_without_arm_is_noop(self):
        deadline.disarm()  # 不抛即通过


if __name__ == "__main__":
    unittest.main()
