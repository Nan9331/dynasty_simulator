"""
回合数值处理器 — 所有数值计算由程序精确完成

替代原方案中 AI「心算」银两/属性变化的做法。
"""

import random
import logging


_log = logging.getLogger(__name__)

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TurnResult:
    """一个回合的数值变化结果"""
    stat_changes: dict = field(default_factory=dict)
    silver_change: float = 0
    income_detail: list = field(default_factory=list)
    expense_detail: list = field(default_factory=list)
    health_changes: dict = field(default_factory=dict)
    affection_changes: dict = field(default_factory=dict)
    favor_changes: dict = field(default_factory=dict)  # R10-fix#8: {name: (old_status, new_status)}
    stability_change: int = 0
    reputation_change: int = 0
    power_change: int = 0
    new_pregnancy: bool = False
    birth_event: dict = field(default_factory=dict)
    is_new_year: bool = False
    messages: list = field(default_factory=list)  # 数值变化的文字说明
    attr_change_reasons: dict = field(default_factory=dict)  # P4-1.1: AI 生成的属性变化原因
    career_change: dict = field(default_factory=dict)  # P4-2: 仕途变动 {old_rank, new_rank, reason}
    martial_health_effect: dict = field(default_factory=dict)  # P4-4: 武力-健康联动效果 {penalty, martial_base, final_martial, health, status}
    succession_trigger: str = ""  # Phase 3: 传承触发信号（'death'/'abdication'/''）
    npc_action_results: list = field(default_factory=list)  # P3-B: NPC自主行为结果
    reasoning_results: list = field(default_factory=list)  # P3-B: 复杂推演结果
    npc_action_narrative: dict = field(default_factory=dict)  # P3-B: NPC行为原始叙事
    dynasty_events: list = field(default_factory=list)  # P3-C: 本回合触发的王朝事件
    # P4A-fix7: 季度收支明细
    quarterly_breakdown: dict = field(default_factory=dict)  # {income_items, expense_items, one_time, totals}
    one_time_expenses: list = field(default_factory=list)  # [(label, amount, reason), ...]
    # R8-fix#13: 下季预估（仅当费率变化时填充）
    quarterly_forecast: dict = field(default_factory=dict)  # {monthly_income, monthly_expense, quarterly_net}


# ─── 数据表（统一由 engine.game_data 加载；缺失/契约破坏在启动期硬失败）───
from engine.game_data import (  # noqa: E402
    SALARY_TABLE,
    LIVING_COST,
    SPOUSE_ALLOWANCE,
    ORIGIN_ALLOWANCE_SCALE,
    CHILD_ALLOWANCE,
    FACADE_EXPENSE,
    BUSINESS_COST_RATIO,
    EDUCATION_COST,
    ZERO_SALARY_TITLES,
    warn_missing_data_key,
)


# ─── 工具函数 ───

def clamp(value: int, min_val: int = 0, max_val: int = 100) -> int:
    """确保数值在合法范围内"""
    return max(min_val, min(max_val, value))


def get_salary(career_rank: str) -> float:
    """根据品级/功名获取月俸。

    缺键时只告警（每键一次）并回退 0；结构性的数据缺失已由启动期数据契约自检拦截。
    """
    if not career_rank:
        return 0
    # 尝试精确匹配
    if career_rank in SALARY_TABLE:
        return SALARY_TABLE[career_rank]
    # 尝试提取品级关键词
    for key in SALARY_TABLE:
        if key in career_rank:
            return SALARY_TABLE[key]
    if career_rank in ZERO_SALARY_TITLES:  # canon 裁决：白身无俸禄
        return 0
    warn_missing_data_key("salary_table.salary_table", career_rank, 0)
    return 0


def get_living_cost(career_rank: str) -> float:
    """根据品级获取基础月度开支（缺键告警一次并回退默认值）。"""
    if not career_rank:
        return 5
    if career_rank in LIVING_COST:
        return LIVING_COST[career_rank]
    for key in LIVING_COST:
        if key in career_rank:
            return LIVING_COST[key]
    warn_missing_data_key("salary_table.living_cost", career_rank, 5)
    return 5


def get_spouse_allowance(rank: str) -> float:
    """获取夫侍月银（标准表，不含出身缩放；缺键告警一次并回退默认值）。"""
    if rank in SPOUSE_ALLOWANCE:
        return SPOUSE_ALLOWANCE[rank]
    warn_missing_data_key("spouse_allowance.spouse_allowance", rank, 2)
    return 2


def get_spouse_allowance_scaled(rank: str, protagonist_origin: str = "",
                                 career_rank: str = "") -> float:
    """
    R8-fix#5: 获取出身适配的夫侍月银。
    
    规则：主角无功名/无官职时，按出身缩放；有官职后回归标准表。
    """
    base = SPOUSE_ALLOWANCE.get(rank, 2)
    # 有正式官职/功名 → 标准月银（不缩放）
    _NO_SCALE_RANKS = {"秀才", "举人", "进士"}
    if career_rank and career_rank not in ("待定", "无功名", "白手起家", ""):
        if career_rank in _NO_SCALE_RANKS or "品" in career_rank:
            return base
    # 无官职 → 按出身缩放
    scale = ORIGIN_ALLOWANCE_SCALE.get(protagonist_origin, 1.0)
    # 忽略 _comment 等非数值键
    if not isinstance(scale, (int, float)):
        scale = 1.0
    return round(base * scale, 1)


def get_child_allowance(sex: str, is_legitimate: bool) -> float:
    """
    P2-3.6: 获取子女月银
    
    规则：同等级下儿子（女）月银高于男儿
    嫡出 > 庶出
    """
    if is_legitimate:
        key = "嫡出女" if sex == "女" else "嫡出男"
    else:
        key = "庶出女" if sex == "女" else "庶出男"
    return CHILD_ALLOWANCE.get(key, 0.5)


# ─── 核心计算逻辑 ───

# 选择类别 → 属性效果映射
CHOICE_EFFECTS = {
    "苦读诗书": {
        "intelligence": (3, 8),
        "worldliness": (-2, 1),
        "health": (-5, -1),
    },
    "尝试经商": {
        "worldliness": (2, 6),
        "intelligence": (0, 2),
    },
    "踏实劳作": {  # R10-fix#7: 新增务农方向
        "health": (1, 4),
        "worldliness": (0, 2),
    },
    "习武练兵": {
        "martial": (3, 8),
        "health": (1, 4),
        "leadership": (1, 3),
    },
    "专注公务": {
        "intelligence": (1, 3),
        "leadership": (1, 4),
        "worldliness": (1, 3),
        "health": (-4, -1),
    },
    "照顾家庭": {
        "health": (1, 5),
        "worldliness": (0, 2),
    },
    "拓展人脉": {
        "worldliness": (3, 7),
        "reputation": (1, 5),
        "health": (-2, 0),
    },
    "修身养性": {
        "health": (3, 8),
        "intelligence": (0, 2),
    },
    "冒险行动": {
        "martial": (1, 5),
        "leadership": (1, 5),
        "reputation": (-5, 10),
        "health": (-8, -2),
    },
    "谨慎行事": {
        "worldliness": (1, 3),
        "health": (0, 2),
    },
    "讨好上官": {
        "worldliness": (2, 5),
        "reputation": (-3, 3),
    },
    "整顿后宅": {
        "leadership": (1, 3),
    },
    "陪伴夫侍": {
        "worldliness": (0, 2),
        "health": (0, 2),
    },
    "赏赐后宅": {
        "worldliness": (0, 1),
    },
    "管教后宅": {
        "leadership": (1, 3),
        "worldliness": (0, 2),
    },
}


def _match_single_label(label: str, turn_options: list[dict]) -> tuple[str, str] | None:
    """
    尝试匹配单个选项标签（A/B/C/D/A-1/A-2 等）。
    
    Returns:
        (选项标题, 选择类别) 或 None（未匹配）
    """
    import re
    label = label.strip().upper()
    # 标准化：支持 "A1" → "A-1"、"a-1" → "A-1" 等变体
    label_normalized = re.sub(r'^([A-Z])[\s\-_]?(\d+)$', r'\1-\2', label)
    
    for opt in turn_options:
        opt_label = opt.get("label", "").upper()
        if opt_label == label or opt_label == label_normalized:
            return opt.get("title", ""), opt.get("category", "谨慎行事")
    return None


def classify_choice(player_input: str, turn_options: list[dict]) -> tuple[str, list[str]]:
    """
    将玩家输入映射到选择类别。
    
    支持多选格式：
    - "A+B+C" → 合并多个选项标题，返回所有匹配到的类别列表
    - "A+C，同时让心腹调查" → 合并标题 + 附加补充指令
    - "A＋B" → 支持全角加号
    
    Returns:
        (选项标题, categories: list[str])  — 始终返回列表（单选时为 [category]）
    """
    import re
    
    raw = player_input.strip()
    
    # ── 多选检测 ──
    # 统一全角加号为半角
    normalized = raw.replace("＋", "+")
    
    # 分离选项标签部分和附加指令部分
    # 支持格式："A+B+C" 或 "A+B+C，同时做某事" 或 "A+B+C 同时做某事"
    extra_instruction = ""
    label_part = normalized
    
    # 用中文逗号/句号/分号 或 "同时" 分割附加指令
    split_match = re.split(r'[，,；;。]\s*|(?<=\b)同时', normalized, maxsplit=1)
    if len(split_match) > 1:
        label_part = split_match[0].strip()
        extra_text = split_match[1].strip() if split_match[1] else ""
        # 如果分割符是"同时"，把"同时"加回去
        if "同时" in normalized and not extra_text.startswith("同时"):
            idx = normalized.find("同时")
            extra_text = normalized[idx:].strip()
            label_part = normalized[:idx].strip().rstrip("，,；; ")
        if extra_text:
            extra_instruction = extra_text
    
    # 检查是否包含 "+" 且至少有一个选项标签模式
    if "+" in label_part:
        sub_labels = [s.strip() for s in label_part.split("+") if s.strip()]
        
        # 至少需要2个部分才算多选
        if len(sub_labels) >= 2:
            matched_titles = []
            matched_categories = []
            
            for sub in sub_labels:
                result = _match_single_label(sub, turn_options)
                if result:
                    title, category = result
                    if title:
                        matched_titles.append(title)
                    matched_categories.append(category)
            
            # 至少匹配到1个选项才视为有效多选
            if matched_titles:
                combined_title = "；".join(matched_titles)
                if extra_instruction:
                    combined_title += f"（补充：{extra_instruction}）"
                # R2-NEW: 返回所有匹配到的类别（去重但保序）
                seen = set()
                unique_categories = []
                for c in matched_categories:
                    if c not in seen:
                        seen.add(c)
                        unique_categories.append(c)
                return combined_title, unique_categories
    
    # ── 单选匹配 ──
    # 如果有附加指令，用 label_part 匹配；否则用原始输入
    match_label = label_part.upper() if extra_instruction else raw.upper()
    result = _match_single_label(match_label, turn_options)
    if result:
        title, category = result
        # 附加指令追加到标题
        if extra_instruction:
            title = f"{title}（补充：{extra_instruction}）"
        return title, [category]

    # ── 自由输入 → 关键词匹配 ──
    # 注意：长关键词在前，短关键词在后，避免子串误匹配
    keyword_map = {
        "读书": "苦读诗书", "苦读": "苦读诗书", "学习": "苦读诗书", "备考": "苦读诗书",
        "经商": "尝试经商", "做生意": "尝试经商", "贸易": "尝试经商",
        # R10-fix#7: 务农关键词
        "务农": "踏实劳作", "农事": "踏实劳作", "耕种": "踏实劳作", "种田": "踏实劳作",
        "耕田": "踏实劳作", "劳作": "踏实劳作", "春耕": "踏实劳作", "秋收": "踏实劳作",
        "打理田产": "踏实劳作", "田庄": "踏实劳作",
        "习武": "习武练兵", "练兵": "习武练兵", "骑射": "习武练兵",
        "公务": "专注公务", "办差": "专注公务", "当差": "专注公务",
        "养病": "修身养性", "休养": "修身养性", "调养": "修身养性",
        "人脉": "拓展人脉", "交际": "拓展人脉", "结交": "拓展人脉",
        "冒险": "冒险行动", "大胆": "冒险行动",
        "谨慎": "谨慎行事", "保守": "谨慎行事",
        "上官": "讨好上官", "巴结": "讨好上官",
        # P5-6: 后宅精细管理关键词（长关键词在前）
        "陪伴夫侍": "陪伴夫侍", "陪夫": "陪伴夫侍", "宠幸": "陪伴夫侍",
        "夜宿": "陪伴夫侍", "侍寝": "陪伴夫侍",
        "赏赐后宅": "赏赐后宅", "赏赐": "赏赐后宅",
        "管教后宅": "管教后宅", "管教": "管教后宅", "立规矩": "管教后宅",
        "整顿后宅": "整顿后宅", "整顿": "整顿后宅",
        # 通用后宅/家庭关键词放最后（短关键词兜底）
        "家庭": "照顾家庭", "陪伴": "照顾家庭",
        "后宅": "照顾家庭",
    }
    for keyword, category in keyword_map.items():
        if keyword in player_input:
            return player_input, [category]

    # 默认
    return player_input, ["谨慎行事"]


def process_turn_mechanical(db, player_choice: str, choice_title: str, categories: list[str]) -> TurnResult:
    """
    根据玩家选择计算本回合所有机械性数值变化（时间/财务/怀孕/后宅等）。
    
    R2-NEW: 属性变化由 AI 驱动，不在此处计算。
    属性变化流程：AI 生成叙事 → 提议 stat_changes → 代码校验/钳制/兜底 → 写入。
    """
    protagonist = db.get_protagonist()
    result = TurnResult()

    # ① 时间推进
    is_new_year = db.advance_turn()
    result.is_new_year = is_new_year
    db.age_all_characters(is_new_year)
    db.advance_pregnancy()

    # ② R2-NEW: 属性变化不在此处计算（由 AI 驱动，在叙事生成后处理）
    # 旧代码: _apply_choice_effects(protagonist, choice_category, result)

    # ③ v2.1: 同步支出类别到 expense_items 表
    sync_expense_items(db)
    
    # ③.5 月度收支（一季度 = 3个月，从expense_items表读取）
    _calculate_finances(db, protagonist, result)

    # ③.7 v2.1: 支出调整后果自动应用（忠诚/好感/稳定度变化）
    apply_expense_consequences(db, result)

    # ④ 后宅稳定度
    _update_household_stability(db, result)

    # ④.3 P5-6: 后宅恩宠追踪与冷落惩罚（P4-A #8 恩宠分配制）
    # R9-fix#12: 传入全部类别，检查任一是否为后宅类别（而非只看第一个）
    _update_harem_favor(db, categories, choice_title, result)

    # ④.5 P3-4.4: 养父子女关系动态变化
    _update_foster_relationships(db, result)

    # ⑤ 怀孕/生育判定
    _check_pregnancy_and_birth(db, result)

    # ⑥ 应用机械性数值变化到数据库（不含属性变化）
    _apply_mechanical_to_db(db, protagonist, result)

    return result


def _apply_choice_effects(protagonist, category: str, result: TurnResult):
    """应用选择的属性效果"""
    effects = CHOICE_EFFECTS.get(category, {})
    changes = {}
    
    for stat, (lo, hi) in effects.items():
        if stat in ("reputation", "power"):
            # 名声/权势单独处理
            delta = random.randint(lo, hi)
            if stat == "reputation":
                result.reputation_change += delta
            else:
                result.power_change += delta
        else:
            delta = random.randint(lo, hi)
            changes[stat] = delta
    
    result.stat_changes = changes

    # 添加说明
    stat_names = {
        "appearance": "外貌", "intelligence": "智慧", "leadership": "统率",
        "martial": "武力", "worldliness": "世故", "health": "健康"
    }
    for stat, delta in changes.items():
        name = stat_names.get(stat, stat)
        if delta > 0:
            result.messages.append(f"{name} +{delta}")
        elif delta < 0:
            result.messages.append(f"{name} {delta}")


def _get_business_cost_ratio(property_type: str) -> float:
    """v2.1: 按产业类型获取运营成本比例"""
    # 精确匹配
    if property_type in BUSINESS_COST_RATIO:
        return BUSINESS_COST_RATIO[property_type]
    # 模糊匹配（产业类型可能是"林苏文房"而type是"文房"）
    for key, ratio in BUSINESS_COST_RATIO.items():
        if key != "_default" and key in property_type:
            return ratio
    return BUSINESS_COST_RATIO.get("_default", 0.18)


def calculate_facade_cost(db, protagonist) -> float:
    """v2.1: 计算门面开销（多路线取最高）"""
    costs = []
    career_rank = protagonist.career_rank
    career_path = protagonist.career_path or ""

    # 仕途路线
    facade_career = FACADE_EXPENSE.get("仕途", {})
    if career_rank in facade_career:
        costs.append(facade_career[career_rank])
    else:
        for key in facade_career:
            if key in career_rank:
                costs.append(facade_career[key])
                break

    # 军路
    facade_military = FACADE_EXPENSE.get("军路", {})
    if career_rank in facade_military:
        costs.append(facade_military[career_rank])
    elif "军" in career_path or "武" in career_path:
        for key in facade_military:
            if key in career_rank:
                costs.append(facade_military[key])
                break

    # 商路（月入总额 × 比例）
    ratio = FACADE_EXPENSE.get("商路_ratio", 0.15)
    properties = db.get_properties()
    total_prop_income = sum(p.monthly_income for p in properties)
    if total_prop_income > 0 and ("商" in career_path or total_prop_income >= 20):
        costs.append(round(total_prop_income * ratio, 1))

    # 取最高者（不叠加）
    return max(costs) if costs else 0


def sync_expense_items(db):
    """
    v2.1: 同步支出类别到 expense_items 表
    每回合开始时调用，确保表中数据与当前家庭状态一致。
    """
    protagonist = db.get_protagonist()

    # ── 1. 家用（基本生活开支，可调） ──
    base_cost = get_living_cost(protagonist.career_rank)
    if protagonist.career_rank in ("待定", "无功名", "") and protagonist.origin:
        origin_cost = get_living_cost(protagonist.origin)
        base_cost = max(base_cost, origin_cost)
    db.upsert_expense_item(
        category="household", label="家用",
        amount=base_cost, base_amount=base_cost,
        min_amount=max(3, round(base_cost * 0.5)),
        max_amount=round(base_cost * 1.5),
        source="system"
    )

    # ── 2. 奴仆（可调 70~130%） ──
    valid_servant_labels = []
    for servant in db.get_servants(alive=True):
        label = f"奴仆·{servant.name}"
        valid_servant_labels.append(label)
        base = servant.monthly_cost
        db.upsert_expense_item(
            category="servant", label=label,
            amount=base, base_amount=base,
            min_amount=round(max(0.3, base * 0.7), 1),
            max_amount=round(base * 1.3, 1),
            source="system"
        )
    db.remove_stale_expense_items(category="servant", valid_labels=valid_servant_labels)

    # ── 3. 夫侍月银（可调 75~150%，R8-fix#5: 出身适配缩放） ──
    valid_spouse_labels = []
    for spouse in db.get_spouses(alive=True):
        allowance = get_spouse_allowance_scaled(
            spouse.rank, protagonist.origin, protagonist.career_rank
        )
        label = f"{spouse.rank}·{spouse.name}月银"
        valid_spouse_labels.append(label)
        db.upsert_expense_item(
            category="spouse", label=label,
            amount=allowance, base_amount=allowance,
            min_amount=round(max(0.3, allowance * 0.75), 1),
            max_amount=round(allowance * 1.5, 1),
            source="system"
        )
    db.remove_stale_expense_items(category="spouse", valid_labels=valid_spouse_labels)

    # ── 4. 子女月银（可调 50~200%）+ 教育费 ──
    valid_child_labels = []
    valid_edu_labels = []
    for child in db.get_children(alive=True):
        child_base = get_child_allowance(child.sex, child.is_legitimate)
        legit_str = "嫡" if child.is_legitimate else "庶"
        sex_str = "女" if child.sex == "女" else "男"
        if child_base > 0:
            label = f"{child.name}月银({legit_str}{sex_str})"
            valid_child_labels.append(label)
            db.upsert_expense_item(
                category="child", label=label,
                amount=child_base, base_amount=child_base,
                min_amount=round(max(0.3, child_base * 0.5), 1),
                max_amount=round(child_base * 2, 1),
                source="system"
            )
        # v2.1: 教育费（5岁及以上）
        if child.age >= 5:
            edu_label = f"{child.name}教育"
            valid_edu_labels.append(edu_label)
            edu_base = EDUCATION_COST.get("普通先生", 1.5)
            if child.is_legitimate:
                edu_base = round(edu_base * 1.2, 1)
            db.upsert_expense_item(
                category="education", label=edu_label,
                amount=edu_base, base_amount=edu_base,
                min_amount=0,
                max_amount=round(EDUCATION_COST.get("名师", 5.0) * 1.2, 1),
                source="system"
            )
    db.remove_stale_expense_items(category="child", valid_labels=valid_child_labels)
    db.remove_stale_expense_items(category="education", valid_labels=valid_edu_labels)

    # ── 5. 门面开销（按路线计算，不可调） ──
    facade = calculate_facade_cost(db, protagonist)
    if facade > 0:
        db.upsert_expense_item(
            category="facade", label="门面开销",
            amount=facade, base_amount=facade,
            min_amount=facade, max_amount=facade,
            source="system"
        )
    else:
        db.remove_expense_item(category="facade", label="门面开销")

    # ── 6. 产业运营成本（v2.1: 按类型差异化，每条产业单独） ──
    valid_biz_labels = []
    for prop in db.get_properties():
        if prop.monthly_income > 0:
            ratio = _get_business_cost_ratio(prop.type)
            maint_cost = max(0.5, round(prop.monthly_income * ratio, 1))
            biz_label = f"运营·{prop.name}"
            valid_biz_labels.append(biz_label)
            db.upsert_expense_item(
                category="business", label=biz_label,
                amount=maint_cost, base_amount=maint_cost,
                min_amount=round(max(0.3, maint_cost * 0.5), 1),
                max_amount=round(maint_cost * 1.5, 1),
                source="system",
                notes=f"{prop.type}({ratio:.0%})"
            )
    db.remove_stale_expense_items(category="business", valid_labels=valid_biz_labels)

    # ── 7. 清理到期的临时支出 ──
    db.expire_duration_items()


def _calculate_finances(db, protagonist, result: TurnResult):
    """
    v2.1 + P4A-fix7: 精确计算一季度收支，生成完整明细。
    所有金额保留1位小数计算，最终结果统一取整（round→int），确保等式平衡。
    """
    income_items = []
    expense_items_list = []

    # ─ 收入来源 ─
    salary = get_salary(protagonist.career_rank)
    if salary > 0:
        income_items.append(("俸禄", salary))

    for prop in db.get_properties():
        if prop.monthly_income > 0:
            income_items.append((prop.name, prop.monthly_income))

    # ─ 支出来源（从expense_items表读取） ─
    for item in db.get_expense_items():
        if item.amount > 0:
            expense_items_list.append((item.label, item.amount))

    # 一季度 = 3个月
    # Bug#3/6 fix: 先对每项取整再求和，确保 total = sum(items)
    monthly_income = sum(amt for _, amt in income_items)
    monthly_expense = sum(amt for _, amt in expense_items_list)
    
    # P4A-fix7: 构建完整的季度明细
    q_income_detail = [(name, round(amt * 3)) for name, amt in income_items]
    q_expense_detail = [(name, round(amt * 3)) for name, amt in expense_items_list]
    
    quarterly_income = sum(a for _, a in q_income_detail)
    quarterly_regular_expense = sum(a for _, a in q_expense_detail)
    
    # 一次性费用（由之前步骤追加到 result.one_time_expenses）
    quarterly_one_time = round(sum(amt for _, amt, _ in result.one_time_expenses))
    
    total_quarterly_expense = quarterly_regular_expense + quarterly_one_time
    net_change = quarterly_income - total_quarterly_expense

    result.silver_change = net_change
    result.income_detail = income_items
    result.expense_detail = expense_items_list

    result.quarterly_breakdown = {
        "income_items": q_income_detail,          # [(name, quarterly_amount), ...]
        "expense_items": q_expense_detail,         # [(name, quarterly_amount), ...]
        "one_time_expenses": result.one_time_expenses,  # [(label, amount, reason), ...]
        "totals": {
            "monthly_income": monthly_income,
            "monthly_expense": monthly_expense,
            "quarterly_income": quarterly_income,
            "quarterly_regular_expense": quarterly_regular_expense,
            "quarterly_one_time": quarterly_one_time,
            "quarterly_total_expense": total_quarterly_expense,
            "net_change": net_change,
        }
    }

    # 日志消息（含明细）
    msg = f"季度收支：入账{quarterly_income}两 - 支出{total_quarterly_expense}两"
    if quarterly_one_time > 0:
        msg += f"（常规{quarterly_regular_expense}+一次性{quarterly_one_time}）"
    msg += f" = {'盈余' if net_change >= 0 else '亏损'}{abs(net_change)}两"
    result.messages.append(msg)

    # 临时存储（后续写入数据库）
    result._monthly_income = round(monthly_income, 1)
    result._monthly_expense = round(monthly_expense, 1)


def finalize_quarterly_display(db, result: TurnResult):
    """
    R8-fix#13: 修正季度结算显示，确保与实际银两变动一致。
    
    逻辑：
    1. quarterly_breakdown 保持"本季实际结算"——但修正 net_change 为真实 silver_change
    2. 如有额外调整导致差额，追加 other_adjustment 说明（R10-fix#4: 重命名自 property_adjustment）
    3. 如果本回合费率发生变化（月收入/月支出改了），生成 quarterly_forecast（下季预估）
    
    不改变 silver_change（实际扣款已发生）。
    """
    qb = result.quarterly_breakdown
    if not qb or not qb.get("totals"):
        return
    
    t = qb["totals"]
    original_net = t["net_change"]
    actual_net = result.silver_change
    
    # ── 1. 额外调整（R10-fix#4: 重命名 property_adjustment → other_adjustment）──
    adjustment = round(actual_net - original_net)
    if adjustment != 0:
        t["other_adjustment"] = adjustment
    # 修正 net_change 为真实银两变动（玩家能对账）
    t["net_change"] = actual_net
    
    # ── 2. 检查费率是否变化，生成下季预估 ──
    protagonist = db.get_protagonist()
    new_monthly_income = protagonist.monthly_income
    new_monthly_expense = protagonist.monthly_expense
    old_monthly_income = t.get("monthly_income", 0)
    old_monthly_expense = t.get("monthly_expense", 0)
    
    income_changed = abs(new_monthly_income - old_monthly_income) > 0.1
    expense_changed = abs(new_monthly_expense - old_monthly_expense) > 0.1
    
    if income_changed or expense_changed:
        # 构建收入明细
        forecast_income_items = []
        salary = get_salary(protagonist.career_rank)
        if salary > 0:
            forecast_income_items.append(("俸禄", round(salary * 3)))
        for prop in db.get_properties():
            if prop.monthly_income > 0:
                forecast_income_items.append((prop.name, round(prop.monthly_income * 3)))

        # 构建支出明细（Bug#2/5 fix: 之前缺失，前端fallback用旧数据导致不等）
        forecast_expense_items = []
        for item in db.get_expense_items():
            if item.amount > 0:
                forecast_expense_items.append((item.label, round(item.amount * 3)))

        # 先对每项取整再求和，确保总额 = 明细之和（Bug#3/6 fix: 消除浮点取整误差）
        forecast_income = sum(a for _, a in forecast_income_items)
        forecast_expense = sum(a for _, a in forecast_expense_items)
        forecast_net = forecast_income - forecast_expense
        
        result.quarterly_forecast = {
            "monthly_income": new_monthly_income,
            "monthly_expense": new_monthly_expense,
            "quarterly_income": forecast_income,
            "quarterly_expense": forecast_expense,
            "quarterly_net": forecast_net,
            "income_items": forecast_income_items,
            "expense_items": forecast_expense_items,
        }


def apply_expense_consequences(db, result: TurnResult):
    """
    v2.1: 支出调整后果自动应用
    根据expense_items中各项的 amount/base_amount 比值，自动产生数值后果。
    """
    for item in db.get_expense_items():
        if item.base_amount <= 0:
            continue
        ratio = item.amount / item.base_amount

        if item.category == "servant":
            # 奴仆：影响忠诚度
            servant_name = item.label.replace("奴仆·", "")
            servants = db.get_servants(alive=True)
            servant = next((s for s in servants if s.name == servant_name), None)
            if servant:
                if ratio <= 0.75:
                    loyalty_delta = -random.randint(5, 10)
                elif ratio >= 1.10:
                    loyalty_delta = random.randint(3, 5)
                else:
                    loyalty_delta = 0
                if loyalty_delta:
                    new_loyalty = clamp(servant.loyalty + loyalty_delta)
                    db.conn.execute(
                        "UPDATE servants SET loyalty=? WHERE id=?",
                        (new_loyalty, servant.id)
                    )
                    db.conn.commit()
                    icon = "⚠" if loyalty_delta < 0 else "✅"
                    result.messages.append(
                        f"{icon} {servant.name}忠诚{loyalty_delta:+d}（月钱{ratio:.0%}）"
                    )

        elif item.category == "spouse":
            # 夫侍：影响好感
            spouses = db.get_spouses(alive=True)
            spouse = next((s for s in spouses if s.name in item.label), None)
            if spouse:
                if ratio <= 0.80:
                    aff_delta = -random.randint(3, 5) if ratio <= 0.75 else -random.randint(1, 2)
                    stab_delta = -2 if ratio <= 0.75 else 0
                elif ratio >= 1.10:
                    aff_delta = random.randint(2, 4)
                    stab_delta = 0
                else:
                    aff_delta = 0
                    stab_delta = 0
                if aff_delta:
                    new_aff = clamp(spouse.affection + aff_delta)
                    db.conn.execute(
                        "UPDATE spouses SET affection=? WHERE id=?",
                        (new_aff, spouse.id)
                    )
                    db.conn.commit()
                    result.affection_changes[spouse.name] = \
                        result.affection_changes.get(spouse.name, 0) + aff_delta
                if stab_delta:
                    result.stability_change += stab_delta

        elif item.category == "child":
            # 子女：影响子女好感（存入notes作为叙事提示）
            if ratio <= 0.60:
                result.messages.append(f"⚠ {item.label}：月银过低，子女衣食不周")
            elif ratio >= 1.50:
                result.messages.append(f"✅ {item.label}：锦衣玉食，子女欢喜")


def _update_household_stability(db, result: TurnResult):
    """
    更新后宅稳定度。
    
    R8-fix#12: 增加单配偶场景敏感度。
    旧逻辑：好感40-80无影响、黑化<30无影响、不看恩宠状态 → 单配偶稳定度永远100。
    新逻辑：好感中段有微弱影响、恩宠冷落有惩罚、黑化早期有预警。
    """
    spouses = db.get_spouses(alive=True)
    household = db.get_household()
    current_turn = db.get_current_turn()
    
    if len(spouses) == 0:
        return
    
    delta = 0
    
    # ── 1. 好感度影响（R8-fix#12: 增加中段敏感度）──
    for spouse in spouses:
        if spouse.affection < 20:
            delta -= random.randint(3, 5)   # 极低：严重不稳
        elif spouse.affection < 40:
            delta -= random.randint(1, 3)   # 低：明显不稳
        elif spouse.affection < 60:
            delta -= random.randint(0, 1)   # 中低：微弱不稳（新增）
        elif spouse.affection > 85:
            delta += random.randint(0, 1)   # 高：微弱加稳
        # 60-85: 中性，不影响
    
    # ── 2. 黑化值影响（R8-fix#12: 增加早期预警）──
    for spouse in spouses:
        if spouse.blackening > 50:
            delta -= random.randint(2, 5)   # 高黑化：严重
        elif spouse.blackening > 30:
            delta -= random.randint(1, 2)   # 中黑化：明显
        elif spouse.blackening > 10:
            delta -= random.randint(0, 1)   # 低黑化：微弱（新增）
    
    # ── 3. 恩宠状态影响（R8-fix#12: 全新）──
    for spouse in spouses:
        if spouse.favor_status == "冷落":
            delta -= random.randint(1, 2)   # 被冷落→后宅气氛低沉
    
    # ── 4. 多夫侍自然摩擦 ──
    if len(spouses) > 1:
        delta -= random.randint(0, 2)
    
    # ── 5. P5-6: 多夫侍恩宠不均 ──
    if len(spouses) > 1:
        visit_turns = [s.last_visited_turn for s in spouses]
        max_visit = max(visit_turns) if visit_turns else 0
        min_visit = min(visit_turns) if visit_turns else 0
        if max_visit - min_visit >= 3:
            delta -= random.randint(1, 3)
            result.messages.append("恩宠不均，后宅暗流涌动")
    
    # ── 6. P1-4.5: 夫侍间关系 ──
    if len(spouses) > 1:
        relationships = db.get_all_family_relationships()
        spouse_names = {s.name for s in spouses}
        for rel in relationships:
            if rel["person_a"] in spouse_names and rel["person_b"] in spouse_names:
                if rel["affinity"] <= 20:
                    delta -= random.randint(1, 3)
                elif rel["affinity"] <= 35:
                    delta -= random.randint(0, 1)
                elif rel["affinity"] >= 80:
                    delta += random.randint(0, 1)
    
    result.stability_change = delta
    if delta != 0:
        result.messages.append(f"后宅稳定度 {'+' if delta > 0 else ''}{delta}")


def _update_harem_favor(db, categories_input, choice_title: str, result: TurnResult):
    """P5-6: 更新夫侍恩宠状态和冷落惩罚（P4-A #8 恩宠分配制）
    
    R9-fix#12: 支持多类别输入。玩家选A+B+C+D时，只要任一类别为后宅类别，
    即视为"有关注后宅"，不再因排序问题导致陪伴无效。
    
    规则：
    - 选择"陪伴夫侍"类行动 → 根据恩宠倾向差异化分配好感
    - "雨露均沾" → 所有夫侍均匀加好感
    - "专宠某位" → 该夫侍好感大增，其余微增或不变
    - "自行安排" → 解析玩家自由输入，按提及的夫侍名分配
    - 超过3回合未宠幸的夫侍 → 好感自然下降，进入"冷落"状态
    - 超过6回合未宠幸 → 黑化值上升
    """
    # R9-fix#12: 兼容旧调用方式（str）和新调用方式（list）
    if isinstance(categories_input, str):
        all_categories = [categories_input]
    else:
        all_categories = categories_input if categories_input else ["谨慎行事"]
    
    spouses = db.get_spouses(alive=True)
    if not spouses:
        return
    
    current_turn = db.get_current_turn()
    spouse_name_map = {s.name: s for s in spouses}
    
    # R9-fix#12: 从所有类别中寻找后宅相关类别（而非只看第一个）
    harem_attention_categories = {"陪伴夫侍", "照顾家庭", "赏赐后宅", "管教后宅", "整顿后宅"}
    harem_cats = [c for c in all_categories if c in harem_attention_categories]
    is_harem_turn = len(harem_cats) > 0
    
    # 确定主要的后宅操作类型（优先级：陪伴 > 赏赐 > 管教 > 照顾 > 整顿）
    _HAREM_PRIORITY = ["陪伴夫侍", "赏赐后宅", "管教后宅", "照顾家庭", "整顿后宅"]
    if harem_cats:
        choice_category = next((c for c in _HAREM_PRIORITY if c in harem_cats), harem_cats[0])
    else:
        choice_category = all_categories[0]
    
    # ── P4-A #8: 解析恩宠倾向 ──
    favor_targets = set()  # 被重点关照的夫侍名字
    is_equal = False       # 是否雨露均沾
    
    if is_harem_turn and choice_category == "陪伴夫侍" and len(spouses) > 1:
        title_lower = choice_title
        # 检测"雨露均沾"
        if "雨露均沾" in title_lower:
            is_equal = True
        else:
            # 从选项标题/玩家输入中提取夫侍名字
            for name in spouse_name_map:
                if name in title_lower:
                    favor_targets.add(name)
            # 如果有"补充"文本，也从中提取
            if "补充：" in title_lower or "补充:" in title_lower:
                supp = title_lower.split("补充：")[-1] if "补充：" in title_lower else title_lower.split("补充:")[-1]
                for name in spouse_name_map:
                    if name in supp:
                        favor_targets.add(name)
        # 既没匹配到雨露均沾也没匹配到具体名字 → 默认雨露均沾
        if not is_equal and not favor_targets:
            is_equal = True
    
    for spouse in spouses:
        turns_since_visit = current_turn - spouse.last_visited_turn if spouse.last_visited_turn > 0 else current_turn - spouse.joined_turn
        
        # ── 本回合有关注后宅 ──
        if is_harem_turn:
            if choice_category == "陪伴夫侍":
                # P4-A #8: 差异化好感分配
                if is_equal or len(spouses) == 1:
                    # 雨露均沾 或 只有一位夫侍：均匀分配
                    aff_boost = random.randint(2, 4)
                    db.update_spouse(spouse.id, last_visited_turn=current_turn)
                elif spouse.name in favor_targets:
                    # 被重点关照：大幅加好感
                    aff_boost = random.randint(4, 7)
                    db.update_spouse(spouse.id, last_visited_turn=current_turn)
                else:
                    # 未被重点关照：微量加好感，不刷新 last_visited_turn
                    aff_boost = random.randint(0, 1)
                    # 不刷新 last_visited_turn → 若持续不被关照会进入冷落
                
                if aff_boost > 0:
                    new_aff = min(100, spouse.affection + aff_boost)
                    db.update_spouse(spouse.id, affection=new_aff)
                    result.affection_changes[spouse.name] = aff_boost
            elif choice_category == "赏赐后宅":
                db.update_spouse(spouse.id, last_visited_turn=current_turn)
                aff_boost = random.randint(1, 3)
                new_aff = min(100, spouse.affection + aff_boost)
                db.update_spouse(spouse.id, affection=new_aff)
                result.affection_changes[spouse.name] = aff_boost
            elif choice_category == "管教后宅":
                db.update_spouse(spouse.id, last_visited_turn=current_turn)
                # 管教降黑化，但略降好感
                blk_drop = random.randint(3, 8)
                aff_drop = random.randint(1, 3)
                new_blk = max(0, spouse.blackening - blk_drop)
                new_aff = max(-100, spouse.affection - aff_drop)
                db.update_spouse(spouse.id, blackening=new_blk, affection=new_aff)
                result.affection_changes[spouse.name] = -aff_drop
            else:
                # 照顾家庭/整顿后宅：刷新时间，不加好感
                db.update_spouse(spouse.id, last_visited_turn=current_turn)
        else:
            # ── 本回合未关注后宅 → 按冷落程度分级惩罚 ──
            # R8-fix#16: 4级梯度，冷落感知更明显
            if turns_since_visit >= 6:
                # 严重冷落：好感大降 + 黑化上升
                blk_rise = random.randint(1, 3)
                aff_drop = random.randint(3, 5)
                new_blk = min(100, spouse.blackening + blk_rise)
                new_aff = max(-100, spouse.affection - aff_drop)
                db.update_spouse(spouse.id, blackening=new_blk, affection=new_aff)
                result.affection_changes[spouse.name] = result.affection_changes.get(spouse.name, 0) - aff_drop
                result.messages.append(f"{spouse.name}久受冷落，心生幽怨")
            elif turns_since_visit >= 4:
                # 冷落：好感明显下降 + 微量黑化
                blk_rise = random.randint(0, 1)
                aff_drop = random.randint(2, 4)
                new_blk = min(100, spouse.blackening + blk_rise)
                new_aff = max(-100, spouse.affection - aff_drop)
                db.update_spouse(spouse.id, blackening=new_blk, affection=new_aff)
                result.affection_changes[spouse.name] = result.affection_changes.get(spouse.name, 0) - aff_drop
            elif turns_since_visit >= 2:
                # 平常/轻微冷落：好感缓慢下降
                aff_drop = random.randint(1, 2)
                new_aff = max(-100, spouse.affection - aff_drop)
                db.update_spouse(spouse.id, affection=new_aff)
                result.affection_changes[spouse.name] = result.affection_changes.get(spouse.name, 0) - aff_drop
        
        # ── 更新恩宠状态标签 ──
        # 重新读取最新的 last_visited_turn
        refreshed = db.get_spouses(alive=True)
        refreshed_spouse = next((s for s in refreshed if s.id == spouse.id), None)
        if refreshed_spouse:
            r_turns_since = current_turn - refreshed_spouse.last_visited_turn if refreshed_spouse.last_visited_turn > 0 else current_turn - refreshed_spouse.joined_turn
        else:
            r_turns_since = turns_since_visit
        
        if r_turns_since <= 1:
            new_favor = "受宠"
        elif r_turns_since <= 3:
            new_favor = "平常"
        else:
            new_favor = "冷落"
        
        if new_favor != spouse.favor_status:
            db.update_spouse(spouse.id, favor_status=new_favor)
            # R10-fix#8: 记录恩宠状态变化，供叙事提示使用
            result.favor_changes[spouse.name] = (spouse.favor_status, new_favor)
    
    # 恩宠分配提示消息（P4-A #8）
    if is_harem_turn and choice_category == "陪伴夫侍" and len(spouses) > 1:
        if is_equal:
            result.messages.append("后宅恩宠：雨露均沾")
        elif favor_targets:
            names = "、".join(favor_targets)
            result.messages.append(f"后宅恩宠：重点关照{names}")
    
    # P5-6: 赏赐后宅额外花费（每位夫侍 5-15 两，一次性支出）
    if choice_category == "赏赐后宅" and spouses:
        gift_cost = len(spouses) * random.randint(5, 15)
        result.silver_change -= gift_cost
        result.one_time_expenses.append(("赏赐后宅", gift_cost, f"赏赐{len(spouses)}位夫侍"))
        result.messages.append(f"赏赐后宅花费{gift_cost:.0f}两")


def _check_pregnancy_and_birth(db, result: TurnResult):
    """检查怀孕与生育"""
    spouses = db.get_spouses(alive=True)
    
    for spouse in spouses:
        if spouse.is_pregnant and spouse.pregnancy_months >= 10:
            # 临产
            result.birth_event = {
                "father_name": spouse.name,
                "father_id": spouse.id,
                "is_legitimate": spouse.rank in ("正夫", "平夫"),
            }
            result.messages.append(f"🎉 {spouse.name}即将临盆！")


# ═══════════════════════════════════════════
# P4-4: 武力-健康联动
# ═══════════════════════════════════════════
#
# 原始规则：武力与健康相关（健康<30则武力下降，恢复则武力恢复）。
#
# 实现方案：
#   - martial_base 存储"真实武力"（未受健康惩罚的值）
#   - 当 health < 30 时：martial = martial_base - penalty
#     penalty = int(martial_base * (30 - health) / 60)
#     即健康0时扣减50%武力，健康29时扣减约0.8%
#   - 当 health >= 30 时：martial = martial_base（恢复）
#   - 所有对 martial 的修改（选择效果、AI调整等）实际修改 martial_base
#
# 示例：
#   martial_base=80, health=20 → penalty=int(80*10/60)=13 → martial=67
#   martial_base=80, health=0  → penalty=int(80*30/60)=40 → martial=40
#   martial_base=80, health=30 → penalty=0 → martial=80

MARTIAL_HEALTH_THRESHOLD = 30  # 健康低于此值时武力受罚
MARTIAL_PENALTY_DIVISOR = 60   # 惩罚系数分母（越大惩罚越轻）


def calculate_martial_penalty(martial_base: int, health: int) -> int:
    """
    计算健康对武力的惩罚值。
    
    Returns:
        惩罚值（≥0），从 martial_base 中扣除
    """
    if health >= MARTIAL_HEALTH_THRESHOLD:
        return 0
    # 线性惩罚：health 越低，惩罚越重
    # health=0 → penalty = martial_base * 30/60 = 50%
    # health=29 → penalty = martial_base * 1/60 ≈ 1.7%
    shortfall = MARTIAL_HEALTH_THRESHOLD - health
    penalty = int(martial_base * shortfall / MARTIAL_PENALTY_DIVISOR)
    return max(0, penalty)


def _apply_martial_health_linkage(protagonist, updates: dict, result: TurnResult):
    """
    处理武力-健康联动：
    1. 如果 martial 在 stat_changes 中被修改 → 实际修改 martial_base
    2. 根据（可能已更新的）health 值计算惩罚
    3. 设置最终的 martial 和 martial_base
    """
    # 获取当前 martial_base（-1 表示旧存档未初始化）
    current_base = protagonist.martial_base
    if current_base < 0:
        current_base = protagonist.martial
    
    # 如果本回合有 martial 变化，视为对 martial_base 的修改
    if "martial" in updates:
        new_base = updates["martial"]
    else:
        new_base = current_base
    
    # 获取本回合结束后的 health 值
    final_health = updates.get("health", protagonist.health)
    
    # 计算惩罚
    penalty = calculate_martial_penalty(new_base, final_health)
    final_martial = clamp(new_base - penalty)
    
    # 记录联动效果（用于终端显示）
    old_penalty = calculate_martial_penalty(current_base, protagonist.health)
    old_display_martial = clamp(current_base - old_penalty)
    
    if penalty > 0:
        # 当前受惩罚
        result.martial_health_effect = {
            "penalty": penalty,
            "martial_base": new_base,
            "final_martial": final_martial,
            "health": final_health,
            "status": "penalized",
        }
        # 只在惩罚变化时输出消息（避免每回合重复）
        if old_penalty == 0:
            # 首次触发
            result.messages.append(
                f"⚠️ 健康({final_health})<{MARTIAL_HEALTH_THRESHOLD}，武力受损："
                f"基准{new_base} → 实际{final_martial}（-{penalty}）"
            )
        elif penalty != old_penalty:
            # 惩罚程度变化
            old_display = clamp(current_base - old_penalty)
            result.messages.append(
                f"💪 武力随健康变化：{old_display}→{final_martial}"
                f"（基准{new_base}，惩罚-{penalty}）"
            )
    elif old_penalty > 0 and penalty == 0:
        # 刚刚恢复
        result.martial_health_effect = {
            "penalty": 0,
            "martial_base": new_base,
            "final_martial": final_martial,
            "health": final_health,
            "recovered_from": old_penalty,
            "status": "recovered",
        }
        result.messages.append(
            f"✅ 健康恢复({final_health}≥{MARTIAL_HEALTH_THRESHOLD})，"
            f"武力恢复：{old_display_martial} → {final_martial}"
        )
    
    # 写入 updates
    updates["martial_base"] = new_base
    updates["martial"] = final_martial


def _apply_mechanical_to_db(db, protagonist, result: TurnResult):
    """将机械性数值变化写入数据库（不含属性变化，属性由 AI 驱动后单独写入）"""
    updates = {}
    
    # 银两（R2-03: 允许负数，表示负债）
    new_silver = protagonist.silver + result.silver_change
    updates["silver"] = round(new_silver, 1)
    
    # 月度收支
    updates["monthly_income"] = getattr(result, '_monthly_income', protagonist.monthly_income)
    updates["monthly_expense"] = getattr(result, '_monthly_expense', protagonist.monthly_expense)
    
    # 健康检查（如果机械性变化导致健康为0）
    if "health" in updates and updates["health"] <= 0:
        updates["health"] = 0
        updates["is_alive"] = False
        result.messages.append("⚠️ 主角健康降至0，角色死亡！")
    
    db.update_protagonist(**updates)
    
    # 后宅稳定度
    if result.stability_change:
        household = db.get_household()
        new_stab = clamp(household.stability + result.stability_change)
        db.update_household(stability=new_stab)


# ═══════════════════════════════════════════
# R2-NEW: AI 驱动属性变化 — 校验与应用
# ═══════════════════════════════════════════

STAT_LIMITS = {
    "intelligence":  (-8, 8),
    "worldliness":   (-8, 8),
    "martial":       (-8, 8),
    "leadership":    (-8, 8),
    "health":        (-10, 10),
    "appearance":    (-3, 3),
    "reputation":    (-10, 10),
    "power":         (-8, 8),
}
TOTAL_POSITIVE_CAP = 15   # 单回合正向变化总和上限
TOTAL_NEGATIVE_CAP = -15  # 单回合负向变化总和下限


def validate_stat_changes(ai_changes: dict, categories: list[str]) -> dict:
    """
    校验 AI 提议的属性变化，越界则钳制，缺失则兜底。
    
    Args:
        ai_changes: AI 返回的 stat_changes
            如 {"intelligence": {"delta": 3, "reason": "..."}}
        categories: 玩家选择的所有类别列表（用于兜底计算）
    
    Returns:
        validated: {stat: {"delta": int, "reason": str}} 校验后的变化
    """
    validated = {}
    
    if ai_changes and isinstance(ai_changes, dict):
        total_pos = 0
        total_neg = 0
        
        for stat, change in ai_changes.items():
            if stat not in STAT_LIMITS:
                continue
            if not isinstance(change, dict) or "delta" not in change:
                continue
            
            try:
                delta = int(change["delta"])
            except (ValueError, TypeError):
                continue
            if delta == 0:
                continue
                
            lo, hi = STAT_LIMITS[stat]
            
            # 单属性钳制
            delta = max(lo, min(hi, delta))
            
            # 累计正负总量
            if delta > 0:
                total_pos += delta
            else:
                total_neg += delta
            
            reason = change.get("reason", "")
            validated[stat] = {"delta": delta, "reason": reason}
        
        # 总量钳制（按比例缩减）
        if total_pos > TOTAL_POSITIVE_CAP and total_pos > 0:
            scale = TOTAL_POSITIVE_CAP / total_pos
            for stat in validated:
                if validated[stat]["delta"] > 0:
                    validated[stat]["delta"] = max(1, round(validated[stat]["delta"] * scale))
            # 修正舍入溢出：如果 round() 导致总和仍超上限，从最大项扣减
            _post_sum = sum(v["delta"] for v in validated.values() if v["delta"] > 0)
            if _post_sum > TOTAL_POSITIVE_CAP:
                _overflow = _post_sum - TOTAL_POSITIVE_CAP
                _sorted = sorted((s for s in validated if validated[s]["delta"] > 0),
                                 key=lambda s: validated[s]["delta"], reverse=True)
                for s in _sorted:
                    take = min(_overflow, validated[s]["delta"] - 1)
                    validated[s]["delta"] -= take
                    _overflow -= take
                    if _overflow <= 0:
                        break
        
        if total_neg < TOTAL_NEGATIVE_CAP and total_neg < 0:
            scale = TOTAL_NEGATIVE_CAP / total_neg
            for stat in validated:
                if validated[stat]["delta"] < 0:
                    validated[stat]["delta"] = min(-1, round(validated[stat]["delta"] * scale))
            # 修正舍入溢出
            _post_sum = sum(v["delta"] for v in validated.values() if v["delta"] < 0)
            if _post_sum < TOTAL_NEGATIVE_CAP:
                _overflow = TOTAL_NEGATIVE_CAP - _post_sum
                _sorted = sorted((s for s in validated if validated[s]["delta"] < 0),
                                 key=lambda s: validated[s]["delta"])
                for s in _sorted:
                    take = min(_overflow, -(validated[s]["delta"] + 1))
                    validated[s]["delta"] += take
                    _overflow -= take
                    if _overflow <= 0:
                        break
    
    # ═══ 兜底：AI 完全未提供 stat_changes ═══
    if not validated:
        validated = _fallback_from_categories(categories)
    
    return validated


def _fallback_from_categories(categories: list[str]) -> dict:
    """
    当 AI 未提供 stat_changes 时，从 CHOICE_EFFECTS 兜底计算。
    多类别时合并效果，每个类别的增幅按 1/sqrt(n) 衰减。
    """
    import math
    
    if not categories:
        return {}
    
    n = len(categories)
    decay = 1.0 / math.sqrt(n)  # 1个=100%, 2个=71%, 3个=58%, 4个=50%
    
    merged = {}
    for cat in categories:
        effects = CHOICE_EFFECTS.get(cat, {})
        for stat, (lo, hi) in effects.items():
            raw = random.randint(lo, hi)
            scaled = round(raw * decay)
            if stat in merged:
                merged[stat] += scaled
            else:
                merged[stat] = scaled
    
    result = {}
    for stat, delta in merged.items():
        if delta != 0:
            lo, hi = STAT_LIMITS.get(stat, (-8, 8))
            delta = max(lo, min(hi, delta))
            result[stat] = {"delta": delta, "reason": ""}
    
    return result


def apply_ai_stat_changes(db, validated_changes: dict, turn_result: TurnResult):
    """
    将校验后的 AI 属性变化写入数据库和 TurnResult。
    
    处理：
    1. 主属性（intelligence/worldliness/martial/leadership/health/appearance）→ stat_changes
    2. 名声/权势 → reputation_change / power_change
    3. 武力-健康联动
    4. 生成控制台消息
    
    Args:
        db: 数据库实例
        validated_changes: validate_stat_changes() 的返回值
        turn_result: 当前回合的 TurnResult（会被修改）
    """
    protagonist = db.get_protagonist()
    updates = {}
    
    stat_names = {
        "appearance": "外貌", "intelligence": "智慧", "leadership": "统率",
        "martial": "武力", "worldliness": "世故", "health": "健康",
        "reputation": "名声", "power": "权势",
    }
    
    for stat, change in validated_changes.items():
        delta = change["delta"]
        reason = change.get("reason", "")
        
        if stat in ("reputation", "power"):
            # 名声/权势走独立路径（兼容渲染器）
            current = getattr(protagonist, stat, 0)
            updates[stat] = clamp(current + delta)
            if stat == "reputation":
                turn_result.reputation_change += delta
            else:
                turn_result.power_change += delta
        else:
            # 主属性
            current = getattr(protagonist, stat, 0)
            updates[stat] = clamp(current + delta)
            turn_result.stat_changes[stat] = delta
        
        # 保存原因（供渲染器使用）
        if reason:
            turn_result.attr_change_reasons[stat] = reason
        
        # 控制台消息
        name = stat_names.get(stat, stat)
        if delta > 0:
            msg = f"{name} +{delta}"
        else:
            msg = f"{name} {delta}"
        if reason:
            msg += f" ({reason})"
        turn_result.messages.append(msg)
    
    # 武力-健康联动
    _apply_martial_health_linkage(protagonist, updates, turn_result)
    
    # 健康检查
    if "health" in updates and updates["health"] <= 0:
        updates["health"] = 0
        updates["is_alive"] = False
        turn_result.messages.append("⚠️ 主角健康降至0，角色死亡！")
    
    # 写入数据库
    if updates:
        db.update_protagonist(**updates)


# ═══════════════════════════════════════════
# R2-02: AI 驱动产业变化 — 校验与应用
# ═══════════════════════════════════════════

PROPERTY_INCOME_CAP = 80       # 单个产业月收入上限
PROPERTY_TOTAL_INCOME_CAP = 200  # 所有产业月收入总和上限

def validate_property_updates(ai_updates: list, existing_properties: list) -> list:
    """
    校验 AI 提议的产业变动。

    Args:
        ai_updates: AI 返回的 property_updates 列表
        existing_properties: 当前 DB 中的产业列表 (Property objects)

    Returns:
        validated: 校验通过的变动列表 [{"action": ..., "name": ..., ...}]
    """
    if not ai_updates or not isinstance(ai_updates, list):
        return []

    validated = []
    existing_names = {p.name for p in existing_properties}
    # 追踪本次新增的名称（避免一次提交中重复 add）
    added_names = set()

    for item in ai_updates:
        if not isinstance(item, dict):
            continue

        action = item.get("action", "").strip().lower()
        name = str(item.get("name", "")).strip()

        if not action or not name:
            continue
        if action not in ("add", "update", "remove"):
            continue

        if action == "add":
            # 不允许与已有产业重名
            if name in existing_names or name in added_names:
                _log.warning(f"  ⚠️ 产业更新跳过：'{name}' 已存在，不可重复添加")
                continue
            try:
                income = float(item.get("monthly_income", 0))
            except (ValueError, TypeError):
                income = 0
            income = max(0, min(PROPERTY_INCOME_CAP, income))
            income = round(income, 1)
            validated.append({
                "action": "add",
                "name": name,
                "type": str(item.get("type", "其他")).strip() or "其他",
                "monthly_income": income,
                "notes": str(item.get("notes", "")).strip()[:100],
            })
            added_names.add(name)

        elif action == "update":
            if name not in existing_names:
                _log.warning(f"  ⚠️ 产业更新跳过：'{name}' 不存在，无法更新")
                continue
            try:
                income = float(item.get("monthly_income", 0))
            except (ValueError, TypeError):
                continue  # update 必须有有效的 monthly_income
            income = max(0, min(PROPERTY_INCOME_CAP, income))
            income = round(income, 1)
            entry = {"action": "update", "name": name, "monthly_income": income}
            notes = str(item.get("notes", "")).strip()
            if notes:
                entry["notes"] = notes[:100]
            validated.append(entry)

        elif action == "remove":
            if name not in existing_names:
                _log.warning(f"  ⚠️ 产业移除跳过：'{name}' 不存在")
                continue
            reason = str(item.get("reason", "")).strip()[:100]
            validated.append({"action": "remove", "name": name, "reason": reason})

    # 总收入上限校验：模拟应用后的总月收入
    simulated_income = {}
    for p in existing_properties:
        simulated_income[p.name] = p.monthly_income
    for v in validated:
        if v["action"] == "add":
            simulated_income[v["name"]] = v["monthly_income"]
        elif v["action"] == "update":
            simulated_income[v["name"]] = v["monthly_income"]
        elif v["action"] == "remove":
            simulated_income.pop(v["name"], None)
    total = sum(simulated_income.values())
    if total > PROPERTY_TOTAL_INCOME_CAP:
        # 按比例缩减所有 add/update 的 income
        scale = PROPERTY_TOTAL_INCOME_CAP / total
        for v in validated:
            if v["action"] in ("add", "update"):
                v["monthly_income"] = round(max(0, v["monthly_income"] * scale), 1)
        _log.warning(f"  ⚠️ 产业总收入超限({total:.0f}>{PROPERTY_TOTAL_INCOME_CAP})，已按比例缩减")

    return validated


def apply_property_updates(db, validated_updates: list, turn_result: TurnResult):
    """
    将校验后的产业变动写入数据库，并调整本回合银两。

    流程：
    1. 记录旧的月收入总和
    2. 执行 add/update/remove
    3. 计算新的月收入总和
    4. 差额 × 3（一季度）追加到银两
    5. 更新 protagonist.monthly_income

    Args:
        db: 数据库实例
        validated_updates: validate_property_updates() 的返回值
        turn_result: 当前回合的 TurnResult
    """
    if not validated_updates:
        return

    # 记录旧月收入
    old_properties = db.get_properties()
    old_monthly = sum(p.monthly_income for p in old_properties)
    current_turn = db.get_game_meta().current_turn

    for item in validated_updates:
        action = item["action"]
        name = item["name"]

        if action == "add":
            db.add_property({
                "type": item.get("type", "其他"),
                "name": name,
                "monthly_income": item["monthly_income"],
                "notes": item.get("notes", ""),
                "acquired_turn": current_turn,
            })
            turn_result.messages.append(
                f"📈 新增产业：{name}（{item.get('type','其他')}，月入{item['monthly_income']:.0f}两）"
            )

        elif action == "update":
            kwargs = {"monthly_income": item["monthly_income"]}
            if "notes" in item:
                kwargs["notes"] = item["notes"]
            db.update_property(name, **kwargs)
            turn_result.messages.append(
                f"📊 产业变动：{name} → 月入{item['monthly_income']:.0f}两"
            )

        elif action == "remove":
            db.remove_property(name)
            reason = item.get("reason", "")
            turn_result.messages.append(
                f"📉 产业废弃：{name}" + (f"（{reason}）" if reason else "")
            )

    # 计算新月收入并调整银两
    new_properties = db.get_properties()
    new_monthly = sum(p.monthly_income for p in new_properties)
    income_delta = new_monthly - old_monthly  # 月收入差额（产业部分）
    quarterly_delta = round(income_delta * 3, 1)  # 一季度差额

    # 写入DB时，monthly_income 需包含俸禄（Bug#3/6 fix）
    protagonist = db.get_protagonist()
    salary = get_salary(protagonist.career_rank)
    full_monthly_income = round(new_monthly + salary, 1)

    if quarterly_delta != 0:
        # 追加到本回合银两变化
        new_silver = round(protagonist.silver + quarterly_delta, 1)
        db.update_protagonist(
            silver=new_silver,
            monthly_income=full_monthly_income,
        )
        turn_result.silver_change += quarterly_delta

        # 同步 quarterly_breakdown，使创可贴不触发（Bug#1 fix）
        qb = turn_result.quarterly_breakdown
        if qb and qb.get("totals"):
            t = qb["totals"]
            t["quarterly_income"] = round(t["quarterly_income"] + income_delta * 3)
            t["net_change"] = round(t["net_change"] + quarterly_delta)
            t["monthly_income"] = full_monthly_income
            # 更新 income_items（产业部分）
            new_income_items = []
            if salary > 0:
                new_income_items.append(("俸禄", round(salary * 3)))
            for p in new_properties:
                if p.monthly_income > 0:
                    new_income_items.append((p.name, round(p.monthly_income * 3)))
            qb["income_items"] = new_income_items

        sign = "+" if quarterly_delta > 0 else ""
        turn_result.messages.append(
            f"💰 产业收入变化：月入{old_monthly:.0f}→{new_monthly:.0f}两，"
            f"本季银两{sign}{quarterly_delta:.0f}"
        )
    else:
        # 即使收入没变，也更新 monthly_income（可能有 add+remove 抵消的情况）
        db.update_protagonist(monthly_income=full_monthly_income)


# ═══════════════════════════════════════════
# P3-4.4: 养父子女关系动态变化
# ═══════════════════════════════════════════

def _update_foster_relationships(db, result: TurnResult):
    """
    每回合更新养父/继母与子女之间的关系好感。
    
    规则：
    - 养父在世且与主角好感≥60：每回合好感+1~3（悉心照料）
    - 养父在世但与主角好感<40：每回合好感-1~2（迁怒于子女）
    - 养父在世，好感40-59：小幅波动±1
    - 祖父抚养：每回合好感+0~2（年迈但慈爱）
    """
    children = db.get_children(alive=True)
    spouses = db.get_spouses(alive=True)
    spouse_map = {s.id: s for s in spouses}
    
    for child in children:
        if child.raised_by_type == "birth_father":
            continue  # 生父抚养，不额外处理
        
        if child.raised_by_type == "spouse":
            raiser = spouse_map.get(child.raised_by_id)
            if not raiser or not raiser.is_alive:
                continue
            
            # 养父对主角的好感影响其对养子女的态度
            if raiser.affection >= 60:
                delta = random.randint(1, 3)
            elif raiser.affection < 40:
                delta = -random.randint(1, 2)
            else:
                delta = random.randint(-1, 1)
            
            # 查找并更新关系
            child_name = child.name if child.name != "待取名" else f"待取名_{child.id}"
            db.update_relationship_affinity(child_name, raiser.name, delta)
        
        elif child.raised_by_type == "grandfather":
            # 祖父慈爱但年迈，稳定小幅增长
            delta = random.randint(0, 2)
            child_name = child.name if child.name != "待取名" else f"待取名_{child.id}"
            protagonist = db.get_protagonist()
            if protagonist and getattr(protagonist, 'father_alive', False):
                grandfather_name = getattr(protagonist, 'father_name', '主角之父')
                db.update_relationship_affinity(child_name, grandfather_name, delta)
