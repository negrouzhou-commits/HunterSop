"""内部接缝契约测试（2026-12-30 三环案堵点复盘产物，「完整地做」砌墙）：

1. FilenameContract —— resume_batch_parallel.raw_filename ↔ convert_raw_to_txt.SEQ_RE
   生产者/消费者文件名约定互钉（当天 _AA01 静默跳过事故）。
2. IdsParseContract —— ids 文件序号非纯数字在源头被拒。
3. CapabilityContract —— 能力表标 ✅ 的 --filter 用法必须在 hlc.search.INPUT_FILTER_BOXES
   有实现、标 ❌ gap 的不得声称已实现（年龄筛选器「表写了码没有」漂移）。
4. GateReceiptContract —— search_gate_check.receipt_fails 对「请求了但没挂上」的筛选器 FAIL。
"""

import importlib.util
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc.search import INPUT_FILTER_BOXES

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FilenameContract(unittest.TestCase):
    def setUp(self):
        self.batch = _load_script("resume_batch_parallel")
        self.convert = _load_script("convert_raw_to_txt")

    def test_batch_naming_matches_convert_regex(self):
        for seq in ("01", "7", "76"):
            fn = self.batch.raw_filename("2026-12-30", "三环AI博士", seq)
            m = self.convert.SEQ_RE.search(fn)
            self.assertIsNotNone(m, f"{fn} 不被 convert SEQ_RE 认出")
            self.assertEqual(m.group(1), seq)

    def test_letter_prefixed_seq_breaks_contract(self):
        # 这正是当天事故形态：A01 → _AA01，convert 认不出——契约测试锁死这个形态不被 reintroduce
        fn = f"2026-12-30_三环AI博士_A{'A01'}.json"
        self.assertIsNone(self.convert.SEQ_RE.search(fn))


class IdsParseContract(unittest.TestCase):
    def setUp(self):
        self.batch = _load_script("resume_batch_parallel")

    def test_valid_lines(self):
        rows, err = self.batch.parse_ids_lines(
            ["6ed39a|01|林**·宁德", "6ed892|02|汪**·宁德", " 6edf99|03 ", "badline-no-pipe"])
        self.assertIsNone(err)
        self.assertEqual(rows[0], ("6ed39a", "01", "林**·宁德"))
        self.assertEqual(rows[2], ("6edf99", "03", ""))

    def test_letter_seq_rejected_at_source(self):
        rows, err = self.batch.parse_ids_lines(["6ed39a|A01|林**·宁德"])
        self.assertEqual(rows, [])
        self.assertIn("纯数字", err)

    def test_empty(self):
        rows, err = self.batch.parse_ids_lines(["", "   "])
        self.assertEqual(rows, [])
        self.assertIsNone(err)


class CapabilityContract(unittest.TestCase):
    """能力表（search-strategist/references/liepin-filter-capability.md）↔ hlc 实现。"""

    @classmethod
    def setUpClass(cls):
        md = (REPO_ROOT / "skills" / "search-strategist" / "references"
              / "liepin-filter-capability.md").read_text(encoding="utf-8")
        cls.rows = []
        for line in md.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 4 or cells[0] in ("行", ":--", ":-", ":-:"):
                continue
            m = re.search(r"--filter\s+'([^=']+)\s*=", line)
            if m:
                cls.rows.append((m.group(1).strip(), cells[-1]))

    def test_marked_implemented_filters_exist_in_code(self):
        claimed = {k for k, status in self.rows if "✅" in status}
        missing = claimed - set(INPUT_FILTER_BOXES)
        self.assertFalse(
            missing,
            f"能力表标 ✅ 但代码无实现（文档超前于实现）: {missing}——要么补实现，要么把表改回 gap")

    def test_gap_filters_not_claimed_implemented(self):
        gaps = {k for k, status in self.rows if "❌" in status}
        overlap = gaps & set(INPUT_FILTER_BOXES)
        self.assertFalse(overlap, f"能力表标 ❌ gap 但代码已实现（表落后了）: {overlap}——更新能力表")


class GateReceiptContract(unittest.TestCase):
    def setUp(self):
        self.gate = _load_script("search_gate_check")

    def test_requested_but_not_applied_fails(self):
        d = {"pages_fetched": 2, "count_dom": 30, "ok": True,
             "requested_filters": ["年龄=23-33", "教育经历=博士"],
             "applied_filters": ["教育经历=博士"]}
        fails = self.gate.receipt_fails(d)
        self.assertTrue(any("年龄" in f and "未挂上" in f for f in fails), fails)

    def test_all_requested_applied_passes(self):
        d = {"pages_fetched": 2, "count_dom": 30, "ok": True,
             "requested_filters": ["年龄=23-33", "教育经历=博士"],
             "applied_filters": ["年龄=23-33", "教育经历=博士"]}
        self.assertEqual(self.gate.receipt_fails(d), [])

    def test_value_format_difference_is_not_a_miss(self):
        # 只比键不比值：「工作年限=5-10年」请求 vs「工作年限=5-10」实挂 不算失挂
        d = {"pages_fetched": 2, "count_dom": 10, "ok": True,
             "requested_filters": ["工作年限=5-10年"],
             "applied_filters": ["工作年限=5-10"]}
        self.assertEqual([f for f in self.gate.receipt_fails(d) if "未挂上" in f], [])

    def test_legacy_receipt_without_requested_still_works(self):
        d = {"pages_fetched": 1, "count_dom": 30, "ok": True, "applied_filters": ["教育经历=博士"]}
        self.assertTrue(any("未翻页" in f for f in self.gate.receipt_fails(d)))


if __name__ == "__main__":
    unittest.main()
