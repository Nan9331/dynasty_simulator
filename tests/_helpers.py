"""
测试共用夹具：每个用例一个独立的临时 SQLite 库。

不依赖外部 API，也不读写仓库内 data/ 与存档目录；
`tests/_helpers.py` 不会被 unittest discovery 当作测试文件（只匹配 test*.py）。
"""

import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.database import GameDB  # noqa: E402


class DbTestCase(unittest.TestCase):
    """提供临时 GameDB 与常用插入辅助方法的基类。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = GameDB(os.path.join(self._tmp.name, "test.db"))
        self.addCleanup(self.db.close)

    def add_child(self, name, sex="女", age=16, **kwargs):
        data = {
            "name": name,
            "sex": sex,
            "age": age,
            "is_alive": True,
            "is_married": False,
            "spouse_info": "",
        }
        data.update(kwargs)
        return self.db.add_child(data)

    def add_npc(self, name, sex="男", **kwargs):
        data = {
            "name": name,
            "sex": sex,
            "age": 25,
            "is_alive": True,
            "notes": "",
            "life_events": "[]",
        }
        data.update(kwargs)
        return self.db.add_npc(data)

    def add_spouse(self, name, notes="", **kwargs):
        data = {"name": name, "notes": notes, "is_alive": True}
        data.update(kwargs)
        return self.db.add_spouse(data)

    def child(self, name):
        for c in self.db.get_children(alive=False):
            if c.name == name:
                return c
        self.fail(f"未找到子嗣 {name}")

    def spouse(self, name):
        for s in self.db.get_spouses(alive=False):
            if s.name == name:
                return s
        self.fail(f"未找到配偶 {name}")
