import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import config, risk, search


class SearchPaceTest(unittest.TestCase):
    def setUp(self):
        self._old_state_dir = config.STATE_DIR
        self._tmp = tempfile.TemporaryDirectory()
        config.STATE_DIR = Path(self._tmp.name)
        self.cfg = {"pace": {
            "batch_rest_every": 3, "batch_rest_min_s": 360, "batch_rest_max_s": 720,
            "captcha_backoff_min_s": 1800, "captcha_backoff_max_s": 3600,
        }}

    def tearDown(self):
        config.STATE_DIR = self._old_state_dir
        self._tmp.cleanup()

    def _save(self, d):
        config.write_state_json(search.PACE_STATE_FILE, d)

    def test_captcha_backoff_sets_cooldown_and_level(self):
        search._note_captcha_backoff(self.cfg)
        st = config.read_state_json(search.PACE_STATE_FILE, {})
        self.assertEqual(st["backoff_level"], 1)
        self.assertGreater(st["cooldown_until"], time.time() + 1700)
        self.assertLessEqual(st["cooldown_until"], time.time() + 3600)

    def test_cooldown_blocks_next_search(self):
        self._save({"date": time.strftime("%Y-%m-%d"), "search_streak": 0,
                    "backoff_level": 1, "cooldown_until": time.time() + 600})
        with self.assertRaises(risk.RiskBlocked):
            search._pace_before_search(self.cfg, force=False)

    def test_force_skips_cooldown(self):
        self._save({"date": time.strftime("%Y-%m-%d"), "search_streak": 0,
                    "backoff_level": 1, "cooldown_until": time.time() + 600})
        search._pace_before_search(self.cfg, force=True)  # 不抛

    def test_three_successes_trigger_random_long_rest(self):
        self._save({"date": time.strftime("%Y-%m-%d"), "search_streak": 3,
                    "backoff_level": 0, "cooldown_until": 0})
        with patch.object(search.time, "sleep") as slp:
            search._pace_before_search(self.cfg, force=False)
        self.assertEqual(slp.call_count, 1)
        rest = slp.call_args.args[0]
        self.assertGreaterEqual(rest, 360)
        self.assertLessEqual(rest, 720)
        st = config.read_state_json(search.PACE_STATE_FILE, {})
        self.assertEqual(st["search_streak"], 0)

    def test_success_increments_streak_and_reduces_backoff(self):
        self._save({"date": time.strftime("%Y-%m-%d"), "search_streak": 2,
                    "backoff_level": 1, "cooldown_until": 999})
        search._note_search_success()
        st = config.read_state_json(search.PACE_STATE_FILE, {})
        self.assertEqual(st["search_streak"], 3)
        self.assertEqual(st["backoff_level"], 0)
        self.assertEqual(st["cooldown_until"], 0)

    def test_new_day_keeps_cooldown_but_resets_streak(self):
        self._save({"date": "2000-01-01", "search_streak": 3,
                    "backoff_level": 2, "cooldown_until": time.time() + 60})
        st = search._pace_state(time.strftime("%Y-%m-%d"))
        self.assertEqual(st["search_streak"], 0)
        self.assertEqual(st["backoff_level"], 2)
        self.assertGreater(st["cooldown_until"], time.time())


if __name__ == "__main__":
    unittest.main()
