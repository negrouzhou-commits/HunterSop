"""--job 多词支持单测（2026-12-25）：归一化 / term 构造 / CLI 解析 / 多 tag 输入 / 底稿命名。"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import cli, config, search


class NormalizeJobsTest(unittest.TestCase):
    def test_single_str(self):
        self.assertEqual(search._normalize_jobs("渠道总监"), ["渠道总监"])

    def test_list(self):
        self.assertEqual(
            search._normalize_jobs(["社群运营", "用户运营", "社媒运营"]),
            ["社群运营", "用户运营", "社媒运营"],
        )

    def test_comma_and_dunhao_split(self):
        self.assertEqual(
            search._normalize_jobs("社群运营,用户运营、社媒运营"),
            ["社群运营", "用户运营", "社媒运营"],
        )

    def test_dedupe_keeps_order(self):
        self.assertEqual(search._normalize_jobs(["用户运营", "社群运营", "用户运营"]),
                         ["用户运营", "社群运营"])

    def test_empty(self):
        self.assertIsNone(search._normalize_jobs(None))
        self.assertIsNone(search._normalize_jobs(""))
        self.assertIsNone(search._normalize_jobs("  ,， "))

    def test_job_term_single_and_multi(self):
        self.assertEqual(search._job_term(["渠道总监"]), "渠道总监@职位")
        self.assertEqual(search._job_term(["社群运营", "用户运营"]),
                         "社群运营@职位|用户运营@职位")


class CliJobParsingTest(unittest.TestCase):
    def _run(self, argv):
        with patch.object(cli.search_mod, "run_search", return_value={"ok": True}) as rs:
            with redirect_stdout(io.StringIO()):
                rc = cli.main(argv)
        return rc, rs

    def test_repeated_job_becomes_list(self):
        rc, rs = self._run(["search", "--job", "社群运营", "--job", "用户运营",
                            "--job", "社媒运营", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["job"], ["社群运营", "用户运营", "社媒运营"])

    def test_comma_separated_job_becomes_list(self):
        rc, rs = self._run(["search", "--job", "社群运营,用户运营", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["job"], ["社群运营", "用户运营"])

    def test_single_job_still_works(self):
        rc, rs = self._run(["search", "--job", "渠道总监", "--range", "past", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(rs.call_args.kwargs["job"], ["渠道总监"])
        self.assertEqual(rs.call_args.kwargs["job_range"], "past")


class _FakeKeyboard:
    def __init__(self):
        self.typed = []
        self.pressed = []

    def type(self, ch, delay=0):
        self.typed.append(ch)

    def press(self, key):
        self.pressed.append(key)


class _FakeOption:
    def __init__(self, visible=True):
        self.visible = visible
        self.clicks = 0

    def is_visible(self, timeout=0):
        return self.visible

    def click(self, timeout=0):
        self.clicks += 1


class _FakeDrop:
    def __init__(self, option):
        self.first = option


class _FakePage:
    def __init__(self, option_visible=True):
        self.keyboard = _FakeKeyboard()
        self.option = _FakeOption(option_visible)
        self.drop = _FakeDrop(self.option)

    def locator(self, selector):
        return self.drop


class _FakeTagsLocator:
    def __init__(self, tags):
        self.tags = tags

    def all_inner_texts(self):
        return self.tags


class _FakeBox:
    def __init__(self, tags):
        self.clicks = 0
        self.tags = tags

    def click(self, timeout=0):
        self.clicks += 1

    def locator(self, selector):
        return _FakeTagsLocator(self.tags)


class MultiTagTypingTest(unittest.TestCase):
    def test_multi_job_types_space_separated_string(self):
        # 2026-12-25 实测修正：职位框是单选 AntD Select，不是多 tag；
        # 多词必须空格隔开写在同一输入框（平台规则：职位名称框关键词之间固定 OR）
        page = _FakePage()
        box = _FakeBox([])
        with patch.object(search, "_find_select_box", return_value=box):
            ok = search._type_into_jobbox(page, ["社群运营", "用户运营", "社媒运营"])
        self.assertTrue(ok)
        self.assertEqual("".join(page.keyboard.typed), "社群运营 用户运营 社媒运营")
        self.assertEqual(page.option.clicks, 0)  # 不点联想项（会选成整串标准 title）
        self.assertEqual(page.keyboard.pressed, [])  # 不 Esc（清空）/不 Enter（选中首个联想项）→ 直接点搜索按钮
        self.assertEqual(box.clicks, 1)

    def test_single_str_still_supported(self):
        page = _FakePage()
        box = _FakeBox(["渠道总监"])
        with patch.object(search, "_find_select_box", return_value=box):
            ok = search._type_into_jobbox(page, "渠道总监")
        self.assertTrue(ok)
        self.assertEqual("".join(page.keyboard.typed), "渠道总监")
        self.assertEqual(page.option.clicks, 1)

    def test_fallback_enter_when_no_dropdown(self):
        page = _FakePage(option_visible=False)
        box = _FakeBox([])
        with patch.object(search, "_find_select_box", return_value=box):
            ok = search._type_into_jobbox(page, "社群运营")
        self.assertTrue(ok)
        self.assertEqual(page.keyboard.pressed, ["Enter"])


class SaveListsNameTest(unittest.TestCase):
    def test_multi_job_filename(self):
        old_base = config.BASE_DIR
        with tempfile.TemporaryDirectory() as td:
            config.BASE_DIR = Path(td) / "hunter-cli"
            try:
                result = {"keyword": "社群运营@职位|用户运营@职位|社媒运营@职位",
                          "jobs": ["社群运营", "用户运营", "社媒运营"], "company": None}
                path = search._save_lists(result, city="深圳", edu="本科", years="2-8年")
                self.assertTrue(path.endswith(".json"))
                name = Path(path).name
                date = datetime.now().strftime("%Y-%m-%d")
                self.assertEqual(
                    name,
                    f"{date}_hlc搜索_社群运营+用户运营+社媒运营@职位_深圳_本科_2-8年.json",
                )
                saved = json.loads(Path(path).read_text(encoding="utf-8"))
                self.assertEqual(saved["jobs"], ["社群运营", "用户运营", "社媒运营"])
            finally:
                config.BASE_DIR = old_base


if __name__ == "__main__":
    unittest.main()
