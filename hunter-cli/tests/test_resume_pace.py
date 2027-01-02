"""resume/greet 节奏控制单测（2026-12-26）。"""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import activity, config, greet, resume, risk, search


class _PaceCase(unittest.TestCase):
    def setUp(self):
        self._old_state_dir = config.STATE_DIR
        self._tmp = tempfile.TemporaryDirectory()
        config.STATE_DIR = Path(self._tmp.name)
        self.cfg = {
            "pace": {
                "captcha_backoff_min_s": 1800, "captcha_backoff_max_s": 3600,
                "resume_min_interval_s": 30, "greet_min_interval_s": 120,
            },
            "limits": {
                "max_resumes_per_day": 150, "max_greets_per_day": 50,
                "max_daily_activity": 300,
            },
        }

    def tearDown(self):
        config.STATE_DIR = self._old_state_dir
        self._tmp.cleanup()


class ResumePaceTest(_PaceCase):
    def test_clean_state_passes(self):
        resume._pace_before_resume(self.cfg, force=False)  # 不抛

    def test_cooldown_blocks(self):
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(resume.PACE_FILE, {
            "date": today, "today_count": 0, "last_ts": 0,
            "backoff_level": 1, "cooldown_until": time.time() + 600,
        })
        with self.assertRaises(risk.RiskBlocked):
            resume._pace_before_resume(self.cfg, force=False)

    def test_daily_cap_blocks(self):
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(resume.PACE_FILE, {
            "date": today, "today_count": 150, "last_ts": 0,
            "backoff_level": 0, "cooldown_until": 0,
        })
        with self.assertRaises(risk.RiskBlocked):
            resume._pace_before_resume(self.cfg, force=False)

    def test_min_interval_sleeps(self):
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(resume.PACE_FILE, {
            "date": today, "today_count": 5, "last_ts": time.time() - 5,
            "backoff_level": 0, "cooldown_until": 0,
        })
        # 2027-01-02 拟人三段混合分布：mock 随机源让 roll=0.5（正常翻阅档 50-120s），
        # uniform 全取下界 → target=50s，elapsed≈5s → sleep ≥ 45s
        with patch.object(resume.time, "sleep") as slp, \
             patch("random.random", return_value=0.5), \
             patch("random.uniform", side_effect=lambda a, b: a):
            resume._pace_before_resume(self.cfg, force=False)
        self.assertTrue(slp.called)
        self.assertGreaterEqual(slp.call_args.args[0], 40)

    def test_humanlike_interval_fast_scan_can_be_short(self):
        # 粗扫档（roll<0.20）允许短间隔，但 ≥ min_iv*0.6 兜底——不违反拟人设计
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(resume.PACE_FILE, {
            "date": today, "today_count": 5, "last_ts": time.time() - 60,
            "backoff_level": 0, "cooldown_until": 0,
        })
        with patch.object(resume.time, "sleep") as slp, \
             patch("random.random", return_value=0.05), \
             patch("random.uniform", side_effect=lambda a, b: a):
            resume._pace_before_resume(self.cfg, force=False)
        # 距上次 60s > 粗扫档 target(20s) → 不 sleep
        self.assertFalse(slp.called)

    def test_captcha_sets_cooldown(self):
        resume._note_resume_captcha(self.cfg)
        st = config.read_state_json(resume.PACE_FILE, {})
        self.assertEqual(st["backoff_level"], 1)
        self.assertGreater(st["cooldown_until"], time.time() + 1700)

    def test_note_resume_increments_and_bumps_activity(self):
        resume._note_resume(self.cfg)
        st = config.read_state_json(resume.PACE_FILE, {})
        self.assertEqual(st["today_count"], 1)
        act = config.read_state_json(activity.FILE, {})
        self.assertEqual(act["resume"], 1)
        self.assertEqual(act["total"] if "total" in act else activity.total(), 1)


class GreetPaceTest(_PaceCase):
    def test_clean_state_passes(self):
        greet._pace_before_greet(self.cfg, force=False)

    def test_cooldown_blocks(self):
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(greet.PACE_FILE, {
            "date": today, "today_count": 0, "last_ts": 0,
            "backoff_level": 1, "cooldown_until": time.time() + 600,
        })
        with self.assertRaises(risk.RiskBlocked):
            greet._pace_before_greet(self.cfg, force=False)

    def test_daily_cap_blocks(self):
        today = time.strftime("%Y-%m-%d")
        config.write_state_json(greet.PACE_FILE, {
            "date": today, "today_count": 50, "last_ts": 0,
            "backoff_level": 0, "cooldown_until": 0,
        })
        with self.assertRaises(risk.RiskBlocked):
            greet._pace_before_greet(self.cfg, force=False)

    def test_captcha_sets_cooldown(self):
        greet._note_greet_captcha(self.cfg)
        st = config.read_state_json(greet.PACE_FILE, {})
        self.assertEqual(st["backoff_level"], 1)
        self.assertGreater(st["cooldown_until"], time.time() + 1700)


class ActivityTest(_PaceCase):
    def test_bump_and_total(self):
        activity.bump("search")
        activity.bump("resume", 3)
        activity.bump("greet")
        activity.bump("search_pages", 2)
        self.assertEqual(activity.total(), 7)

    def test_daily_reset(self):
        # 手动写一个昨天的 state，看 _state() 是否重置
        config.write_state_json(activity.FILE, {
            "date": "2020-01-01", "search": 100, "resume": 100,
            "greet": 100, "search_pages": 100,
        })
        self.assertEqual(activity.total(), 0)


class BudgetGateTest(_PaceCase):
    """v2 预算档位闸门（D-20261230-01）：20/30/40 进机器层 + manual 记账 + 敏感期叠加。"""

    def test_budget_default_is_lowest_tier(self):
        self.assertEqual(activity.budget(), 20)

    def test_set_budget_validates_tier(self):
        with self.assertRaises(ValueError):
            activity.set_budget(35)  # 2027-01-02：50 恢复合法+150 硬顶档，被拒示例改用非档位值
        activity.set_budget(30, note="test")
        self.assertEqual(activity.budget(), 30)

    def test_manual_counts_toward_total(self):
        # 会计黑洞堵漏：manual 必须计入 total()
        activity.bump("manual", 5)
        self.assertEqual(activity.total(), 5)
        activity.bump("search")
        self.assertEqual(activity.total(), 6)

    def test_budget_gate_blocks_resume(self):
        activity.set_budget(20)
        activity.bump("resume", 20)
        with self.assertRaises(risk.RiskBlocked):
            resume._pace_before_resume(self.cfg, force=False)

    def test_budget_gate_blocks_search(self):
        activity.set_budget(20)
        activity.bump("search", 19)
        activity.bump("search_pages", 1)
        with self.assertRaises(risk.RiskBlocked):
            search._pace_before_search(self.cfg, force=False)

    def test_budget_gate_allows_below_tier(self):
        activity.set_budget(20)
        activity.bump("resume", 19)
        resume._pace_before_resume(self.cfg, force=False)  # 不抛

    def test_sensitive_period_caps_below_tier(self):
        # 敏感期（risk.json 3 天内真风控信号 sensitive_at）→ min(档位, 25)
        activity.set_budget(40)
        config.write_state_json(risk.RISK_FILE, {
            "blocked": False,
            "sensitive_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600)) + "+0800",
        })
        cap, basis = activity.effective_cap()
        self.assertEqual(cap, 25)
        self.assertIn("敏感期", basis)

    def test_sensitive_period_expired_returns_tier(self):
        # 敏感期 3 天已过 → 回档位
        activity.set_budget(40)
        config.write_state_json(risk.RISK_FILE, {
            "blocked": False,
            "sensitive_at": "2026-12-01T12:00:00+0800",
        })
        cap, basis = activity.effective_cap()
        self.assertEqual(cap, 40)
        self.assertIn("常态", basis)

    def test_local_browser_error_does_not_trigger_sensitive(self):
        # 2027-01-02：本地浏览器异常只写 stopped_at（无 sensitive_at）→ 不触发敏感期
        #（当天两起误伤：STOP 连锁 ERR_ABORTED、Page.goto 超时把 150 档误压 25）
        activity.set_budget(150)
        config.write_state_json(risk.RISK_FILE, {
            "blocked": True,
            "stopped_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 600)) + "+0800",
            "command": "resume",
            "message": "常驻浏览器连接异常：TimeoutError: Page.goto: Timeout 60000ms exceeded.",
        })
        cap, basis = activity.effective_cap()
        self.assertEqual(cap, 150)
        self.assertIn("常态", basis)

    def test_sensitive_stop_writes_sensitive_at(self):
        # risk.stop(sensitive=True) 写 sensitive_at；默认 False 只写 stopped_at
        risk.stop("resume", "安全拦截/风控弹窗：safe.liepin.com", sensitive=True)
        st = config.read_state_json(risk.RISK_FILE, {})
        self.assertTrue(st.get("sensitive_at"))
        self.assertTrue(st.get("blocked"))
        risk.stop("resume", "常驻浏览器连接异常：TimeoutError")
        st2 = config.read_state_json(risk.RISK_FILE, {})
        self.assertFalse(st2.get("sensitive_at"))

    def test_report_contains_manual_and_cap(self):
        activity.bump("manual", 4)
        activity.bump("resume", 2)
        text = activity.report()
        self.assertIn("人工/插件 4", text)
        self.assertIn("/20", text)


if __name__ == "__main__":
    unittest.main()
