"""
发展路线护栏 — 校验晋升合理性

设计理念："程序设护栏，AI 主叙事"
- 程序负责：定义合法路径、校验跳级、检查最低属性要求、晋升后数值效果
- AI 负责：判断何时触发晋升、生成晋升事件叙事、决定晋升结果

参考 155 回合游戏记录中的仕途进程：
白身→举人→从九品→正九品→从八品→…→正一品→宰相
每次晋升都是 AI 叙事驱动的事件，程序只做防荒谬校验。
"""

from dataclasses import dataclass
from typing import Optional


# ═══════════════════════════════════════════
# 科举路径（功名系统）
# ═══════════════════════════════════════════

KEJU_PATH = ["白身", "秀才", "举人", "贡士", "进士"]

# 科举功名最低属性要求
KEJU_REQUIREMENTS = {
    "秀才": {"intelligence": 45},
    "举人": {"intelligence": 60},
    "贡士": {"intelligence": 75},   # P4A-fix12: 会试中者为贡士
    "进士": {"intelligence": 78},   # 殿试门槛略高于会试
}


# ═══════════════════════════════════════════
# 文官品级路径（从低到高）
# ═══════════════════════════════════════════

CIVIL_RANKS = [
    "无品",
    "从九品", "正九品",
    "从八品", "正八品",
    "从七品", "正七品",
    "从六品", "正六品",
    "从五品", "正五品",
    "从四品", "正四品",
    "从三品", "正三品",
    "从二品", "正二品",
    "从一品", "正一品",
]

# 文官品级索引映射（方便查找级差）
_CIVIL_RANK_INDEX = {r: i for i, r in enumerate(CIVIL_RANKS)}

# 文官晋升最低属性要求（只在关键节点设门槛）
CIVIL_RANK_REQUIREMENTS = {
    "从七品": {"intelligence": 55, "worldliness": 40},          # 县令级
    "从六品": {"intelligence": 65, "worldliness": 50},          # 知州级
    "从五品": {"intelligence": 70, "worldliness": 60},          # 刺史级
    "正五品": {"intelligence": 75, "worldliness": 65},          # 巡察使级
    "从四品": {"intelligence": 78, "worldliness": 68, "leadership": 55},
    "正三品": {"intelligence": 82, "worldliness": 75, "leadership": 65},  # 侍郎级
    "从二品": {"intelligence": 85, "worldliness": 80, "leadership": 70},
    "正一品": {"intelligence": 90, "worldliness": 85, "leadership": 80},
}


# ═══════════════════════════════════════════
# 武官品级路径（从低到高）
# ═══════════════════════════════════════════

MILITARY_RANKS = [
    "无品",
    "伍长", "什长", "队正",          # 无品基层
    "从九品", "正九品",               # 把总/千总级
    "从八品", "正八品",
    "从七品", "正七品",
    "从六品", "正六品",
    "从五品", "正五品",               # 游击/参将级
    "从四品", "正四品",
    "从三品", "正三品",               # 总兵级
    "从二品", "正二品",
    "从一品", "正一品",               # 大将军级
]

_MILITARY_RANK_INDEX = {r: i for i, r in enumerate(MILITARY_RANKS)}

# 武官晋升最低属性要求
MILITARY_RANK_REQUIREMENTS = {
    "什长": {"martial": 40},
    "队正": {"martial": 50, "leadership": 35},
    "从七品": {"martial": 60, "leadership": 45},
    "从五品": {"martial": 70, "leadership": 60},
    "正三品": {"martial": 75, "leadership": 75, "worldliness": 60},
    "从一品": {"martial": 80, "leadership": 85, "worldliness": 75},
}


# ═══════════════════════════════════════════
# 经商路线（阶段系统）
# ═══════════════════════════════════════════

COMMERCE_PATH = [
    "无业",
    "小摊",       # 摆摊
    "铺面",       # 拥有一间铺面
    "商号",       # 拥有多家铺面，有字号
    "大贾",       # 跨地域经营，富甲一方
    "皇商",       # 受皇家赏识，代办皇室采购
]

_COMMERCE_INDEX = {r: i for i, r in enumerate(COMMERCE_PATH)}

COMMERCE_REQUIREMENTS = {
    "铺面": {"worldliness": 40, "intelligence": 35},
    "商号": {"worldliness": 55, "intelligence": 50},
    "大贾": {"worldliness": 70, "intelligence": 65, "leadership": 50},
    "皇商": {"worldliness": 80, "intelligence": 75, "leadership": 65},
}


# ═══════════════════════════════════════════
# R10-fix#7: 田庄经营路线（阶段系统）
# ═══════════════════════════════════════════

AGRICULTURE_PATH = [
    "无业",
    "薄田",       # 数亩薄田，勉强糊口
    "中田",       # 十数亩良田，小有余粮
    "大田",       # 数十亩田产，雇有佃农
    "庄园",       # 百亩以上庄园，兼营副业
    "望族",       # 田连阡陌，乡间望族
]

_AGRICULTURE_INDEX = {r: i for i, r in enumerate(AGRICULTURE_PATH)}

AGRICULTURE_REQUIREMENTS = {
    "中田": {"health": 40, "worldliness": 25},
    "大田": {"health": 50, "worldliness": 40, "leadership": 30},
    "庄园": {"health": 55, "worldliness": 55, "leadership": 45},
    "望族": {"health": 60, "worldliness": 65, "leadership": 60},
}


# ═══════════════════════════════════════════
# 特殊称号（不在常规路径中，可叠加）
# ═══════════════════════════════════════════

SPECIAL_TITLES = {
    "宰相", "丞相", "中书令", "同中书门下平章事",   # 宰相级
    "太傅", "太师", "太保",                          # 三公
    "枢密使", "枢密院副使",                          # 枢密院
}

# 爵位系统（可叠加在官职之上）
NOBLE_TITLES = [
    "云骑尉", "骑都尉", "轻车都尉",    # 低级勋爵
    "上轻车都尉", "都护", "柱国",       # 中级勋爵
    "上柱国",                           # 高级勋爵
    "县女", "县子", "县伯",             # 女 → 低爵（女尊：县男→县女）
    "郡伯", "侯", "郡侯",              # 侯 → 中爵
    "公", "国公", "郡王", "亲王",       # 公 → 高爵
]


# ═══════════════════════════════════════════
# 路线类型识别
# ═══════════════════════════════════════════

def identify_career_type(career_path: str) -> str:
    """
    从 career_path 字符串识别路线类型

    返回: "civil" / "military" / "commerce" / "agriculture" / "unknown"
    """
    if not career_path:
        return "unknown"
    path_lower = career_path
    if any(kw in path_lower for kw in ["文官", "科举", "仕途"]):
        return "civil"
    if any(kw in path_lower for kw in ["武官", "从军", "军", "武"]):
        return "military"
    if any(kw in path_lower for kw in ["经商", "商", "贸"]):
        return "commerce"
    if any(kw in path_lower for kw in ["田庄", "农", "耕"]):  # R10-fix#7
        return "agriculture"
    return "unknown"


def _extract_pin_rank(career_rank: str) -> str:
    """
    从 career_rank 中提取品级部分。

    例如：
    "从八品·州判" → "从八品"
    "正三品·户部左侍郎" → "正三品"
    "从五品·州刺史" → "从五品"
    "无功名" → "无品"
    "举人" → "举人"
    "白手起家" → "无品"
    "宰相" → "正一品"  (特殊映射)
    """
    if not career_rank:
        return "无品"

    # 特殊称号映射
    for title in SPECIAL_TITLES:
        if title in career_rank:
            return "正一品"

    # 直接匹配品级
    for rank in reversed(CIVIL_RANKS):
        if rank in career_rank:
            return rank

    # 科举功名
    for keju in KEJU_PATH:
        if keju in career_rank:
            return keju

    # 武官基层
    for mil in ["队正", "什长", "伍长"]:
        if mil in career_rank:
            return mil

    # 经商路线
    for com in COMMERCE_PATH:
        if com in career_rank:
            return com

    # R10-fix#7: 田庄经营路线
    for agr in AGRICULTURE_PATH:
        if agr in career_rank:
            return agr

    if "无功名" in career_rank or "白手起家" in career_rank:
        return "无品"

    return "无品"


# ═══════════════════════════════════════════
# 核心校验函数
# ═══════════════════════════════════════════

@dataclass
class ValidationResult:
    is_valid: bool
    reason: str = ""
    warnings: list = None

    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


def validate_promotion(
    current_career_path: str,
    current_career_rank: str,
    target_career_rank: str,
    protagonist_attrs: dict,
) -> ValidationResult:
    """
    校验一次晋升/发展是否合理。

    Args:
        current_career_path: 当前路线 (如 "科举文官")
        current_career_rank: 当前职级 (如 "从八品·州判")
        target_career_rank: 目标职级 (如 "正八品·州判")
        protagonist_attrs: 主角属性字典 {intelligence, martial, worldliness, leadership, ...}

    Returns:
        ValidationResult(is_valid, reason, warnings)
    """
    career_type = identify_career_type(current_career_path)
    current_pin = _extract_pin_rank(current_career_rank)
    target_pin = _extract_pin_rank(target_career_rank)

    # 相同品级（可能是同品级内换职位），允许
    if current_pin == target_pin:
        return ValidationResult(True)

    warnings = []

    # ─── 科举功名校验 ───
    if current_pin in KEJU_PATH and target_pin in KEJU_PATH:
        return _validate_keju_promotion(current_pin, target_pin, protagonist_attrs)

    # 从功名转为品级（如举人→从九品），允许
    if current_pin in KEJU_PATH and target_pin in _CIVIL_RANK_INDEX:
        # 举人、贡士或进士可以授官
        if current_pin in ("举人", "贡士", "进士"):
            target_idx = _CIVIL_RANK_INDEX.get(target_pin, 0)
            # 举人最高授从九品，贡士/进士最高授从七品
            if current_pin == "举人":
                max_initial_rank = "正九品"
            else:  # 贡士 or 进士
                max_initial_rank = "从七品"
            max_idx = _CIVIL_RANK_INDEX.get(max_initial_rank, 2)
            if target_idx > max_idx:
                return ValidationResult(
                    False,
                    f"{current_pin}初授官职不应超过{max_initial_rank}，"
                    f"目标{target_pin}过高"
                )
            return ValidationResult(True)
        # 秀才/白身不能直接授品级
        return ValidationResult(
            False,
            f"{current_pin}不能直接授予品级官职，需先通过科举考取更高功名"
        )

    # ─── 文官品级校验 ───
    if career_type == "civil" or (
        current_pin in _CIVIL_RANK_INDEX and target_pin in _CIVIL_RANK_INDEX
    ):
        return _validate_civil_promotion(
            current_pin, target_pin, protagonist_attrs, warnings
        )

    # ─── 武官品级校验 ───
    if career_type == "military":
        return _validate_military_promotion(
            current_pin, target_pin, protagonist_attrs, warnings
        )

    # ─── 经商路线校验 ───
    if career_type == "commerce":
        return _validate_commerce_promotion(
            current_pin, target_pin, protagonist_attrs, warnings
        )

    # ─── R10-fix#7: 田庄经营路线校验 ───
    if career_type == "agriculture":
        return _validate_agriculture_promotion(
            current_pin, target_pin, protagonist_attrs, warnings
        )

    # 路线类型未知或跨路线转换 → 发出警告但允许
    warnings.append(f"路线类型不明确（{career_type}），校验可能不完整")
    return ValidationResult(True, warnings=warnings)


def _validate_keju_promotion(
    current: str, target: str, attrs: dict
) -> ValidationResult:
    """校验科举功名晋升"""
    c_idx = KEJU_PATH.index(current)
    t_idx = KEJU_PATH.index(target)

    # 不能降级
    if t_idx < c_idx:
        return ValidationResult(False, f"科举功名不能降级：{current}→{target}")

    # 不能跳级（白身不能直接考进士，需先中举人）
    if t_idx - c_idx > 1:
        expected_next = KEJU_PATH[c_idx + 1]
        return ValidationResult(
            False,
            f"科举功名不能跳级：{current}→{target}，"
            f"应先考取{expected_next}"
        )

    # 检查属性门槛
    reqs = KEJU_REQUIREMENTS.get(target, {})
    for attr, threshold in reqs.items():
        actual = attrs.get(attr, 0)
        if actual < threshold:
            return ValidationResult(
                False,
                f"属性不足：考取{target}需{_attr_cn(attr)}≥{threshold}，"
                f"当前{_attr_cn(attr)}={actual}"
            )

    return ValidationResult(True)


def _validate_civil_promotion(
    current_pin: str, target_pin: str, attrs: dict, warnings: list
) -> ValidationResult:
    """校验文官品级晋升"""
    c_idx = _CIVIL_RANK_INDEX.get(current_pin, 0)
    t_idx = _CIVIL_RANK_INDEX.get(target_pin, 0)

    # 降级（贬官）→ 允许，但发警告
    if t_idx < c_idx:
        gap = c_idx - t_idx
        if gap > 4:
            return ValidationResult(
                False, f"降级幅度过大：{current_pin}→{target_pin}（降{gap}级），最多降4级"
            )
        warnings.append(f"贬官：{current_pin}→{target_pin}")
        return ValidationResult(True, warnings=warnings)

    # 晋升级差检查
    gap = t_idx - c_idx
    if gap > 3:
        return ValidationResult(
            False,
            f"晋升跨度过大：{current_pin}→{target_pin}（跨{gap}级），"
            f"单次晋升最多跨3级"
        )

    if gap > 2:
        warnings.append(
            f"连升{gap}级较为罕见，需有重大功勋或特殊机遇支撑"
        )

    # 检查属性门槛
    reqs = CIVIL_RANK_REQUIREMENTS.get(target_pin, {})
    unmet = []
    for attr, threshold in reqs.items():
        actual = attrs.get(attr, 0)
        if actual < threshold:
            unmet.append(
                f"{_attr_cn(attr)}需≥{threshold}，当前{actual}"
            )

    if unmet:
        return ValidationResult(
            False,
            f"属性不足以升至{target_pin}：" + "；".join(unmet)
        )

    return ValidationResult(True, warnings=warnings)


def _validate_military_promotion(
    current_pin: str, target_pin: str, attrs: dict, warnings: list
) -> ValidationResult:
    """校验武官品级晋升"""
    c_idx = _MILITARY_RANK_INDEX.get(current_pin, 0)
    t_idx = _MILITARY_RANK_INDEX.get(target_pin, 0)

    if c_idx == 0 and t_idx == 0:
        # 都不在武官路径中，可能是跨路线，放行
        return ValidationResult(True, warnings=warnings)

    # 降级
    if t_idx < c_idx:
        gap = c_idx - t_idx
        if gap > 4:
            return ValidationResult(
                False, f"武官降级幅度过大：{current_pin}→{target_pin}"
            )
        warnings.append(f"武官降级：{current_pin}→{target_pin}")
        return ValidationResult(True, warnings=warnings)

    # 晋升级差
    gap = t_idx - c_idx
    if gap > 3:
        return ValidationResult(
            False,
            f"武官晋升跨度过大：{current_pin}→{target_pin}（跨{gap}级），"
            f"单次最多跨3级"
        )

    # 属性门槛
    reqs = MILITARY_RANK_REQUIREMENTS.get(target_pin, {})
    unmet = []
    for attr, threshold in reqs.items():
        actual = attrs.get(attr, 0)
        if actual < threshold:
            unmet.append(f"{_attr_cn(attr)}需≥{threshold}，当前{actual}")

    if unmet:
        return ValidationResult(
            False,
            f"属性不足以升至{target_pin}：" + "；".join(unmet)
        )

    return ValidationResult(True, warnings=warnings)


def _validate_commerce_promotion(
    current_pin: str, target_pin: str, attrs: dict, warnings: list
) -> ValidationResult:
    """校验经商路线发展"""
    c_idx = _COMMERCE_INDEX.get(current_pin, 0)
    t_idx = _COMMERCE_INDEX.get(target_pin, 0)

    if c_idx == 0 and t_idx == 0:
        return ValidationResult(True, warnings=warnings)

    if t_idx < c_idx:
        warnings.append(f"经营规模缩减：{current_pin}→{target_pin}")
        return ValidationResult(True, warnings=warnings)

    gap = t_idx - c_idx
    if gap > 1:
        return ValidationResult(
            False,
            f"经商发展跨度过大：{current_pin}→{target_pin}，"
            f"应逐步扩张"
        )

    reqs = COMMERCE_REQUIREMENTS.get(target_pin, {})
    unmet = []
    for attr, threshold in reqs.items():
        actual = attrs.get(attr, 0)
        if actual < threshold:
            unmet.append(f"{_attr_cn(attr)}需≥{threshold}，当前{actual}")

    if unmet:
        return ValidationResult(
            False,
            f"属性不足以发展至{target_pin}：" + "；".join(unmet)
        )

    return ValidationResult(True, warnings=warnings)


def _validate_agriculture_promotion(
    current_pin: str, target_pin: str, attrs: dict, warnings: list
) -> ValidationResult:
    """R10-fix#7: 校验田庄经营路线发展"""
    c_idx = _AGRICULTURE_INDEX.get(current_pin, 0)
    t_idx = _AGRICULTURE_INDEX.get(target_pin, 0)

    if c_idx == 0 and t_idx == 0:
        return ValidationResult(True, warnings=warnings)

    if t_idx < c_idx:
        warnings.append(f"田产规模缩减：{current_pin}→{target_pin}")
        return ValidationResult(True, warnings=warnings)

    gap = t_idx - c_idx
    if gap > 1:
        return ValidationResult(
            False,
            f"田庄发展跨度过大：{current_pin}→{target_pin}，"
            f"应逐步扩张"
        )

    reqs = AGRICULTURE_REQUIREMENTS.get(target_pin, {})
    unmet = []
    for attr, threshold in reqs.items():
        actual = attrs.get(attr, 0)
        if actual < threshold:
            unmet.append(f"{_attr_cn(attr)}需≥{threshold}，当前{actual}")

    if unmet:
        return ValidationResult(
            False,
            f"属性不足以发展至{target_pin}：" + "；".join(unmet)
        )

    return ValidationResult(True, warnings=warnings)


# ═══════════════════════════════════════════
# 上下文提示生成（供 context_builder 使用）
# ═══════════════════════════════════════════

def generate_career_hints(
    career_path: str,
    career_rank: str,
    protagonist_attrs: dict,
    current_turn: int,
) -> str:
    """
    生成传给 AI 的仕途/发展提示信息。

    包含：当前品级、下一级、属性是否满足、任期等。
    """
    career_type = identify_career_type(career_path)
    current_pin = _extract_pin_rank(career_rank)
    lines = []

    if career_type == "civil":
        lines.append(f"当前品级：{current_pin}（{career_rank}）")

        # 下一级提示
        c_idx = _CIVIL_RANK_INDEX.get(current_pin, 0)
        if c_idx < len(CIVIL_RANKS) - 1:
            next_pin = CIVIL_RANKS[c_idx + 1]
            lines.append(f"下一品级：{next_pin}")

            # 属性检查
            reqs = CIVIL_RANK_REQUIREMENTS.get(next_pin, {})
            if reqs:
                status_parts = []
                all_met = True
                for attr, threshold in reqs.items():
                    actual = protagonist_attrs.get(attr, 0)
                    cn = _attr_cn(attr)
                    if actual >= threshold:
                        status_parts.append(f"{cn}{actual}✓")
                    else:
                        status_parts.append(
                            f"{cn}{actual}/{threshold}✗"
                        )
                        all_met = False
                lines.append(f"属性要求：{', '.join(status_parts)}")
                if not all_met:
                    lines.append("⚠ 部分属性未达标，需继续培养")
            else:
                lines.append("属性要求：无特殊门槛")

        else:
            lines.append("已达文官最高品级")

    elif career_type == "military":
        lines.append(f"当前军衔：{current_pin}（{career_rank}）")
        c_idx = _MILITARY_RANK_INDEX.get(current_pin, 0)
        if c_idx < len(MILITARY_RANKS) - 1:
            next_pin = MILITARY_RANKS[c_idx + 1]
            lines.append(f"下一军衔：{next_pin}")
            reqs = MILITARY_RANK_REQUIREMENTS.get(next_pin, {})
            if reqs:
                status_parts = []
                for attr, threshold in reqs.items():
                    actual = protagonist_attrs.get(attr, 0)
                    cn = _attr_cn(attr)
                    mark = "✓" if actual >= threshold else "✗"
                    status_parts.append(f"{cn}{actual}/{threshold}{mark}")
                lines.append(f"属性要求：{', '.join(status_parts)}")

    elif career_type == "commerce":
        lines.append(f"当前经营规模：{current_pin}（{career_rank}）")
        c_idx = _COMMERCE_INDEX.get(current_pin, 0)
        if c_idx < len(COMMERCE_PATH) - 1:
            next_stage = COMMERCE_PATH[c_idx + 1]
            lines.append(f"下一阶段：{next_stage}")

    elif career_type == "agriculture":  # R10-fix#7
        lines.append(f"当前田产规模：{current_pin}（{career_rank}）")
        c_idx = _AGRICULTURE_INDEX.get(current_pin, 0)
        if c_idx < len(AGRICULTURE_PATH) - 1:
            next_stage = AGRICULTURE_PATH[c_idx + 1]
            lines.append(f"下一阶段：{next_stage}")
            reqs = AGRICULTURE_REQUIREMENTS.get(next_stage, {})
            if reqs:
                status_parts = []
                for attr, threshold in reqs.items():
                    actual = protagonist_attrs.get(attr, 0)
                    cn = _attr_cn(attr)
                    mark = "✓" if actual >= threshold else "✗"
                    status_parts.append(f"{cn}{actual}/{threshold}{mark}")
                lines.append(f"属性要求：{', '.join(status_parts)}")

    else:
        # 路线未定或混合路线
        if current_pin in KEJU_PATH:
            keju_idx = KEJU_PATH.index(current_pin)
            if keju_idx < len(KEJU_PATH) - 1:
                next_keju = KEJU_PATH[keju_idx + 1]
                reqs = KEJU_REQUIREMENTS.get(next_keju, {})
                intel = protagonist_attrs.get("intelligence", 0)
                req_intel = reqs.get("intelligence", 0)
                mark = "✓" if intel >= req_intel else "✗"
                lines.append(
                    f"科举进度：{current_pin}，下一步{next_keju}"
                    f"（智慧{intel}/{req_intel}{mark}）"
                )

    # 通用提醒
    lines.append("注意：晋升需通过剧情事件自然推进，不可直接跳级")

    return "\n".join(lines)


# ═══════════════════════════════════════════
# 晋升后的数值效果
# ═══════════════════════════════════════════

def get_promotion_effects(
    old_rank: str, new_rank: str
) -> dict:
    """
    计算晋升后的自动数值效果。

    返回 dict，可直接传给 update_protagonist。
    俸禄和开销由 turn_processor 基于 career_rank 自动计算，
    这里主要处理权势加成。
    """
    old_pin = _extract_pin_rank(old_rank)
    new_pin = _extract_pin_rank(new_rank)
    effects = {}

    # 品级晋升的权势加成
    old_idx = _CIVIL_RANK_INDEX.get(old_pin, 0)
    new_idx = _CIVIL_RANK_INDEX.get(new_pin, 0)

    if new_idx > old_idx:
        # 每升一级 +3~5 权势
        gap = new_idx - old_idx
        power_gain = gap * 4  # 基础值，实际由 AI 叙事微调
        effects["_power_bonus"] = power_gain

    # 科举功名带来的名声/权势
    if new_pin in KEJU_PATH and old_pin in KEJU_PATH:
        old_keju = KEJU_PATH.index(old_pin) if old_pin in KEJU_PATH else 0
        new_keju = KEJU_PATH.index(new_pin) if new_pin in KEJU_PATH else 0
        if new_keju > old_keju:
            if new_pin == "秀才":
                effects["_reputation_bonus"] = 10
                effects["_power_bonus"] = 5
            elif new_pin == "举人":
                effects["_reputation_bonus"] = 20
                effects["_power_bonus"] = 15
            elif new_pin == "贡士":
                effects["_reputation_bonus"] = 25
                effects["_power_bonus"] = 20
            elif new_pin == "进士":
                effects["_reputation_bonus"] = 30
                effects["_power_bonus"] = 25

    return effects


# ═══════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════

_ATTR_CN = {
    "intelligence": "智慧",
    "martial": "武力",
    "worldliness": "世故",
    "leadership": "统率",
    "appearance": "外貌",
    "health": "健康",
}


def _attr_cn(attr: str) -> str:
    return _ATTR_CN.get(attr, attr)
