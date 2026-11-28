"""
子嗣婚姻状态测试（P0-B fix#6 的行为回归）。

覆盖两条通路：
1. AI 结构化字段 `child_marriage` 回写 `children.is_married/spouse_info`，含防重婚；
2. AI 忘填字段时，从 `family_events` 做高置信兜底扫描，
   必须满足"婚姻动词 + 子嗣名主语/宾语位 + 可解析合法配偶名"才写库，
   否则只记 warning（避免误标后不可逆）。

运行：python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _helpers import DbTestCase  # noqa: E402

import engine.turn_executor as te  # noqa: E402


class HandleChildMarriageTest(DbTestCase):
    """结构化字段 child_marriage 回写（主通路）。"""

    def test_structured_marriage_written(self):
        self.add_child("陆承玥")
        te._handle_child_marriage(self.db, {
            "child_marriage": {
                "child_name": "陆承玥",
                "spouse_name": "李文轩",
                "spouse_family": "本地商户之男",
                "context": "门当户对，两家欢喜",
            }
        })
        c = self.child("陆承玥")
        self.assertTrue(c.is_married)
        self.assertEqual(c.spouse_info, "李文轩（本地商户之男）")

    def test_remarriage_blocked(self):
        self.add_child("陆承玥")
        for spouse in ("李文轩", "另一人"):
            te._handle_child_marriage(self.db, {
                "child_marriage": {"child_name": "陆承玥", "spouse_name": spouse}
            })
        self.assertEqual(self.child("陆承玥").spouse_info, "李文轩")


class ScanChildMarriageTest(DbTestCase):
    """family_events 高置信兜底扫描。"""

    def test_dict_event_records_marriage(self):
        self.add_child("陆承瑾")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "次女成婚",
                "description": "陆承瑾与张自远喜结连理，两家大办喜事。",
            }]
        })
        c = self.child("陆承瑾")
        self.assertTrue(c.is_married)
        self.assertEqual(c.spouse_info, "张自远")

    def test_servant_wedding_is_not_child_marriage(self):
        self.add_child("陆承珏")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "侍女出嫁",
                "description": "陆承珏的贴身侍女出嫁，府中张灯结彩。",
            }]
        })
        self.assertFalse(self.child("陆承珏").is_married)

    def test_attending_wedding_is_not_child_marriage(self):
        self.add_child("陆承珏")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "观礼",
                "description": "陆承珏出席表姐出嫁典礼，观礼而归。",
            }]
        })
        self.assertFalse(self.child("陆承珏").is_married)

    def test_engagement_is_not_marriage(self):
        self.add_child("陆承瑾")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "议亲",
                "description": "陆承瑾与张自远订婚，尚未成婚。",
            }]
        })
        self.assertFalse(self.child("陆承瑾").is_married)

    def test_unresolved_spouse_is_not_written(self):
        self.add_child("陆承玥")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "出嫁",
                "description": "陆承玥出嫁了，府中大喜。",
            }]
        })
        self.assertFalse(self.child("陆承玥").is_married)

    def test_string_event_supported(self):
        self.add_child("陆承瑾")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": ["陆承瑾嫁给张自远，两家结亲。"]
        })
        c = self.child("陆承瑾")
        self.assertTrue(c.is_married)
        self.assertEqual(c.spouse_info, "张自远")

    def test_simple_family_name_is_not_person(self):
        self.add_child("陆承瑾")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "嫁入",
                "description": "陆承瑾嫁入李家，从此别居。",
            }]
        })
        self.assertFalse(self.child("陆承瑾").is_married)

    def test_married_child_skipped(self):
        self.add_child("陆承瑾", is_married=True, spouse_info="旧人")
        te._scan_child_marriage_from_narrative(self.db, {
            "family_events": [{
                "title": "成婚",
                "description": "陆承瑾与张自远喜结连理。",
            }]
        })
        self.assertEqual(self.child("陆承瑾").spouse_info, "旧人")

    def test_empty_or_malformed_input_is_safe(self):
        for narrative in ({}, {"family_events": None}, {"family_events": [None, 3]}):
            te._scan_child_marriage_from_narrative(self.db, narrative)


if __name__ == "__main__":
    unittest.main()
