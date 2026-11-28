"""
叙事历史代际（Gate 2.5）测试。

问题：叙事历史只有前端写入（`POST /game/narrative-history` 覆盖写整个列表）。
读档 / 新游戏会替换叙事历史文件，但旧页面的迟到 POST 仍会把它覆盖回上一局内容。
方案 A：服务端维护 `narrative_epoch`，读档/新游戏时自增；客户端保存时带 epoch，
过期写入被拒绝。前端另需在回合开始时捕获 epoch（JS 侧逻辑，无 JS 测试基建，由构建+冒烟验证）。

运行：python -m unittest discover -s tests -v
"""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.database import GameDB, GameMeta  # noqa: E402
import server.game_session as gsc  # noqa: E402
import server.routes.game as game_routes  # noqa: E402
import server.routes.saves as save_routes  # noqa: E402
from server.game_session import GameSession  # noqa: E402


def _make_db(db_path, turn):
    db = GameDB(db_path)
    db.init_game_meta(GameMeta(current_turn=turn, current_season="春", current_year=1))
    db.close()


class _FakeManager:
    def __init__(self, session):
        self.session = session

    def get_or_create_user_session(self, user_id):
        return self.session


def _fake_request(session):
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(session_manager=_FakeManager(session), config={})
        ),
        state=SimpleNamespace(user_id="default"),
    )


class NarrativeEpochTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.session_db = os.path.join(self.tmp, "game.db")
        _make_db(self.session_db, turn=1)
        self.session = GameSession("test", self.session_db, {})
        self.session.db = GameDB(self.session_db)
        self.addCleanup(lambda: self.session.db and self.session.db.close())

    # ── 基础行为 ──
    def test_epoch_starts_at_zero(self):
        self.assertEqual(self.session.narrative_epoch, 0)

    def test_save_with_current_epoch_written(self):
        ok = self.session.save_narrative_history([{"type": "turn", "n": 1}], epoch=0)
        self.assertTrue(ok)
        path = self.session._narrative_history_path
        with open(path, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), [{"type": "turn", "n": 1}])

    def test_save_with_stale_epoch_rejected_and_file_untouched(self):
        path = self.session._narrative_history_path
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"type": "init", "n": 0}], f)

        # 模拟读档/新游戏推进代际
        self.session.narrative_epoch = 1
        ok = self.session.save_narrative_history([{"type": "stale", "n": 9}], epoch=0)

        self.assertFalse(ok)
        with open(path, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), [{"type": "init", "n": 0}])

    def test_save_without_epoch_still_allowed(self):
        # 兼容旧前端：不带 epoch 时不做校验
        self.assertTrue(self.session.save_narrative_history([{"type": "legacy"}], epoch=None))

    # ── 新游戏 ──
    def test_new_game_resets_history_and_bumps_epoch(self):
        path = self.session._narrative_history_path
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"type": "turn"}], f)

        with mock.patch.object(gsc, "init_world", return_value={}), \
             mock.patch.object(gsc, "serialize_full_state", return_value={}):
            result = self.session.new_game()

        self.assertEqual(result["narrative_epoch"], 1)
        self.assertEqual(self.session.narrative_epoch, 1)
        self.assertFalse(os.path.exists(path), "新游戏应清空叙事历史文件")
        self.assertEqual(self.session._narrative_history, [])

    def test_stale_write_after_new_game_rejected(self):
        with mock.patch.object(gsc, "init_world", return_value={}), \
             mock.patch.object(gsc, "serialize_full_state", return_value={}):
            self.session.new_game()
        self.assertFalse(self.session.save_narrative_history([{"type": "old"}], epoch=0))

    # ── 读档 ──
    def test_load_save_bumps_epoch_and_rejects_old_epoch(self):
        save_db = os.path.join(self.tmp, "save_1.db")
        _make_db(save_db, turn=99)

        save_routes._replace_session_db(self.session, save_db)

        self.assertEqual(self.session.narrative_epoch, 1)
        self.assertEqual(self.session.db.get_current_turn(), 99)
        self.assertFalse(self.session.save_narrative_history([{"type": "old"}], epoch=0))
        self.assertTrue(self.session.save_narrative_history([{"type": "current"}], epoch=1))

    # ── 路由层 ──
    def test_get_route_returns_epoch(self):
        request = _fake_request(self.session)
        payload = asyncio.run(game_routes.get_narrative_history(request))
        self.assertIn("history", payload)
        self.assertEqual(payload["epoch"], 0)

    def test_post_route_reports_stale(self):
        request = _fake_request(self.session)
        self.session.narrative_epoch = 1
        body = game_routes.NarrativeHistoryRequest(history=[{"type": "old"}], epoch=0)
        payload = asyncio.run(game_routes.save_narrative_history(body, request))
        self.assertFalse(payload["success"])
        self.assertTrue(payload["stale"])
        self.assertEqual(payload["epoch"], 1)

        body = game_routes.NarrativeHistoryRequest(history=[{"type": "current"}], epoch=1)
        payload = asyncio.run(game_routes.save_narrative_history(body, request))
        self.assertTrue(payload["success"])
        self.assertFalse(payload["stale"])


if __name__ == "__main__":
    unittest.main()
