"""
数据文件唯一加载入口 + 模块级共享常量。

设计原则（见 docs/canon.md §0 与 §4）：
- `data/*.json` 是数值与参数的唯一事实源；
- 数据文件缺失/损坏时直接抛 `DataContractError`（fail-fast），
  不再静默回退到代码内的硬编码副本（"数据与代码不一致"的温床）；
- 引擎各模块共享这里的常量，避免同一份数据存在多份副本。
"""

import json
import logging
import os
from typing import Any

_log = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")


class DataContractError(RuntimeError):
    """数据文件缺失/损坏/契约不满足（启动期硬失败）。"""


def load_required_json(filename: str) -> dict:
    """加载必需的数据文件；缺失/解析失败/顶层非对象时抛 DataContractError。"""
    path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(path):
        raise DataContractError(f"必需数据文件缺失：{path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        raise DataContractError(f"数据文件读取/解析失败：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise DataContractError(f"数据文件顶层必须是 JSON 对象：{path}")
    return data


# ─── 数据文件（导入即加载，失败即抛错）───
SPOUSE_ALLOWANCE_FILE = load_required_json("spouse_allowance.json")
SALARY_TABLE_FILE = load_required_json("salary_table.json")
WEDDING_COSTS_FILE = load_required_json("wedding_costs.json")

# ─── 后宅 / 出身 ───
SPOUSE_RANK_LEVEL: dict = SPOUSE_ALLOWANCE_FILE.get("spouse_rank_level", {})
SPOUSE_CAN_RAISE: dict = SPOUSE_ALLOWANCE_FILE.get("can_raise_children", {})
SPOUSE_ALLOWANCE: dict = SPOUSE_ALLOWANCE_FILE.get("spouse_allowance", {})
ORIGIN_LEVEL: dict = SPOUSE_ALLOWANCE_FILE.get("origin_level", {})
ORIGIN_LEVEL_ALIASES: dict = SPOUSE_ALLOWANCE_FILE.get("origin_level_aliases", {})
ORIGIN_MATCH_RULES: dict = SPOUSE_ALLOWANCE_FILE.get("origin_match_rules", {})
ORIGIN_ALLOWANCE_SCALE: dict = SPOUSE_ALLOWANCE_FILE.get("origin_allowance_scale", {})
CHILD_ALLOWANCE: dict = SPOUSE_ALLOWANCE_FILE.get("child_allowance", {})

# ─── 财务 ───
SALARY_TABLE: dict = SALARY_TABLE_FILE.get("salary_table", {})
LIVING_COST: dict = SALARY_TABLE_FILE.get("living_cost", {})
FACADE_EXPENSE: dict = SALARY_TABLE_FILE.get("facade_expense", {})
BUSINESS_COST_RATIO: dict = SALARY_TABLE_FILE.get("business_cost_ratio", {})
EDUCATION_COST: dict = SALARY_TABLE_FILE.get("education_cost", {})

# ─── 婚仪 ───
WEDDING_BASE_COST: dict = WEDDING_COSTS_FILE.get("wedding_base_cost", {})
BRIDE_PRICE_ESTIMATE: dict = WEDDING_COSTS_FILE.get("bride_price_estimate", {})
RANK_MULTIPLIER: dict = WEDDING_COSTS_FILE.get("rank_multiplier", {})
TIER_MULTIPLIER: dict = WEDDING_COSTS_FILE.get("tier_multiplier", {})

# canon.md 已裁决：白身在俸禄表中未列明，按"未列明=0"处理，不视为数据缺键
ZERO_SALARY_TITLES = {"白身"}


# ─── 运行时缺键告警（不中断回合，每键仅提示一次）───
_warned_missing_keys: set = set()


def warn_missing_data_key(scope: str, key: Any, fallback: Any = None) -> None:
    """运行时数据缺键：warning 一次（每键），不中断回合。

    启动期的 `engine/data_contracts.py` 已负责把"结构性缺键"硬失败掉；
    这里只兜住"旧存档里已消失的位份/功名"等兼容性场景。
    """
    marker = f"{scope}::{key}"
    if marker in _warned_missing_keys:
        return
    _warned_missing_keys.add(marker)
    _log.warning(
        "  ⚠️ 数据缺键 [%s] %r 未在 data/*.json 中定义，使用回退值 %r"
        "（每键仅提示一次，请检查数据文件）",
        scope, key, fallback,
    )


def get_with_warn(table: dict, key: Any, default: Any, scope: str) -> Any:
    """从数据字典取值；缺键时告警（每键一次）并返回默认值，不回退整表。"""
    if isinstance(table, dict) and key in table:
        return table[key]
    warn_missing_data_key(scope, key, default)
    return default
