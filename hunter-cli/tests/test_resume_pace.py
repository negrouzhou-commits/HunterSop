"""resume/greet 节奏控制单测（2026-12-26）。"""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import activity, config, greet, resume, risk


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
        with patch.object(resume.time, "sleep") as slp:
            resume._pace_before_resume(self.cfg, force=False)
        self.assertTrue(slp.called)
        # 应该 sleep 了至少 min_iv - elapsed ≈ 25s + jitter
        self.assertGreaterEqual(slp.call_args.args[0], 20)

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


if __name__ == "__main__":
    unittest.main()
