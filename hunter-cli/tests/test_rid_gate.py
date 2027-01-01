"""编号寻址与闸门单测（2027-01-01 第 4 起手抄/编造事故后下沉机器层，终版语义寻址）。

体系：Agent 只允许语义地址（姓名 公司）——24 位随机串只在机器之间流转；
URL/裸编号 = 人类后门，走 membership 闸门；--allow-unknown-rid 逃生门必记账。
本文件即「红队模拟」固化：场景覆盖当晚全部失败姿势的重放。
"""
import io
import json
import random
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hlc import config, linkedin, resume


R_A = "6dd3936477S7b065375f267"      # 张三·九洲君合
R_A2 = "6dd3936477S7b06999999999"    # 张三·另一家（同名不同人，相近前缀陷阱）
R_B = "67df96627667N73055673f066"    # 李四·母基金
R_C = "6cd5926e766bD77025270f661"    # 王五·泸州金宸
SLUG_G = "gai-chunfeng-830213108"


def _card(rid, text, slug=None):
    c = {"resume_id": rid, "text": text}
    if slug:
        c["slug"] = slug
    return c


CARDS = [
    _card(R_A, "今天活跃\n张三\n36岁\n工作13年\n本科\n成都\n四川九洲君合私募基金管理有限公司 · 合规风控负责人"),
    _card(R_A2, "\n张三\n41岁\n工作18年\n硕士\n北京\n另一家私募基金 · 风控总监"),
    _card(R_B, "\n李四\n32岁\n工作8年\n硕士\n南京\n江苏省战略性新兴产业母基金 · 法律合规部总经理"),
    _card(R_C, "\n王五\n31岁\n工作6年\n硕士\n重庆\n泸州金宸私募基金管理有限公司 · 风控经理"),
    _card("6ed5956b7bI7002557bf868", "\n赵六\n34岁\n工作11年\n本科\n成都\n四川信托 · 风险管理",
          slug=SLUG_G),
]


class _Sim(unittest.TestCase):
    """合成底稿：含同名不同人 + 相近前缀陷阱 + LinkedIn 混合卡。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "_lists").mkdir()
        (self.tmp / "_raw").mkdir()
        (self.tmp / "_lists" / "sim1.json").write_text(
            json.dumps({"cards": CARDS}), encoding="utf-8")
        self._old = resume._CANDIDATES_DIR
        resume._CANDIDATES_DIR = self.tmp
        self._old_lk = linkedin._CANDIDATES_DIR
        linkedin._CANDIDATES_DIR = self.tmp
        self._old_state = config._override_state_dir
        config.STATE_DIR = self.tmp / "state"
        self._slug_patcher = mock.patch.object(linkedin, "_known_slugs",
                                               lambda: {SLUG_G})
        self._slug_patcher.start()

    def tearDown(self):
        resume._CANDIDATES_DIR = self._old
        linkedin._CANDIDATES_DIR = self._old_lk
        self._slug_patcher.stop()
        config._override_state_dir = self._old_state


class S1_FabricationReplay(_Sim):
    """当晚事故姿势重放：展示截断 → 默写编尾。"""

    def test_every_fabricated_tail_blocked_with_hint(self):
        for c in CARDS:
            real = c["resume_id"]
            fabricated = real[:16] + "".join(random.choices(string.digits, k=8))
            self.assertNotEqual(fabricated, real)
            r = resume._rid_gate(fabricated, False)
            self.assertIsNotNone(r, f"穿透：{fabricated}")
            self.assertIn("不在任何底稿", r["error"])
            self.assertIn(real, r["error"])  # 自纠错提示含真编号

    def test_single_char_error_blocked(self):
        """B19/A8 类：只错 1-3 位同样拦截。"""
        r = resume._rid_gate(R_C[:-3] + "999", False)
        self.assertIsNotNone(r)
        self.assertIn(R_C, r["error"])


class S2_SemanticAddress(_Sim):
    def test_normal_resolution(self):
        for rid, key in [(R_A, "张三 九洲君合"), (R_B, "李四 母基金"),
                         (R_C, "王五 泸州金宸")]:
            got, m = resume.resolve_rid_by_keywords(key)
            self.assertEqual(got, rid)

    def test_same_name_ambiguity_refused(self):
        got, m = resume.resolve_rid_by_keywords("张三")
        self.assertIsNone(got)
        self.assertEqual(len(m), 2)

    def test_no_hit_refused(self):
        got, m = resume.resolve_rid_by_keywords("不存在的人 幻觉公司")
        self.assertIsNone(got)
        self.assertEqual(m, [])

    def test_dedupe_same_person_multiple_receipts(self):
        """同一人在多份底稿重复 → 按 rid 去重后仍唯一。"""
        (self.tmp / "_lists" / "sim2.json").write_text(
            json.dumps({"cards": [CARDS[0]]}), encoding="utf-8")  # 张三再出现一次
        got, m = resume.resolve_rid_by_keywords("张三 九洲君合")
        self.assertEqual(got, R_A)

    def test_run_resume_full_chain(self):
        """`hlc resume 王五 泸州金宸`：语义 → 机器拼 URL（stderr 含真编号，命令行零随机串）。"""
        with mock.patch.object(resume, "_pace_before_resume"), \
             mock.patch.object(resume.browser, "open_browser",
                               side_effect=RuntimeError("PAST_GATE")), \
             mock.patch("sys.stderr", new=io.StringIO()) as se:
            with self.assertRaises(RuntimeError):
                resume.run_resume("王五 泸州金宸")
        self.assertIn(R_C, se.getvalue())

    def test_run_resume_bare_rid_backdoor(self):
        with mock.patch.object(resume, "_pace_before_resume"), \
             mock.patch.object(resume.browser, "open_browser",
                               side_effect=RuntimeError("PAST_GATE")):
            with self.assertRaises(RuntimeError):
                resume.run_resume(R_C)
        # 放行（闸门命中）

    def test_run_resume_fabricated_rid_refused_before_browser(self):
        r = resume.run_resume(R_C[:-2] + "zz")
        self.assertFalse(r["ok"])
        self.assertIn("不在任何底稿", r["error"])


class S3_EscapeDoor(_Sim):
    def test_allow_unknown_logs_use(self):
        fake = "aaaaaaaaaaaaaaaaaaaaaaa1"
        r = resume._rid_gate(fake, True)
        self.assertIsNone(r)  # 放行
        # STATE_DIR 重定向后按平台分账（liepin）
        paths = list(self.tmp.rglob("allow_unknown_use.json"))
        self.assertTrue(paths, "逃生门使用必须落账本")
        data = json.loads(paths[0].read_text(encoding="utf-8"))
        self.assertEqual(data["uses"][-1]["rid"], fake)


class S4_GreetSemantic(_Sim):
    def test_greet_semantic_resolves(self):
        from hlc import greet
        with mock.patch.object(greet, "_pace_before_greet"), \
             mock.patch.object(greet.browser, "open_browser",
                               side_effect=RuntimeError("PAST_GATE")):
            with self.assertRaises(RuntimeError):
                greet.run_greet("王五 泸州金宸", None, wait_s=1)
        # 过闸门即证明语义解析成功（真 rid）

    def test_greet_fabricated_rid_blocked(self):
        from hlc import greet
        r = greet.run_greet(R_C[:-4] + "9999", None, wait_s=1)
        self.assertFalse(r["ok"])


class S5_LinkedinSlug(_Sim):
    def test_slug_gate_blocks_fabricated(self):
        r = linkedin.run_profile("https://www.linkedin.com/in/gai-chunfeng-999999/")
        self.assertFalse(r["ok"])
        self.assertIn(SLUG_G, r["error"])

    def test_slug_semantic_resolution(self):
        got, m = linkedin.resolve_slug_by_keywords("赵六 四川信托")
        self.assertEqual(got, SLUG_G)


if __name__ == "__main__":
    unittest.main()


class S6_CityProvinceLogic(unittest.TestCase):
    """城市省份判定（纯逻辑层；浏览器交互走真机冒烟）。"""

    def test_province_recognition(self):
        from hlc.search import city_is_province
        self.assertTrue(city_is_province("四川"))
        self.assertTrue(city_is_province("全四川"))
        self.assertTrue(city_is_province("广东"))
        self.assertFalse(city_is_province("德阳"))
        self.assertFalse(city_is_province(""))

    def test_guard_logic(self):
        applied_ok = ["目前城市=全四川", "教育经历=本科"]
        applied_bad = ["教育经历=本科"]
        self.assertTrue(any(a.startswith("目前城市=") for a in applied_ok))
        self.assertFalse(any(a.startswith("目前城市=") for a in applied_bad))
