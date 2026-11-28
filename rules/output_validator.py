"""
AI 输出后处理校验 — 扫描并拦截违规内容

即使 AI 输出了违反世界观的内容，程序也能在渲染前拦截。

P4A-fix#10: 违规分为"可本地修正"和"需AI重试"两类。
  - 可本地修正：称谓/语序/冗余等纯文本替换问题 → fix_common_terminology 处理
  - 需AI重试：结构问题（缺字段/选项不足）、逻辑问题（性别角色冲突）→ 才触发 API 重调
"""

import re


# 违规模式检测
# 每条格式：(pattern, message, locally_fixable)
#   locally_fixable=True → fix_common_terminology 已覆盖此替换，不需要API重试
#   locally_fixable=False → 需要AI重新生成内容
VIOLATION_PATTERNS = [
    # ═══ 性别职业绑定违规（需AI重试） ═══
    (r"男.{0,3}(秀才|举人|进士|将军|管家|侍卫|小厮|账房|县令|知府|丞相|御史|尚书)",
     "男性不能担任外部职务/公职", False),
    
    (r"女.{0,3}(乳父|丫鬟|皇后|太后|妃嫔)",
     "女性不能担任内部身份", False),
    
    (r"(她|女[子性人]).{0,8}怀孕",
     "女性不能怀孕——只有男性可以怀孕生育", False),
    
    (r"(他|男[子性人]).{0,8}(参加科举|考取功名|入仕|从军|应试|赶考)",
     "男性不能参加科举/从军", False),
    
    (r"(两位女|两个女|女女|两位男|两个男|男男).{0,5}(成婚|婚配|嫁娶)",
     "禁止同性婚姻", False),
    
    (r"(他|男).{0,5}(中了秀才|考中举人|中了进士|金榜题名)",
     "男性不能参加科举考试", False),

    # ═══ 皇室称谓违规 ═══
    # R9-fix#6: 以下模式已有对应的上下文文本替换（fix_common_terminology），标记为可本地修正
    (r"(女|她).{0,6}公主",
     "称谓违规：'公主'在本世界专指男性，皇帝的女儿应称'皇子'", True),
    
    # R9-fix#6: 添加 (?<!皇) 排除 "皇男...皇子" 合法并列的误匹配
    (r"(?<!皇)(男|他).{0,6}皇子",
     "称谓违规：'皇子'在本世界专指女性（皇帝之女），皇帝的儿子应称'皇男'", False),
    
    (r"(长|大|二|三)公主.{0,10}(从政|为官|入仕|科举|领兵|统率|参军)",
     "称谓违规：公主（男性）不能从政/为官/领兵，应改为'皇子'（女性）", True),
    
    # ═══ 冗余/错误的性别强调（可本地修正） ═══
    (r"女帝",
     "称谓冗余：皇帝默认为女性，不需要称'女帝'，直接称'皇帝'即可；只有男性当皇帝时才需要称'男帝'", True),
    
    (r"女子(诗社|书院|学堂|学馆|私塾)",
     "描述冗余：诗社/书院/学堂默认是女子参加，不需要加'女子'前缀", True),
    
    (r"女子当家",
     "描述冗余：女子当家是必然的，不需要强调'女子'，直接说'当家'即可", True),
    
    # ═══ 家族称谓违规（可本地修正） ═══
    (r".家(独女|小女|长女|次女|大女)",
     "称谓违规：'子/女'指女性后代，应用'独子/幼子/长子/次子'而非'独女/小女/长女/次女'", True),
    
    # R9-fix#6: 以下模式已有上下文文本替换，标记为可本地修正
    (r"(他|男).{0,6}嫡子",
     "称谓违规：'嫡子'指女性嫡出后代，男性嫡出后代应称'嫡男'", True),
    
    (r"(他|男).{0,6}之子",
     "称谓违规：'之子'指女性后代，男性后代应称'之男'", True),
    
    # ═══ 礼仪年龄用语反用（R9-fix#6: 已有上下文文本替换，可本地修正） ═══
    (r"(她|女[子性人]).{0,8}及笄",
     "礼仪违规：'及笄之年'用于男性成年礼，女性应用'弱冠之年'", True),
    
    (r"(他|男[子性人]).{0,8}弱冠",
     "礼仪违规：'弱冠之年'用于女性成年礼，男性应用'及笄之年'", True),

    # ═══ 性别翻转用语错误（可本地修正） ═══
    (r"之女",
     "称谓违规：本世界不用'之女'，女性后代应称'之子'（如'商贾之子''官商之子'）", True),
    
    (r"女官",
     "称谓冗余：官员默认为女性，不需要称'女官'，直接称'官员'即可", True),
    
    (r"女将",
     "称谓冗余：将军默认为女性，不需要称'女将'，直接称'将军'即可", True),
    
    # R9-fix#3: 侠女/女侠
    (r"(?:侠女|女侠)",
     "称谓冗余：侠客默认为女性，不需要称'侠女/女侠'，应称'游侠/侠客'", True),
    
    (r"才女",
     "称谓违规：有才华的女性在本世界应称'才子'，有才华的男性称'才男'", True),
    
    (r"女红",
     "称谓违规：刺绣针线等手工活在本世界属于男性，应称'男红'而非'女红'", True),
    
    (r"夫妻",
     "称谓违规：本世界伴侣应称'妻夫'（妻在前），不是'夫妻'", True),
    
    (r"主母",
     "称谓违规：内宅男性主人在本世界应称'主父'，不是'主母'", True),
    
    # ═══ 并列语序违规（可本地修正） ═══
    (r"父母",
     "语序违规：本世界称'母父'（母在前），不是'父母'", True),
    
    (r"男大当嫁.{0,2}女大当婚",
     "语序违规：并列表述中女性在前，应为'女大当婚、男大当嫁'", True),

    # ═══ "妻君"误用检测（可本地修正——fix_parent_addressing处理） ═══
    (r"(母父|母亲|父亲).{0,30}(道|说|言|曰|叮嘱|催促|劝).{0,60}妻君",
     "称呼违规：母父对女儿的称呼应为'我儿/吾儿'，'妻君'只有丈夫对妻子才能用", True),
]


def scan_violations(text: str) -> list[str]:
    """
    扫描 AI 输出文本中的规则违反
    
    Returns:
        违规描述列表，为空则表示无违规
    """
    violations = []
    for pattern, message, _fixable in VIOLATION_PATTERNS:
        matches = re.findall(pattern, text)
        if matches:
            violations.append(f"⚠️ {message}（匹配内容：{'、'.join(str(m) for m in matches[:3])}）")
    return violations


def scan_violations_classified(text: str) -> tuple[list[str], list[str]]:
    """
    P4A-fix#10: 扫描违规并分类返回。
    
    Returns:
        (locally_fixable, needs_retry):
        - locally_fixable: 可由 fix_common_terminology 本地修正的违规
        - needs_retry: 需要 AI 重新生成的违规
    """
    locally_fixable = []
    needs_retry = []
    for pattern, message, fixable in VIOLATION_PATTERNS:
        matches = re.findall(pattern, text)
        if matches:
            desc = f"⚠️ {message}（匹配内容：{'、'.join(str(m) for m in matches[:3])}）"
            if fixable:
                locally_fixable.append(desc)
            else:
                needs_retry.append(desc)
    return locally_fixable, needs_retry


def validate_narrative_json(narrative: dict) -> list[str]:
    """
    校验 AI 返回的 JSON 叙事结构
    
    检查项：
    1. 必需字段是否存在
    2. 文本内容是否违规
    3. 选项是否合理（至少2个，最多6个）
    """
    violations = []
    
    # 检查必需字段
    required_fields = ["national_events", "family_events", "options"]
    for field in required_fields:
        if field not in narrative:
            violations.append(f"缺少必需字段：{field}")
    
    # 检查选项数量
    options = narrative.get("options", [])
    if len(options) < 2:
        violations.append(f"选项数量不足：至少需要2个，当前{len(options)}个")
    if len(options) > 6:
        violations.append(f"选项数量过多：最多6个，当前{len(options)}个")
    
    # 检查选项结构
    for i, opt in enumerate(options):
        if "label" not in opt or "title" not in opt:
            violations.append(f"选项{i+1}缺少label或title字段")
    
    # 扫描所有文本内容
    import json
    full_text = json.dumps(narrative, ensure_ascii=False)
    text_violations = scan_violations(full_text)
    violations.extend(text_violations)
    
    return violations


def validate_narrative_json_classified(narrative: dict) -> tuple[list[str], list[str], list[str]]:
    """
    P4A-fix#10: 分类校验 AI 返回的 JSON 叙事结构。
    
    Returns:
        (structural, locally_fixable, needs_retry):
        - structural: 结构性问题（缺字段/选项不足）→ 需API重试
        - locally_fixable: 可本地修正的称谓/语序违规
        - needs_retry: 需AI重试的逻辑违规（性别角色冲突等）
    """
    structural = []
    
    # 检查必需字段
    required_fields = ["national_events", "family_events", "options"]
    for field in required_fields:
        if field not in narrative:
            structural.append(f"缺少必需字段：{field}")
    
    # 检查选项数量
    options = narrative.get("options", [])
    if len(options) < 2:
        structural.append(f"选项数量不足：至少需要2个，当前{len(options)}个")
    if len(options) > 6:
        structural.append(f"选项数量过多：最多6个，当前{len(options)}个")
    
    # 检查选项结构
    for i, opt in enumerate(options):
        if "label" not in opt or "title" not in opt:
            structural.append(f"选项{i+1}缺少label或title字段")
    
    # 扫描所有文本内容——分类
    import json
    full_text = json.dumps(narrative, ensure_ascii=False)
    locally_fixable, needs_retry = scan_violations_classified(full_text)
    
    return structural, locally_fixable, needs_retry


def validate_career_update(
    narrative: dict,
    current_career_path: str,
    current_career_rank: str,
    protagonist_attrs: dict,
    current_turn: int = 0,
) -> list[str]:
    """
    P4-2: 校验 AI 返回的 career_update 是否合理。
    
    如果不合理，返回违规描述列表，由 turn_executor 决定是否拒绝并重试。
    """
    career_update = narrative.get("career_update", {})
    if not career_update:
        return []
    
    new_rank = career_update.get("new_career_rank", "")
    if not new_rank or not isinstance(new_rank, str) or not new_rank.strip():
        return []  # 没有实质性的职级变动
    
    new_rank = new_rank.strip()
    
    # P4A-fix6 + R8-fix#8 + P2-fix: 路线从"白手起家"变更为具体路线时，至少需要3个回合
    # P2-fix: 降级为"警告"而非"不合理"，避免触发昂贵的 AI 重试（30-50s）。
    # _should_block_premature_path() 会在应用阶段静默拦截过早的路线确认，效果等价但无额外等待。
    new_path = career_update.get("new_career_path", "")
    if (new_path and new_path.strip() 
        and current_career_path in ("白手起家", "待定", "")
        and current_turn <= 2):
        return [
            f"⚠️ 仕途变动警告：第{current_turn}回合路线'{new_path}'过早确认，将在应用阶段拦截。"
        ]
    
    from rules.career_validator import validate_promotion
    
    # 如果路线也变了，用新路线做校验
    new_path = career_update.get("new_career_path", "")
    effective_path = new_path if new_path and new_path.strip() else current_career_path
    
    result = validate_promotion(
        effective_path,
        current_career_rank,
        new_rank,
        protagonist_attrs,
    )
    
    violations = []
    if not result.is_valid:
        violations.append(
            f"⚠️ 仕途变动不合理：{current_career_rank}→{new_rank}。"
            f"原因：{result.reason}"
        )
    
    for w in (result.warnings or []):
        violations.append(f"⚠️ 仕途变动警告：{w}")
    
    return violations


def build_correction_prompt(violations: list[str]) -> str:
    """构建修正指令，要求 AI 重新生成"""
    return (
        "你的上一次输出包含以下违规内容，请修正后重新输出完整JSON：\n"
        + "\n".join(f"  - {v}" for v in violations)
        + "\n\n请特别注意本世界的核心规则：\n"
        "1. 女尊男卑——女性担任官职和外部事务，男性负责内务与生育。\n"
        "2. 管家、侍卫、小厮=女性；乳父、丫鬟=男性。只有男性可以怀孕。\n"
        "3. 皇帝默认女性，不需要加'女'字；只有男性当皇帝时才称'男帝'。\n"
        "4. 皇子=皇帝之女，皇男=皇帝之男，公主=男性封爵。\n"
        "5. 子/嫡子=女性后代，男/嫡男=男性后代。'之子'=女性后代，'之男'=男性后代，禁止用'之女'。\n"
        "6. 弱冠=女性成年礼，及笄=男性成年礼。\n"
        "7. 不要冗余强调女性主导地位（如'女子诗社''女子当家'），这在本世界是默认的。\n"
        "8. 官员、将军默认女性，不加'女'字（禁止'女官''女将'）。\n"
        "9. 才女→才子，女红→男红，夫妻→妻夫，主母→主父，父母→母父。所有现实中带'女'字的词都需检查是否应翻转。\n"
        "10. 并列语序女性在前：'女大当婚、男大当嫁'，'女男'，'妻夫'，'母父'。\n"
        "11. 奴仆称女主人为'主君'（非'妻君'），称女主人之女为'少君/少主'。'妻君'是夫郎对配偶的专属称呼。\n"
        "12. '妻君/妻主'仅限丈夫→妻子的称呼。母父对女儿应用'我儿/吾儿'，绝不能用'妻君'！\n"
        "13. '弱冠'特指20岁（女性），'及笄'特指15岁（男性），年龄必须准确匹配，不可提前使用。\n"
        "14. 仕途晋升不可跳级：文官单次最多跨3级，科举不可跳级（白身→秀才→举人→进士），"
        "举人最高初授正九品，进士最高初授从七品。请参考'发展路线参考'中的属性要求。\n"
    )
