"""
性别-职业绑定规则 — 硬编码校验

替代原 Prompt 中反复强调的「绝对规则」，
由程序强制保证，无论 AI 输出什么都不会违规。
"""


class RuleViolation(Exception):
    """规则违反异常"""
    pass


# 只有女性可以担任的角色
FEMALE_ONLY_ROLES = {
    "皇帝", "官员", "将军", "士兵", "秀才", "举人", "进士",
    "商人", "庄头", "管家", "账房", "小厮", "侍卫", "老板",
    "丞相", "县令", "主事", "刺史", "知府", "驸马",
    "州判", "通判", "同知", "州牧", "太守", "御史",
    "尚书", "侍郎", "学士", "典史", "巡检",
    "总兵", "参将", "游击", "都司", "千总", "把总",
    # 皇室女性称谓
    "皇子", "亲王", "郡王", "国君", "主君",
    # 商业/营生/劳作角色（外事皆为女性）
    "伙计", "帮工", "掌柜", "学徒", "账房先生",
    "跑堂", "脚夫", "船工", "镖师", "车夫",
    "铺子帮工", "店伙", "商队", "货郎",
    "里正", "保长", "乡绅", "族长",
    "郎中", "大夫", "仵作", "师傅", "教头",
}

# ── 外事关键词：role/position 中含有这些词的角色默认女性 ──
# （用于模糊匹配 AI 生成的自由职业文本）
FEMALE_OCCUPATION_KEYWORDS = {
    "商", "铺", "店", "掌柜", "伙计", "帮工", "账房",
    "官", "将", "兵", "卒", "尉", "校", "都",
    "师傅", "教头", "镖", "郎中", "大夫",
    "里正", "保长", "族长", "乡绅",
    "秀才", "举人", "进士", "学士",
}

# 只有男性可以担任的角色
MALE_ONLY_ROLES = {
    "皇后", "太后", "妃嫔", "乳父", "丫鬟",
    "正夫", "平夫", "侧夫", "庶夫", "侍夫", "通房",
    "贵人", "美人", "才人", "良人", "选侍", "淑人",
    # 皇室男性称谓
    "皇男", "公主", "郡主", "翁主",
    "亲王夫", "郡王夫", "国君夫人", "主君夫人",
}


def validate_gender_role(sex: str, role: str) -> bool:
    """
    校验性别与职业是否匹配
    
    Args:
        sex: "男" 或 "女"
        role: 角色/职业名称
    
    Returns:
        True 如果合法
    
    Raises:
        RuleViolation: 如果违规
    """
    if sex == "男" and role in FEMALE_ONLY_ROLES:
        raise RuleViolation(f"规则违反：男性不能担任「{role}」——该职务仅限女性")
    if sex == "女" and role in MALE_ONLY_ROLES:
        raise RuleViolation(f"规则违反：女性不能担任「{role}」——该身份仅限男性")
    return True


def validate_marriage(person_a_sex: str, person_b_sex: str) -> bool:
    """校验婚姻合法性：必须女娶男嫁"""
    if person_a_sex == person_b_sex:
        raise RuleViolation("规则违反：禁止同性婚姻，必须是女娶男嫁")
    return True


def validate_pregnancy(sex: str) -> bool:
    """校验生育合法性：只有男性可以怀孕"""
    if sex == "女":
        raise RuleViolation("规则违反：只有男性可以怀孕生育")
    return True


def validate_keju(sex: str) -> bool:
    """校验科举资格：只有女性可以参加"""
    if sex == "男":
        raise RuleViolation("规则违反：男性绝对不能参加科举、读书入仕")
    return True


def validate_servant_role(sex: str, role: str) -> bool:
    """
    校验仆从性别与岗位的绑定
    管家、账房、小厮、侍卫 → 女性
    乳父、丫鬟 → 男性
    """
    female_servant_roles = {"管家", "账房", "小厮", "侍卫"}
    male_servant_roles = {"乳父", "丫鬟"}

    if role in female_servant_roles and sex != "女":
        raise RuleViolation(f"规则违反：「{role}」必须是女性")
    if role in male_servant_roles and sex != "男":
        raise RuleViolation(f"规则违反：「{role}」必须是男性")
    return True


def validate_all_npc(npc_data: dict) -> bool:
    """对一个 NPC 数据做全面校验"""
    sex = npc_data.get("sex", "")
    role = npc_data.get("role", "")
    position = npc_data.get("position", "")

    if role:
        validate_gender_role(sex, role)
    if position:
        # 职位也可能暗含性别限制
        for keyword in FEMALE_ONLY_ROLES:
            if keyword in position:
                if sex == "男":
                    raise RuleViolation(f"规则违反：男性不能担任包含「{keyword}」的职位「{position}」")
        for keyword in MALE_ONLY_ROLES:
            if keyword in position:
                if sex == "女":
                    raise RuleViolation(f"规则违反：女性不能担任包含「{keyword}」的身份「{position}」")
    return True


def auto_correct_npc_gender(npc_data: dict) -> tuple[bool, str]:
    """
    自动修正 NPC 的性别-职业冲突，而非直接拒绝。
    
    规则：
    - 如果 role/position 命中 FEMALE_ONLY_ROLES 或 FEMALE_OCCUPATION_KEYWORDS，
      但 sex="男" → 自动改为 "女"
    - 如果 role/position 命中 MALE_ONLY_ROLES，但 sex="女" → 自动改为 "男"
    - 仆从岗位有特殊性别绑定
    
    R9-fix#7 改进：
    - 后代/亲属上下文排除：position 为"X之子/X之男/X家的"格式时，
      不因父辈职业关键词而修正性别
    - 关系上下文推断：议亲对象/夫婿候选等暗示特定性别
    
    Returns:
        (was_corrected, correction_message)
    """
    sex = npc_data.get("sex", "")
    role = npc_data.get("role", "")
    position = npc_data.get("position", "")
    name = npc_data.get("name", "?")
    relation = npc_data.get("relation_to_protagonist", "")
    
    combined_text = f"{role}·{position}"
    
    # ══ R9-fix#7: 预检测 — 后代/亲属上下文 ══
    # "乡绅之子""将军之男""县令家的公子"等表示此人是某职业者的后代/亲属，
    # 不是从事该职业本身。此时不应因父辈职业关键词而修正性别。
    _DESCENDANT_PATTERNS = [
        "之子", "之男", "之女", "家的", "之后",
        "的儿", "的男", "的女", "之幼", "之长",
        "之嫡", "之庶", "遗孤", "孤子", "孤男",
    ]
    position_is_descendant = any(pat in position for pat in _DESCENDANT_PATTERNS)
    
    # ══ R9-fix#7: 关系上下文性别推断 ══
    # 某些关系明确暗示 NPC 性别（基于女尊世界：主角为女性）
    # 议亲/嫁娶对象 → NPC 应为男性
    _RELATION_MALE_MARKERS = [
        "议亲对象", "议亲人选", "待嫁", "夫婿候选", "联姻人选",
        "入赘人选", "纳夫人选", "相看对象", "婚配人选",
    ]
    # 某些关系暗示女性
    _RELATION_FEMALE_MARKERS = [
        "竞争对手", "同科", "同窗", "同僚", "上司", "上官",
    ]
    
    relation_suggests_male = any(m in relation for m in _RELATION_MALE_MARKERS)
    relation_suggests_female = any(m in relation for m in _RELATION_FEMALE_MARKERS)
    
    # 如果关系明确指向男性但当前为女性 → 修正
    if relation_suggests_male and sex == "女":
        npc_data["sex"] = "男"
        return True, f"NPC「{name}」关系为「{relation}」暗示应为男性（议亲/嫁娶对象），性别自动修正为男性"
    
    # ── 检查1: role 精确匹配 ──
    if sex == "男" and role in FEMALE_ONLY_ROLES:
        # R9-fix#7: 如果关系暗示应为男性，不修正（关系优先于角色推断）
        if relation_suggests_male:
            return False, ""
        npc_data["sex"] = "女"
        return True, f"NPC「{name}」角色「{role}」为外事职业，性别自动修正为女性"
    
    if sex == "女" and role in MALE_ONLY_ROLES:
        npc_data["sex"] = "男"
        return True, f"NPC「{name}」角色「{role}」为内务身份，性别自动修正为男性"
    
    # ── 检查2: position 精确匹配 ──
    # R9-fix#7: 如果 position 是后代/亲属描述，跳过此检查
    if not position_is_descendant:
        if sex == "男" and position:
            for keyword in FEMALE_ONLY_ROLES:
                if keyword in position:
                    # R9-fix#7: 关系暗示男性时不修正
                    if relation_suggests_male:
                        break
                    npc_data["sex"] = "女"
                    return True, f"NPC「{name}」职位「{position}」含外事关键词「{keyword}」，性别自动修正为女性"
        
        if sex == "女" and position:
            for keyword in MALE_ONLY_ROLES:
                if keyword in position:
                    npc_data["sex"] = "男"
                    return True, f"NPC「{name}」职位「{position}」含内务关键词「{keyword}」，性别自动修正为男性"
    else:
        # position 是后代描述，记录跳过原因
        # 检查是否需要记录日志（仅当确实有关键词命中时才说明）
        for keyword in FEMALE_ONLY_ROLES:
            if keyword in position and sex == "男":
                # 不修正，只记录
                pass  # 调用处会看到 was_corrected=False
                break
    
    # ── 检查3: 外事关键词模糊匹配（兜底，但尊重明确的男性身份描述）──
    if sex == "男":
        # R9-fix#7: 后代描述也跳过模糊匹配
        if position_is_descendant:
            pass  # 不做外事关键词模糊匹配
        else:
            # 先检查是否有明确的男性身份标记（保护词）
            # 例如"邻铺主父之男儿"中的"之男儿"明确表示本人是男性，不应因"铺"字而被修正
            male_identity_markers = {
                "之男", "男儿", "公子", "夫郎", "夫人", "之父", "主父",
                "郎君", "少爷", "世子", "皇男", "之子",
            }
            # 在 role、position、relation 中寻找男性身份标记
            has_male_identity = any(
                marker in text
                for text in (combined_text, relation)
                for marker in male_identity_markers
            )
            
            if not has_male_identity and not relation_suggests_male:
                # 仅在没有明确男性身份标记、且关系不暗示男性时，才做外事关键词模糊匹配
                for keyword in FEMALE_OCCUPATION_KEYWORDS:
                    if keyword in combined_text:
                        npc_data["sex"] = "女"
                        return True, f"NPC「{name}」角色描述含外事关键词「{keyword}」，性别自动修正为女性"
    
    # ── 检查4: 仆从特殊岗位 ──
    female_servant_roles = {"管家", "账房", "小厮", "侍卫"}
    male_servant_roles = {"乳父", "丫鬟"}
    
    if role in female_servant_roles and sex != "女":
        npc_data["sex"] = "女"
        return True, f"NPC「{name}」仆从岗位「{role}」必须为女性，性别自动修正"
    if role in male_servant_roles and sex != "男":
        npc_data["sex"] = "男"
        return True, f"NPC「{name}」仆从岗位「{role}」必须为男性，性别自动修正"
    
    return False, ""
