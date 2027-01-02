"""双平台路由测试（2026-12-31 阶段一，方案 docs/LinkedIn适配设计方案 §6 验收 3/5）。

覆盖：
- config.set_platform 路由（load_config / state_path / PROFILE_DIR / CONFIG_PATH 按平台分流）；
- state 平台分账（liepin 与 linkedin 账本互不污染）；
- 存量测试协议（config.STATE_DIR = tmp 重定向）仍工作；
- linkedin 模块：URN 校验（发现 4 明文拒绝）、network token（发现 5）、
  URL builder、slug 解析、节奏状态隔离；
- browser：LinkedIn host whole-match（发现 8）+ 拦截路由（发现 2）+ 节流监听器（发现 1/9）；
- risk：account_restricted 双轨（发现 3）。
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc import browser, config, linkedin, risk


class PlatformRoutingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._saved = (config._override_state_dir, config._current_platform)

    def tearDown(self):
        config._override_state_dir, config._current_platform = self._saved
        self._tmp.cleanup()

    def test_default_platform_is_liepin(self):
        self.assertEqual(config.current_platform(), "liepin")
        cfg = config.load_config()
        self.assertEqual(cfg["base_url"], "https://h.liepin.com")

    def test_linkedin_platform_switch(self):
        config.set_platform("linkedin")
        self.assertEqual(config.current_platform(), "linkedin")
        cfg = config.load_config()
        self.assertEqual(cfg["base_url"], "https://www.linkedin.com")
        self.assertIn("hlinkedin.json", str(config.CONFIG_PATH))
        self.assertIn("profile-linkedin", str(config.PROFILE_DIR))
        # 平台分账目录 = state/<platform>/（override 未设时）
        config._override_state_dir = None
        self.assertIn("linkedin", config.state_path("risk.json").parent.name)

    def test_state_ledgers_are_separate(self):
        config.set_platform("linkedin")
        config.write_state_json("today_activity.json", {"date": "2026-12-31", "search": 7})
        config.set_platform("liepin")
        st = config.read_state_json("today_activity.json", {})
        self.assertNotEqual(st.get("search"), 7)  # 猎聘账本不被 LinkedIn 写穿

    def test_invalid_platform_rejected(self):
        with self.assertRaises(ValueError):
            config.set_platform("boss")

    def test_legacy_test_protocol_still_works(self):
        # 旧测试协议：config.STATE_DIR = Path(tmp)（setattr 重定向）
        config.STATE_DIR = Path(self._tmp.name)
        config.write_state_json("x.json", {"a": 1})
        self.assertEqual(config.read_state_json("x.json", {}), {"a": 1})
        self.assertIn(str(self._tmp.name), str(config.state_path("x.json")))


class LinkedinUrnTest(unittest.TestCase):
    """发现 4：facet 只认数字 URN，明文静默失挂 → 参数层拒绝。"""

    def setUp(self):
        config.set_platform("linkedin")
        self._saved = dict(config.LINKEDIN_DEFAULTS["search"])
        config.LINKEDIN_DEFAULTS["search"]["geo_urns"] = {"深圳": "102890883"}
        config.LINKEDIN_DEFAULTS["search"]["company_urns"] = {"华为": "10053643"}

    def tearDown(self):
        config.LINKEDIN_DEFAULTS["search"].update(self._saved)
        config._current_platform = "liepin"

    def test_plain_text_city_rejected(self):
        config.LINKEDIN_DEFAULTS["search"]["geo_urns"] = {}
        with self.assertRaises(linkedin.UrnValidationError):
            linkedin.resolve_geo_urn("深圳")

    def test_mapped_city_resolves(self):
        self.assertEqual(linkedin.resolve_geo_urn("深圳"), "102890883")

    def test_numeric_passthrough(self):
        self.assertEqual(linkedin.resolve_geo_urn("102890883"), "102890883")

    def test_company_plain_rejected(self):
        # 2027-01-02：夹具从「华为」换成保证无映射的名字——真实 config/hlinkedin.json
        # 已建 华为→3014 映射（法本产研副总裁案），load_config 是 DEFAULTS⊕文件 深合并，
        # 只清 DEFAULTS 挡不住文件侧，旧夹具会假失败。
        config.LINKEDIN_DEFAULTS["search"]["company_urns"] = {}
        with self.assertRaises(linkedin.UrnValidationError):
            linkedin.resolve_company_urn("无映射测试公司XYZ")

    def test_network_tokens(self):
        self.assertEqual(linkedin.validate_network("f,s"), "F,S")
        with self.assertRaises(linkedin.UrnValidationError):
            linkedin.validate_network("X")

    def test_url_builder_encodes_facets(self):
        u = linkedin.build_people_search_url("合规", "102890883", "F,S", "10053643", page=2)
        self.assertIn("geoUrn=%5B%22102890883%22%5D", u)
        self.assertIn("network=%5B%22F%2CS%22%5D", u)
        self.assertIn("currentCompany=%5B%2210053643%22%5D", u)
        self.assertIn("page=2", u)

    def test_url_builder_with_past_company(self):
        u = linkedin.build_people_search_url("合规", "102890883", "F,S", "10053643", past_company_urn="10581233", page=2)
        self.assertIn("pastCompany=%5B%2210581233%22%5D", u)

    def test_run_search_rejects_unmapped_city_before_navigation(self):
        config.LINKEDIN_DEFAULTS["search"]["geo_urns"] = {}
        r = linkedin.run_search("合规", city="深圳")
        self.assertFalse(r["ok"])
        self.assertIn("geoUrn", r["error"])

    def test_slug_parsing(self):
        self.assertEqual(linkedin.parse_slug("https://www.linkedin.com/in/wang-wei-123/"), "wang-wei-123")
        self.assertEqual(linkedin.parse_slug("/in/zhang-san/"), "zhang-san")
        self.assertEqual(linkedin.parse_slug("zhang-san"), "zhang-san")
        with self.assertRaises(ValueError):
            linkedin.parse_slug("https://www.linkedin.com/feed/")


class LinkedinBrowserCheckTest(unittest.TestCase):
    """发现 8（host whole-match）+ 发现 2（拦截路由）+ 发现 1/9（节流监听）。"""

    def setUp(self):
        config.set_platform("linkedin")

    def tearDown(self):
        config._current_platform = "liepin"

    def _page(self, url):
        class P:
            def __init__(self, u):
                self.url = u

        return P(url)

    def test_host_whole_match(self):
        ok = {
            "https://www.linkedin.com/search/": True,
            "https://linkedin.com/feed/": True,
            "https://www.linkedin.com./x/": True,  # FQDN 末尾单点
            "https://evil-linkedin.com/": False,
            "https://linkedin.com.evil.test/": False,
            "https://notlinkedin.com/": False,
            "about:blank": False,
            "": False,
        }
        for url, want in ok.items():
            self.assertEqual(browser._is_linkedin_host(url), want, url)

    def test_blocker_routes(self):
        for u in ("https://www.linkedin.com/checkpoint/challenge/x",
                  "https://www.linkedin.com/authwall",
                  "https://www.linkedin.com/login/login-restriction",
                  "https://www.linkedin.com/uas/consumer-email-challenge"):
            self.assertEqual(browser.captcha_check(self._page(u)), u, u)
        self.assertIsNone(browser.captcha_check(self._page("https://www.linkedin.com/search/results/people/?k=1")))
        # 非 LinkedIn 域不判拦截（发现 8：host 校验前置）
        self.assertIsNone(browser.captcha_check(self._page("https://evil.com/login")))

    def test_throttle_listener_records_429_999(self):
        class FakeResp:
            def __init__(self, status, url, retry_after=None):
                self.status = status
                self.url = url
                self.headers = {"retry-after": str(retry_after)} if retry_after else {}

        class FakePage:
            def __init__(self):
                self._handlers = {}

            def on(self, ev, fn):
                self._handlers[ev] = fn

        page = FakePage()
        browser._install_linkedin_throttle_listener(page)
        # LinkedIn 域 999 + 429 都记；他域 429 不记（发现 1：代理 429 不是平台的信号）
        page._handlers["response"](FakeResp(999, "https://www.linkedin.com/search/results/people/", 120))
        page._handlers["response"](FakeResp(429, "https://www.linkedin.com/voyager/api/x"))
        page._handlers["response"](FakeResp(429, "https://evil.com/api"))
        page._handlers["response"](FakeResp(200, "https://www.linkedin.com/x"))
        rec = browser.linkedin_throttle_check(page)
        self.assertEqual(rec["count"], 2)
        self.assertEqual(sorted(rec["statuses"]), [429, 999])
        self.assertEqual(rec["retry_after"], 120)


class LinkedinRiskDualTrackTest(unittest.TestCase):
    """发现 3：账号受限 ≠ 登录失效（agent_flag 双轨的 LinkedIn 版）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        config._override_state_dir = Path(self._tmp.name)

    def tearDown(self):
        config._override_state_dir = None
        self._tmp.cleanup()

    def test_account_restricted_blocks_clear_without_confirm(self):
        risk.stop_account_restricted("l-search", "test")
        st = risk.status()
        self.assertTrue(st.get("account_restricted"))
        with self.assertRaises(risk.RiskBlocked):
            risk.clear()
        # 确认后可解（同 agent_flag 口径）
        risk.clear(confirm_agent_flag=True)
        self.assertFalse(risk.status().get("blocked"))

    def test_guard_message_mentions_manual_only(self):
        risk.stop_account_restricted("l-search", "test")
        with self.assertRaises(risk.RiskBlocked) as cm:
            risk.guard("l-search")
        self.assertIn("任何登录都解不了", str(cm.exception))

    def test_extract_urns_past_company_without_geo(self):
        # 2027-01-02 法本案回归：pastCompany URL（无 geoUrn）曾因 urllib.parse 只在
        # geo 分支内 import 而 NameError（自动回填 URN 学习路径全灭）。
        url = ("https://www.linkedin.com/search/results/people/"
               "?keywords=PDT&pastCompany=%5B%223014%22%5D")
        urns = linkedin._extract_urns_from_url(url)
        self.assertEqual(urns.get("past_company"), "3014")
        self.assertNotIn("geo", urns)

    def test_extract_urns_full_url(self):
        url = ("https://www.linkedin.com/search/results/people/"
               "?keywords=X&geoUrn=%5B%22102890883%22%5D&currentCompany=%5B%223014%22%5D")
        urns = linkedin._extract_urns_from_url(url)
        self.assertEqual(urns.get("geo"), "102890883")
        self.assertEqual(urns.get("company"), "3014")


if __name__ == "__main__":
    unittest.main()


class LinkedinProfileEnhanceTest(unittest.TestCase):
    """2027-01-02 法本案：Skills/Experience 展开白名单 + contact-info + raw 落盘。"""

    def test_section_expand_whitelist(self):
        # 正身区块：点
        for label in ("Show all skills", "Show all 15 skills", "Show all experience",
                      "Show all 23 experiences", "显示全部 23 项技能", "显示全部（8 项经验）",
                      "show all Skills"):
            self.assertIsNotNone(linkedin._SECTION_EXPAND_PAT.search(label), label)
        # 导航陷阱：绝不点（点了跳离 profile 页）
        for label in ("Show all posts", "Show all more profiles for you",
                      "Show all people you may know", "Show all pages you might like",
                      "显示全部动态"):
            self.assertIsNone(linkedin._SECTION_EXPAND_PAT.search(label), label)

    def test_save_profile_raw_respects_redirect(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            old = linkedin._CANDIDATES_DIR
            linkedin._CANDIDATES_DIR = td
            try:
                p = linkedin._save_profile_raw({"ok": True, "text": "x"}, "abc123def")
                path = Path(p)
                self.assertTrue(path.exists(), p)
                self.assertIn("_raw", str(path))
                self.assertTrue(path.name.startswith("2027-") or path.name[:2] == "20",
                                path.name)
                self.assertIn("LinkedIn细抓", path.name)
                d = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(d.get("saved_at"))
            finally:
                linkedin._CANDIDATES_DIR = old

    def test_save_profile_raw_sanitize_slug(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            old = linkedin._CANDIDATES_DIR
            linkedin._CANDIDATES_DIR = td
            try:
                p = linkedin._save_profile_raw({"ok": True}, "%E5%AE%81-%E7%BB%8F-49867b91")
                name = Path(p).name
                self.assertNotIn("%", name)  # 中文 slug 百分号已清洗
                self.assertIn("49867b91", name)
            finally:
                linkedin._CANDIDATES_DIR = old
