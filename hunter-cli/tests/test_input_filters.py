"""输入框型筛选器（年龄/期望年薪/毕业院校/专业名称）单测（2026-12-30）：
值解析 → 填充计划。交互层（hover/阴影框/确定）依赖真实页面，由 --pages 1 冒烟验证。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hlc.search import _fill_plan, _label_regex, _parse_input_value


class LabelRegexTest(unittest.TestCase):
    """猎聘两字标签用 U+2003 EM SPACE + U+00A0 撑开对齐（「年　　龄：」），
    标签匹配必须容忍字符间空白，且不能误伤四字标签行。"""

    def test_two_char_label_matches_padded_text(self):
        self.assertRegex("年\u2003\u2003\xa0龄：", _label_regex("年龄"))
        self.assertRegex("性\u2003\u2003\xa0别：", _label_regex("性别"))

    def test_plain_labels_still_match(self):
        self.assertRegex("年龄：", _label_regex("年龄"))
        self.assertRegex("教育经历：", _label_regex("教育经历"))
        self.assertRegex("期望年薪：", _label_regex("期望年薪"))

    def test_no_false_positive_on_similar_rows(self):
        self.assertNotRegex("工作年限：", _label_regex("年龄"))
        self.assertNotRegex("目前年薪：", _label_regex("期望年薪"))
        self.assertNotRegex("期望城市：", _label_regex("期望年薪"))


class ParseInputValueTest(unittest.TestCase):
    def test_range(self):
        self.assertEqual(_parse_input_value("23-33"), ("range", 23, 33))
        self.assertEqual(_parse_input_value("50-100"), ("range", 50, 100))
        self.assertEqual(_parse_input_value("35-45"), ("range", 35, 45))

    def test_range_whitespace_tolerant(self):
        self.assertEqual(_parse_input_value("23 - 33"), ("range", 23, 33))
        self.assertEqual(_parse_input_value(" 50-100 "), ("range", 50, 100))

    def test_range_separators(self):
        self.assertEqual(_parse_input_value("23~33"), ("range", 23, 33))
        self.assertEqual(_parse_input_value("23－33"), ("range", 23, 33))

    def test_single_number_is_min_only(self):
        self.assertEqual(_parse_input_value("35"), ("min", 35))

    def test_text(self):
        self.assertEqual(_parse_input_value("材料"), ("text", "材料"))
        self.assertEqual(_parse_input_value("清华大学"), ("text", "清华大学"))

    def test_garbage_is_text(self):
        self.assertEqual(_parse_input_value("a-b"), ("text", "a-b"))


class FillPlanTest(unittest.TestCase):
    def test_range_fills_two_boxes_in_order(self):
        self.assertEqual(_fill_plan(("range", 23, 33)), [(0, "23"), (1, "33")])

    def test_min_fills_first_box_only(self):
        self.assertEqual(_fill_plan(("min", 35)), [(0, "35")])

    def test_text_fills_first_box(self):
        self.assertEqual(_fill_plan(("text", "材料")), [(0, "材料")])


if __name__ == "__main__":
    unittest.main()
