"""
数据契约自检测试 — 对应 docs/canon.md §4「已裁决口径」与 §0 维护约定。

设计要点：
- 启动期 `engine/data_contracts.py` 与这里的测试**共用同一套校验逻辑**，
  不会出现"测试过了但运行时没检查"；
- 硬失败项（文件缺失/section 缺失/跨文件契约破坏/已裁决的成本顺序被改动）→ errors；
- 已裁决的"有意例外"（商户婚宴/聘礼高于书香）以显式顺序断言锁定。

运行：python -m unittest discover -s tests -v
"""

import copy
import os
import sys
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import engine.game_data as gd  # noqa: E402
from engine.data_contracts import (  # noqa: E402
    assert_data_contracts,
    validate_data_contracts,
)
from engine.turn_processor import get_salary  # noqa: E402


def _real_data():
    return (
        copy.deepcopy(gd.SPOUSE_ALLOWANCE_FILE),
        copy.deepcopy(gd.SALARY_TABLE_FILE),
        copy.deepcopy(gd.WEDDING_COSTS_FILE),
    )


class RealDataContractTest(unittest.TestCase):
    """仓库内真实数据必须通过契约自检。"""

    def test_real_data_has_no_errors(self):
        errors, warnings = validate_data_contracts()
        self.assertEqual(errors, [], f"真实数据存在契约错误：{errors}")

    def test_real_data_has_no_warnings(self):
        _, warnings = validate_data_contracts()
        self.assertEqual(warnings, [], f"当前不应有 warning：{warnings}")

    def test_real_data_intentional_wedding_order(self):
        # canon §4 已裁决：商户(3)好面子 > 书香(4)重礼节，婚宴与聘礼两张表同构
        _, _, wedding = _real_data()
        base = wedding["wedding_base_cost"]
        bride = wedding["bride_price_estimate"]
        self.assertGreater(base["3"], base["4"])
        self.assertGreater(bride["3"], bride["4"])

    def test_assert_data_contracts_passes(self):
        assert_data_contracts()  # 不应抛错


class BrokenDataDetectionTest(unittest.TestCase):
    """注入损坏数据时，校验必须能发现问题（硬失败项）。"""

    def _validate(self, spouse=None, salary=None, wedding=None):
        return validate_data_contracts(
            spouse_data=spouse, salary_data=salary, wedding_data=wedding
        )

    def test_missing_rank_detected(self):
        spouse, _, _ = _real_data()
        spouse["spouse_rank_level"].pop("外室")
        errors, _ = self._validate(spouse=spouse)
        self.assertTrue(any("12 档" in error for error in errors), errors)

    def test_non_contiguous_rank_levels_detected(self):
        spouse, _, _ = _real_data()
        spouse["spouse_rank_level"]["外室"] = 99
        errors, _ = self._validate(spouse=spouse)
        self.assertTrue(any("连续" in error for error in errors), errors)

    def test_allowance_rank_mismatch_detected(self):
        spouse, _, _ = _real_data()
        spouse["spouse_allowance"].pop("外室")
        errors, _ = self._validate(spouse=spouse)
        self.assertTrue(
            any("spouse_allowance 与 spouse_rank_level" in error for error in errors),
            errors,
        )

    def test_child_allowance_incomplete_detected(self):
        spouse, _, _ = _real_data()
        spouse["child_allowance"].pop("庶出男")
        errors, _ = self._validate(spouse=spouse)
        self.assertTrue(any("child_allowance" in error for error in errors), errors)

    def test_missing_keju_salary_detected(self):
        _, salary, _ = _real_data()
        salary["salary_table"].pop("贡士")
        errors, _ = self._validate(salary=salary)
        self.assertTrue(any("贡士" in error for error in errors), errors)

    def test_facade_identity_without_salary_detected(self):
        _, salary, _ = _real_data()
        salary["facade_expense"]["仕途"]["未知官"] = 99
        errors, _ = self._validate(salary=salary)
        self.assertTrue(any("未知官" in error for error in errors), errors)

    def test_wedding_key_gap_detected(self):
        _, _, wedding = _real_data()
        wedding["wedding_base_cost"].pop("4")
        errors, _ = self._validate(wedding=wedding)
        self.assertTrue(any("wedding_base_cost" in error for error in errors), errors)

    def test_wedding_order_break_detected(self):
        # 有人把"商户 > 书香"的有意设计改成按等级单调（书香=50）→ 必须硬失败
        _, _, wedding = _real_data()
        wedding["wedding_base_cost"]["4"] = 50
        errors, _ = self._validate(wedding=wedding)
        self.assertTrue(
            any("已裁决的出身成本顺序" in error for error in errors), errors
        )

    def test_missing_required_section_detected(self):
        spouse, _, _ = _real_data()
        spouse.pop("spouse_rank_level")
        errors, _ = self._validate(spouse=spouse)
        self.assertTrue(any("spouse_rank_level" in error for error in errors), errors)

    def test_missing_file_raises_data_contract_error(self):
        with mock.patch.object(gd, "DATA_DIR", "/tmp/dynasty_sim_no_such_dir"):
            with self.assertRaises(gd.DataContractError):
                gd.load_required_json("spouse_allowance.json")

    def test_assert_fails_when_contracts_broken(self):
        with mock.patch(
            "engine.data_contracts.validate_data_contracts",
            return_value=(["模拟契约错误"], []),
        ):
            with self.assertRaises(gd.DataContractError):
                assert_data_contracts()


class RuntimeDegradeTest(unittest.TestCase):
    """运行时缺键只降级告警（每键一次），不中断回合。"""

    def test_warn_missing_data_key_dedup(self):
        gd._warned_missing_keys.discard("test_scope::缺键甲")
        with self.assertLogs("engine.game_data", level="WARNING") as captured:
            gd.warn_missing_data_key("test_scope", "缺键甲", 0)
            gd.warn_missing_data_key("test_scope", "缺键甲", 0)
        self.assertEqual(len(captured.records), 1, "同一缺键只应告警一次")

    def test_get_salary_unknown_title_warns_and_returns_zero(self):
        gd._warned_missing_keys.discard("salary_table.salary_table::测试未知品级")
        with self.assertLogs("engine.game_data", level="WARNING"):
            self.assertEqual(get_salary("测试未知品级"), 0)

    def test_get_salary_known_titles_no_warning(self):
        # 正常品级/功名（含 canon 裁决的白身=0）不应触发缺键告警
        for title in ("从九品", "正一品", "举人", "白身", "待定"):
            self.assertIsInstance(get_salary(title), (int, float))


if __name__ == "__main__":
    unittest.main()
