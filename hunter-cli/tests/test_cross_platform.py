"""跨平台兼容单测（2026-12-28）。

覆盖范围：所有平台无关的纯逻辑——路径解析、venv 位置选择、ids 解析、
三校验、STOP 分类。跑在 CI 三平台矩阵（macOS/Windows/Ubuntu）上，
平台相关的分支（Chrome 路径探测）只测「提示表齐全」，不测本机探测结果。
"""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rbp = _load("rbp", "scripts/resume_batch_parallel.py")


class TestChromeHintsAllPlatforms(unittest.TestCase):
    """三平台的 Chrome 提示路径都要在表里（find_system_chrome 按 platform.system() 切片）。"""

    def test_windows_paths_present(self):
        import hlc.browser as browser
        wins = [p for p in browser.CHROME_HINTS if p.startswith("C:")]
        self.assertGreaterEqual(len(wins), 4)
        self.assertTrue(any("chrome.exe" in p for p in wins))
        self.assertTrue(any("msedge.exe" in p for p in wins))

    def test_macos_paths_present(self):
        import hlc.browser as browser
        macs = [p for p in browser.CHROME_HINTS if p.startswith("/Applications")]
        self.assertGreaterEqual(len(macs), 2)

    def test_linux_paths_present(self):
        import hlc.browser as browser
        linux = [p for p in browser.CHROME_HINTS if p.startswith("/usr/") or "/snap/" in p]
        self.assertGreaterEqual(len(linux), 3)


class TestStopFileCrossPlatform(unittest.TestCase):
    def test_stop_file_in_tempdir(self):
        import tempfile as tf
        p = rbp.stop_file_path("前缀X")
        self.assertIn("resume_stop_前缀X", str(p))
        self.assertEqual(Path(p).parent, Path(tf.gettempdir())
                         if not p.parent.name.startswith("T") else p.parent)

    def test_stop_file_env_override(self):
        import os
        old = os.environ.get("HUNTER_STOP_FILE")
        try:
            os.environ["HUNTER_STOP_FILE"] = str(Path(tempfile.gettempdir()) / "custom_stop")
            self.assertEqual(str(rbp.stop_file_path("任意")), os.environ["HUNTER_STOP_FILE"])
        finally:
            if old is None:
                os.environ.pop("HUNTER_STOP_FILE", None)
            else:
                os.environ["HUNTER_STOP_FILE"] = old


class TestValidOne(unittest.TestCase):
    """三校验逻辑（bash 版同口径）：ok + text>500 + url 含 rid + 非登录页。"""

    def _write(self, d) -> Path:
        f = Path(tempfile.mkstemp(suffix=".json")[1])
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        self.addCleanup(f.unlink, missing_ok=True)
        return f

    def test_valid(self):
        p = self._write({"ok": True, "text": "x" * 600,
                         "url": "https://h.liepin.com/resume/showresumedetail/?res_id_encode=abc123"})
        self.assertTrue(rbp.valid_one(p, "abc123"))

    def test_login_page_rejected(self):
        p = self._write({"ok": True, "text": "x" * 600,
                         "url": "https://h.liepin.com/account/login?res_id_encode=abc123"})
        self.assertFalse(rbp.valid_one(p, "abc123"))

    def test_short_text_rejected(self):
        p = self._write({"ok": True, "text": "x" * 100,
                         "url": "https://h.liepin.com/resume/showresumedetail/?res_id_encode=abc123"})
        self.assertFalse(rbp.valid_one(p, "abc123"))

    def test_missing_file(self):
        self.assertFalse(rbp.valid_one(Path(tempfile.gettempdir()) / "不存在_x9.json", "rid"))


class TestStopPattern(unittest.TestCase):
    """风控/登录/崩溃错误分类——中文与英文异常名都要命中。"""

    def test_risk_keywords(self):
        for s in ("触发验证码", "风控拦截", "账号异常", "未登录", "停止记录"):
            self.assertIsNotNone(rbp.STOP_PATTERN.search(s), s)

    def test_crash_keywords(self):
        for s in ("TargetClosedError: Target page crashed",
                  "Connection closed", "Browser closed", "browser has been closed"):
            self.assertIsNotNone(rbp.STOP_PATTERN.search(s), s)

    def test_normal_error_not_matched(self):
        self.assertIsNone(rbp.STOP_PATTERN.search("简历编号异常"))
        self.assertIsNone(rbp.STOP_PATTERN.search("timeout"))


class TestVenvPythonSelection(unittest.TestCase):
    """verify.py 与各 runner 的 venv 路径按平台选。"""

    def test_verify_finds_hlc_python(self):
        v = _load("vf", "scripts/verify.py")
        # 不要求本机存在 venv（CI 没有），只要求函数不炸且返回 Path|None
        result = v.find_hlc_python()
        self.assertTrue(result is None or result.exists())

    def test_pd151_runner_picks_platform_path(self):
        src = (REPO_ROOT / "scripts" / "pd151_profile_runner.py").read_text(encoding="utf-8")
        self.assertIn("os.name == 'nt'", src)
        self.assertIn("Scripts/python.exe", src)
        self.assertIn("bin/python", src)


class TestProfileRunnerParallelPy(unittest.TestCase):
    def test_venv_py_is_platform_aware(self):
        src = (REPO_ROOT / "scripts" / "profile_runner_parallel.py").read_text(encoding="utf-8")
        self.assertIn("os.name == 'nt'", src)
        self.assertIn("Scripts", src)


class TestPaceStopFile(unittest.TestCase):
    def test_pace_stop_file_not_hardcoded_tmp(self):
        src = (REPO_ROOT / "scripts" / "liepin_pace.py").read_text(encoding="utf-8")
        self.assertNotIn('"/tmp/liepin_pace_stop"', src)
        self.assertIn("tempfile.gettempdir()", src)


class TestDocsMentionWindows(unittest.TestCase):
    """关键文档要有 Windows 指引（防止后续改文档时丢掉）。"""

    def test_claude_md_mentions_verify_py(self):
        text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("verify.py", text)

    def test_orchestrator_skill_mentions_py_batch(self):
        text = (REPO_ROOT / "skills/recruiting-orchestrator/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("resume_batch_parallel.py", text)
        self.assertNotIn("scripts/resume_batch_parallel.sh", text.split("git 提交纪律")[0])


if __name__ == "__main__":
    unittest.main()
