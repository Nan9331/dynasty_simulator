"""
存档 / 读档竞态处理测试（Gate 2）。

背景：`b289a3d` 曾用 rename（inode 语义）实现回合中读档的安全切换，
被 `a4aa6c9` 误删后，回合中读档会关闭回合线程正在使用的连接（SIGSEGV 风险）、
回合中存档会做 WAL checkpoint 与并发写入冲突。
这里锁定恢复后的行为：
- 忙碌读档：不关闭旧连接，旧连接继续指向被 rename 的旧 inode；
- 空闲读档：关闭旧连接、清理旧文件；
- 忙碌存档：跳过 WAL checkpoint；
- 孤儿 `.old_*` 文件会被清理。
"""

import glob
import json
import os
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.database import GameDB, GameMeta  # noqa: E402
import server.routes.saves as saves  # noqa: E402


def _make_db(db_path, turn):
    """创建带指定回合号的数据库文件并关闭。"""
    db = GameDB(db_path)
    db.init_game_meta(GameMeta(current_turn=turn, current_season="春", current_year=1))
    db.close()


class FakeSession:
    """最小会话替身：只暴露 saves 路由竞态处理需要的字段。"""

    def __init__(self, db_path, busy=False, db=None):
        self.db_path = db_path
        self.db = db or GameDB(db_path)
        self._busy = busy
        self._old_dbs = []
        self._narrative_history = []

    @property
    def is_busy(self):
        return self._busy

    def load_narrative_history(self):
        path = saves._narrative_path(self.db_path)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                self._narrative_history = json.load(f)
        else:
            self._narrative_history = []
        return self._narrative_history


class FakeConn:
    def __init__(self):
        self.statements = []

    def execute(self, sql, *args):
        self.statements.append(sql)


class FakeDB:
    def __init__(self):
        self.conn = FakeConn()


class FakeSessionWithFakeDB:
    def __init__(self, db_path, busy):
        self.db_path = db_path
        self.db = FakeDB()
        self._busy = busy
        self._narrative_history = []

    @property
    def is_busy(self):
        return self._busy

    def load_narrative_history(self):
        return self._narrative_history


class SaveLoadRaceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.session_db = os.path.join(self.tmp, "session.db")
        self.save_db = os.path.join(self.tmp, "save_1.db")
        _make_db(self.session_db, turn=1)
        _make_db(self.save_db, turn=99)

    def tearDown(self):
        for name in os.listdir(self.tmp):
            path = os.path.join(self.tmp, name)
            if name.endswith(".db"):
                try:
                    conn = sqlite3.connect(path)
                    conn.close()
                except sqlite3.Error:
                    pass

    # ── 忙碌读档 ──
    def test_busy_load_keeps_old_connection_alive(self):
        session = FakeSession(self.session_db, busy=True)
        old_db = session.db

        saves._replace_session_db(session, self.save_db)

        self.assertIsNot(session.db, old_db)
        self.assertEqual(session.db.get_current_turn(), 99)
        # 旧连接未被 close，仍可读写旧文件（inode 语义）
        self.assertEqual(old_db.get_current_turn(), 1)
        old_db.conn.execute("UPDATE game_meta SET current_turn=5")
        old_db.conn.commit()
        self.assertEqual(session.db.get_current_turn(), 99, "新旧数据库文件必须隔离")
        self.assertFalse(session.is_busy, "忙碌读档后会话立即可用")
        self.assertIn(old_db, session._old_dbs, "旧连接引用需保留，防止被 GC")
        self.assertTrue(
            glob.glob(os.path.join(self.tmp, "session.db.old_*")),
            "忙碌读档应把旧库文件 rename 为 .old_* 而不是删除",
        )

    def test_busy_load_cleans_previous_old_files(self):
        session = FakeSession(self.session_db, busy=True)
        saves._replace_session_db(session, self.save_db)
        first_old = [os.path.basename(p) for p in glob.glob(
            os.path.join(self.tmp, "session.db.old_*"))]

        # 再次忙碌读档前，先把会话标记为忙碌（模拟下一回合正在执行）
        _make_db(self.save_db + ".tmp", turn=7)
        os.replace(self.save_db + ".tmp", self.save_db)
        session._busy = True
        saves._replace_session_db(session, self.save_db)

        for name in first_old:
            self.assertFalse(
                os.path.exists(os.path.join(self.tmp, name)),
                f"上一次的孤儿文件应被清理：{name}",
            )

    # ── 空闲读档 ──
    def test_idle_load_closes_old_connection(self):
        session = FakeSession(self.session_db, busy=False)
        old_db = session.db

        saves._replace_session_db(session, self.save_db)

        self.assertEqual(session.db.get_current_turn(), 99)
        with self.assertRaises(sqlite3.ProgrammingError):
            old_db.get_current_turn()
        self.assertEqual(
            glob.glob(os.path.join(self.tmp, "session.db.old_*")), [],
            "空闲读档不应留下 .old_* 文件",
        )

    # ── 存档 ──
    def test_snapshot_skips_checkpoint_when_busy(self):
        session = FakeSessionWithFakeDB(self.session_db, busy=True)
        dest = os.path.join(self.tmp, "snap.db")
        saves._snapshot_session_db(session, dest)
        self.assertFalse(
            any("wal_checkpoint" in sql for sql in session.db.conn.statements),
            "忙碌时不应执行 WAL checkpoint",
        )

    def test_snapshot_checkpoints_when_idle(self):
        session = FakeSessionWithFakeDB(self.session_db, busy=False)
        dest = os.path.join(self.tmp, "snap.db")
        saves._snapshot_session_db(session, dest)
        self.assertTrue(
            any("wal_checkpoint" in sql for sql in session.db.conn.statements),
            "空闲时应执行 WAL checkpoint 保证存档完整",
        )

    def test_snapshot_copies_narrative_history(self):
        narrative_path = saves._narrative_path(self.session_db)
        payload = [{"turn": 1, "text": "开局"}]
        with open(narrative_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        session = FakeSessionWithFakeDB(self.session_db, busy=False)
        dest = os.path.join(self.tmp, "snap.db")

        saves._snapshot_session_db(session, dest)

        with open(saves._narrative_path(dest), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), payload)

    def test_load_syncs_narrative_history(self):
        payload = [{"turn": 99, "text": "读档后"}]
        with open(saves._narrative_path(self.save_db), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        session = FakeSession(self.session_db, busy=True)

        saves._replace_session_db(session, self.save_db)

        self.assertEqual(session._narrative_history, payload)

    # ── 孤儿文件清理 ──
    def test_cleanup_old_db_files(self):
        stale = [
            self.session_db + ".old_111",
            self.session_db + ".old_111-wal",
            os.path.join(self.tmp, "other.db.old_111"),
        ]
        for path in stale:
            with open(path, "w", encoding="utf-8") as f:
                f.write("x")

        saves._cleanup_old_db_files(self.session_db)

        self.assertFalse(os.path.exists(stale[0]))
        self.assertFalse(os.path.exists(stale[1]))
        self.assertTrue(os.path.exists(stale[2]), "不应误删其他数据库的孤儿文件")


if __name__ == "__main__":
    unittest.main()
