"""
配偶 / NPC 两表同步测试（P0-B fix#1/#2 的行为回归）。

保护的核心不变量：同一人物不得同时以"存活"状态存在于 `spouses` 与 `npcs` 两张表，
否则前端人物 Tab 重复、AI 人物一览矛盾、NPC 调度器还会给夫郎生成独立行为。

覆盖：
1. 入府后清理同名 NPC（迁移 notes/life_events）且清理异常不中断入府本体；
2. 旧存档重名 NPC 每回合清理：仅限男性、迁移叙事信息、幂等。

运行：python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _helpers import DbTestCase  # noqa: E402

import engine.turn_executor as te  # noqa: E402


class EnrollCleanupGuardTest(DbTestCase):
    """入府后的 NPC 清理异常不应中断入府流程。"""

    def _add_candidate(self, name="苏文秀"):
        return self.db.add_spouse_candidate({
            "name": name,
            "age": 22,
            "origin": "书香门第",
            "ability": 60,
            "personality": "温和",
            "appearance": 70,
            "health": 80,
            "family_brief": "县学教谕之子",
            "intended_rank": "正夫",
            "candidate_type": "test",
            "generated_turn": 1,
        })

    def test_cleanup_exception_does_not_break_enrollment(self):
        self._add_candidate()
        with mock.patch.object(
            te, "_cleanup_npc_after_spouse_enrollment",
            side_effect=RuntimeError("模拟清理失败"),
        ):
            te._try_enroll_spouse(self.db, "迎娶苏文秀为正夫", 1)
        names = [s.name for s in self.db.get_spouses(alive=False)]
        self.assertIn("苏文秀", names)

    def test_cleanup_marks_duplicate_npc_dead_and_migrates_notes(self):
        self._add_candidate()
        self.add_npc(
            "苏文秀", sex="男",
            notes="府学旧识，善《春秋》",
            life_events='["中秀才"]',
        )
        te._try_enroll_spouse(self.db, "迎娶苏文秀为正夫", 1)
        self.assertIsNone(self.db.get_npc_by_name("苏文秀", alive=True))
        spouse = self.spouse("苏文秀")
        self.assertIn("入府前近况", spouse.notes)
        self.assertIn("入府前经历", spouse.notes)


class StaleSpouseCleanupTest(DbTestCase):
    """旧存档中与配偶重名的 NPC 清理（限男性 + 迁移叙事信息 + 幂等）。"""

    def test_male_duplicate_cleaned_and_notes_migrated(self):
        self.add_spouse("吴淑安", notes="第3回合迎娶")
        self.add_npc("吴淑安", sex="男", notes="常来拜访", life_events='["中举"]')
        self.add_npc("周明慧", sex="女")

        te._cleanup_stale_spouse_npcs(self.db)

        self.assertIsNone(self.db.get_npc_by_name("吴淑安", alive=True))
        notes = self.spouse("吴淑安").notes
        self.assertIn("第3回合迎娶", notes)
        self.assertIn("入府前近况：常来拜访", notes)
        self.assertIn("入府前经历", notes)
        self.assertIsNotNone(self.db.get_npc_by_name("周明慧", alive=True))

    def test_female_namesake_not_cleaned(self):
        self.add_spouse("吴淑安")
        self.add_npc("吴淑安", sex="女")
        te._cleanup_stale_spouse_npcs(self.db)
        self.assertIsNotNone(self.db.get_npc_by_name("吴淑安", alive=True))

    def test_idempotent(self):
        self.add_spouse("吴淑安", notes="第3回合迎娶")
        self.add_npc("吴淑安", sex="男", notes="常来拜访")
        te._cleanup_stale_spouse_npcs(self.db)
        notes_first = self.spouse("吴淑安").notes
        te._cleanup_stale_spouse_npcs(self.db)
        self.assertEqual(self.spouse("吴淑安").notes, notes_first)
        dead = self.db.get_npc_by_name("吴淑安", alive=False)
        self.assertEqual(dead.notes.count("旧存档清理"), 1)

    def test_no_spouses_is_noop(self):
        self.add_npc("吴淑安", sex="男")
        te._cleanup_stale_spouse_npcs(self.db)
        self.assertIsNotNone(self.db.get_npc_by_name("吴淑安", alive=True))


class MarriageTitleExtractionTest(DbTestCase):
    """fix: 婚姻标题提取需剥离动作/位份后缀（Gate 3 冒烟发现"石安柔过门"问题）。"""

    def test_plain_title(self):
        self.assertEqual(te._extract_spouse_info_from_title("迎娶张惠兰"), ("张惠兰", ""))

    def test_rank_suffix(self):
        self.assertEqual(
            te._extract_spouse_info_from_title("迎娶李淑文为正夫"), ("李淑文", "正夫")
        )
        self.assertEqual(
            te._extract_spouse_info_from_title("纳王柔秋为侧夫"), ("王柔秋", "侧夫")
        )

    def test_trailing_action_word_stripped(self):
        # Gate 3 冒烟实际出现的标题
        self.assertEqual(
            te._extract_spouse_info_from_title("择日迎娶石安柔过门"), ("石安柔", "")
        )
        self.assertEqual(
            te._extract_spouse_info_from_title("风光迎娶苏文秀过门"), ("苏文秀", "")
        )

    def test_rank_without_wei(self):
        self.assertEqual(
            te._extract_spouse_info_from_title("迎娶李淑文正夫"), ("李淑文", "正夫")
        )


if __name__ == "__main__":
    unittest.main()
