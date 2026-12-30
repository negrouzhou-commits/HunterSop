"""--match any（关键词包含任意 / OR）单测（2026-12-25）。"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import cli, search


class CliMatchParsingTest(unittest.TestCase):
    def _run(self, argv):
        with patch.object(cli.search_mod, "run_search", return_value={"ok": True}) as rs:
            with redirect_stdout(io.StringIO()):
                rc = cli.main(argv)
        return rc, rs

    def test_match_any_passed(self):
        rc, rs = self._run(["search", "TikTok Instagram 海外社媒", "--match", "any", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["match"], "any")

    def test_default_match_is_all(self):
        rc, rs = self._run(["search", "海外 社媒 运营", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["match"], "all")

    def test_match_any_with_kws_batch(self):
        rc, rs = self._run(["search", "--kws", "TikTok 运营", "--kws", "Instagram 运营",
                            "--match", "any", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["match"], "any")


class _Item:
    def __init__(self, text):
        self.text = text

    def inner_text(self, timeout=0):
        return self.text


class _One:
    def __init__(self, obj):
        self.first = obj


class _FakeSwitch:
    def __init__(self, cur):
        self.cur = cur
        self.clicks = 0

    def is_visible(self, timeout=0):
        return True

    def click(self, timeout=0):
        self.clicks += 1

    def locator(self, selector):
        return _One(_Item(self.cur))


class _FakeOption:
    def __init__(self, visible=True):
        self.visible = visible
        self.clicks = 0

    def is_visible(self, timeout=0):
        return self.visible

    def click(self, timeout=0):
        self.clicks += 1


class _FakePage:
    def __init__(self, cur="包含全部关键词", option_visible=True, has_switch=True):
        self.sw = _FakeSwitch(cur)
        self.opt = _FakeOption(option_visible)
        self.has_switch = has_switch
        self.kwargs = None

    def locator(self, selector, **kwargs):
        if ".switch-keyword-type" in selector:
            return _One(self.sw if self.has_switch else _FakeOption(False))
        self.kwargs = kwargs
        return _One(self.opt)


class KeywordMatchSwitchTest(unittest.TestCase):
    def test_switch_from_all_to_any(self):
        page = _FakePage("包含全部关键词")
        ok = search._set_keyword_match_any(page)
        self.assertTrue(ok)
        self.assertEqual(page.sw.clicks, 1)
        self.assertEqual(page.opt.clicks, 1)
        self.assertEqual(page.kwargs.get("has_text"), "包含任意关键词")

    def test_already_any_no_click(self):
        page = _FakePage("包含任意关键词")
        ok = search._set_keyword_match_any(page)
        self.assertTrue(ok)
        self.assertEqual(page.sw.clicks, 0)
        self.assertEqual(page.opt.clicks, 0)

    def test_no_switch_returns_false(self):
        page = _FakePage(has_switch=False)
        self.assertFalse(search._set_keyword_match_any(page))

    def test_no_option_returns_false(self):
        page = _FakePage(option_visible=False)
        self.assertFalse(search._set_keyword_match_any(page))


if __name__ == "__main__":
    unittest.main()


class EnsureMatchAnyTest(unittest.TestCase):
    def test_retry_then_success(self):
        with patch.object(search, "_set_keyword_match_any", side_effect=[False, True]) as m:
            self.assertTrue(search._ensure_keyword_match_any(None))
        self.assertEqual(m.call_count, 2)

    def test_two_failures_raises(self):
        # 2026-12-29 audit C：切失败不再静默返回 False（会降级为 AND 搜），改抛 MatchAnySwitchFailed
        with patch.object(search, "_set_keyword_match_any", return_value=False) as m:
            with self.assertRaises(search.MatchAnySwitchFailed):
                search._ensure_keyword_match_any(None)
        self.assertEqual(m.call_count, 2)
