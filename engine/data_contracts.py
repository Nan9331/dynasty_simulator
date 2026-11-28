"""
数据契约自检（启动期 fail-fast；测试复用同一逻辑）。

分级约定（见 docs/canon.md §0 维护约定与 §4 数据来源裁决）：
- 数据文件缺失/损坏/必需 section 缺失 → **启动硬失败**；
- 跨文件契约破坏（功名、门面费、出身、位份档位、婚宴/聘礼成本顺序）→ **启动硬失败**；
- 已裁决的"有意例外"（商户婚宴/聘礼高于书香）以显式顺序断言锁定，防止被当成 bug 修掉；
- 运行时遇到旧存档缺键 → `game_data.warn_missing_data_key` 降级提示，不中断回合。

warnings 通道保留给将来"尚未裁决、先观察"的不变量；当前没有此类项。

调用方：
- `server/app.py` lifespan → `assert_data_contracts()`
- `main.py` CLI 启动 → `assert_data_contracts()`
- `tests/test_data_contracts.py` → `validate_data_contracts()`
"""

import logging

import engine.game_data as gd
from rules.career_validator import KEJU_PATH

_log = logging.getLogger(__name__)

EXPECTED_RANK_COUNT = 12
EXPECTED_ORIGIN_LEVELS = {1, 2, 3, 4, 5, 6}

# canon.md §4 已裁决：婚宴/聘礼基准的定价轴是"该阶层对排场的重视程度"，不是出身等级。
# 商户(3)好面子 > 书香(4)重礼节不重奢华 —— 这是有意倒挂，不是缺陷。
# 顺序：农家 < 寒门 < 书香 < 商户 < 官宦 < 勋贵
INTENTIONAL_ORIGIN_COST_ORDER = ("1", "2", "4", "3", "5", "6")
ORIGIN_COST_ORDER_LABEL = "农家<寒门<书香<商户<官宦<勋贵"
EXPECTED_CHILD_ALLOWANCE_KEYS = {"嫡出女", "嫡出男", "庶出女", "庶出男"}

# 每个数据文件必须存在且非空的 section
REQUIRED_SECTIONS = {
    "spouse_allowance.json": (
        "spouse_rank_level", "spouse_allowance", "origin_level",
        "child_allowance", "can_raise_children",
    ),
    "salary_table.json": (
        "salary_table", "living_cost", "facade_expense",
        "business_cost_ratio", "education_cost",
    ),
    "wedding_costs.json": (
        "wedding_base_cost", "tier_multiplier", "rank_multiplier",
        "remarriage_multiplier", "bride_price_estimate",
    ),
}


def _data_keys(mapping) -> set:
    """数据键集合：排除注释类键（_comment / comment）。"""
    if not isinstance(mapping, dict):
        return set()
    return {
        key for key in mapping
        if not str(key).startswith("_") and str(key) != "comment"
    }


def _section_present(value) -> bool:
    """section 存在且非空（兼容 dict/list/str/数值等不同形态）。"""
    if value is None:
        return False
    if isinstance(value, (dict, list, str)):
        return bool(value)
    return True


def _check_sections(filename: str, data, errors: list) -> None:
    if not isinstance(data, dict):
        errors.append(f"{filename} 顶层不是 JSON 对象")
        return
    for section in REQUIRED_SECTIONS[filename]:
        if not _section_present(data.get(section)):
            errors.append(f"{filename} 缺少必需 section 或为空：{section}")


def _check_spouse_contracts(spouse: dict, errors: list) -> None:
    levels = spouse.get("spouse_rank_level") or {}
    if not isinstance(levels, dict) or len(levels) != EXPECTED_RANK_COUNT:
        actual = len(levels) if isinstance(levels, dict) else "非字典"
        errors.append(f"spouse_rank_level 应为 {EXPECTED_RANK_COUNT} 档，实际 {actual}")
        return
    if sorted(levels.values()) != list(range(1, EXPECTED_RANK_COUNT + 1)):
        errors.append(f"spouse_rank_level 等级应连续为 1..{EXPECTED_RANK_COUNT}")

    rank_keys = set(levels)
    allowance_keys = _data_keys(spouse.get("spouse_allowance"))
    if allowance_keys != rank_keys:
        errors.append(
            "spouse_allowance 与 spouse_rank_level 档位不一致："
            f"仅出现在月银表={sorted(allowance_keys - rank_keys)}，"
            f"仅出现在等级表={sorted(rank_keys - allowance_keys)}"
        )
    can_raise_keys = _data_keys(spouse.get("can_raise_children"))
    if can_raise_keys != rank_keys:
        errors.append(
            "can_raise_children 与 spouse_rank_level 档位不一致："
            f"仅出现在 can_raise={sorted(can_raise_keys - rank_keys)}，"
            f"仅出现在等级表={sorted(rank_keys - can_raise_keys)}"
        )

    origin_values = spouse.get("origin_level") or {}
    if set(origin_values.values()) != EXPECTED_ORIGIN_LEVELS:
        errors.append(
            f"origin_level 的等级应覆盖 {sorted(EXPECTED_ORIGIN_LEVELS)}，"
            f"实际 {sorted(set(origin_values.values()))}"
        )

    child_keys = _data_keys(spouse.get("child_allowance"))
    if child_keys != EXPECTED_CHILD_ALLOWANCE_KEYS:
        errors.append(
            "child_allowance 档位不完整："
            f"缺失={sorted(EXPECTED_CHILD_ALLOWANCE_KEYS - child_keys)}，"
            f"多余={sorted(child_keys - EXPECTED_CHILD_ALLOWANCE_KEYS)}"
        )


def _check_salary_contracts(salary: dict, errors: list) -> None:
    table = salary.get("salary_table") or {}
    for title in KEJU_PATH:
        if title in gd.ZERO_SALARY_TITLES:
            continue
        if title not in table:
            errors.append(f"俸禄表缺少科举功名：{title}（科举路径 {KEJU_PATH}）")

    facade_shitu = (salary.get("facade_expense") or {}).get("仕途") or {}
    missing = sorted(_data_keys(facade_shitu) - set(_data_keys(table)))
    if missing:
        errors.append(
            f"门面费(仕途)有、俸禄表却没有的身份：{missing}"
            "（会表现为界面'无俸禄'）"
        )


def _check_wedding_contracts(wedding: dict, errors: list, warnings: list) -> None:
    base_cost = wedding.get("wedding_base_cost") or {}
    expected_keys = {str(level) for level in EXPECTED_ORIGIN_LEVELS}
    if set(base_cost) != expected_keys:
        errors.append(
            "wedding_base_cost 键应覆盖出身等级 1..6，"
            f"实际={sorted(base_cost)}"
        )

    bride_price_keys = _data_keys(wedding.get("bride_price_estimate"))
    if not expected_keys.issubset(bride_price_keys):
        errors.append(
            "bride_price_estimate 缺少出身等级键："
            f"{sorted(expected_keys - bride_price_keys)}"
        )

    _check_intentional_cost_order("wedding_base_cost", base_cost, errors)
    _check_intentional_cost_order(
        "bride_price_estimate", _data_values(wedding.get("bride_price_estimate"), expected_keys), errors
    )


def _data_values(mapping: dict, keys: set) -> dict:
    """从数据字典中取出指定键（忽略注释键），缺失的键不出现。"""
    if not isinstance(mapping, dict):
        return {}
    return {key: mapping[key] for key in keys if key in mapping}


def _check_intentional_cost_order(table_name: str, table: dict, errors: list) -> None:
    """锁定已裁决的出身成本顺序（商户高于书香）。

    若有人把数据改回"按出身等级单调"，这里会硬失败并提示先更新 canon §4 裁决——
    避免"有意设计被当成 bug 修掉"。
    """
    values = [table.get(level) for level in INTENTIONAL_ORIGIN_COST_ORDER]
    if not all(isinstance(value, (int, float)) for value in values):
        missing = [level for level, value in zip(INTENTIONAL_ORIGIN_COST_ORDER, values)
                   if not isinstance(value, (int, float))]
        errors.append(f"{table_name} 缺少出身等级键或值非数值：{missing}")
        return
    if values != sorted(values):
        errors.append(
            f"{table_name} 不符合已裁决的出身成本顺序（{ORIGIN_COST_ORDER_LABEL}）："
            + "，".join(
                f"{level}级={value}"
                for level, value in zip(INTENTIONAL_ORIGIN_COST_ORDER, values)
            )
            + "。商户高于书香是**有意设计**（商户好面子、书香重礼节），"
            "若要改回按等级单调，请先更新 docs/canon.md §4 裁决与测试"
        )


def validate_data_contracts(
    spouse_data: dict = None,
    salary_data: dict = None,
    wedding_data: dict = None,
) -> tuple:
    """校验数据契约。

    Args:
        spouse_data / salary_data / wedding_data: 可注入替身数据（测试用），
            缺省读取真实数据文件。

    Returns:
        (errors, warnings): errors 非空表示必须启动失败；warnings 仅记录。
    """
    spouse = gd.SPOUSE_ALLOWANCE_FILE if spouse_data is None else spouse_data
    salary = gd.SALARY_TABLE_FILE if salary_data is None else salary_data
    wedding = gd.WEDDING_COSTS_FILE if wedding_data is None else wedding_data

    errors: list = []
    warnings: list = []

    _check_sections("spouse_allowance.json", spouse, errors)
    _check_sections("salary_table.json", salary, errors)
    _check_sections("wedding_costs.json", wedding, errors)

    if not errors:  # 结构完整才做语义契约校验
        _check_spouse_contracts(spouse, errors)
        _check_salary_contracts(salary, errors)
        _check_wedding_contracts(wedding, errors, warnings)

    return errors, warnings


def assert_data_contracts() -> None:
    """启动期数据契约自检：错误 → 记录并抛 DataContractError（硬失败）。"""
    errors, warnings = validate_data_contracts()
    for warning in warnings:
        _log.warning("  ⚠️ 数据契约警告：%s", warning)
    if errors:
        for error in errors:
            _log.error("  ❌ 数据契约错误：%s", error)
        raise gd.DataContractError(
            "数据契约自检失败（启动中止）：\n- " + "\n- ".join(errors)
        )
    _log.info("✅ 数据契约自检通过（%d 个数据文件）", len(REQUIRED_SECTIONS))
