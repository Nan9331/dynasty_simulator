"""
上下文工具函数 — 状态快照、事件检索、NPC 选择等共享工具
"""

import re
from engine.database import GameDB


def generate_state_snapshot(db: GameDB) -> str:
    """从数据库生成当前状态的文本摘要（供 AI 参考）"""
    meta = db.get_game_meta()
    p = db.get_protagonist()
    dynasty = db.get_dynasty()
    spouses = db.get_spouses(alive=True)
    children = db.get_children(alive=True)
    household = db.get_household()
    servants = db.get_servants(alive=True)
    properties = db.get_properties()

    # 太后/太皇太后信息：过滤"从未存在"的条目，保留"已逝"（曾存在但已故）
    # "无"/"不存在" = 从未存在，不注入上下文
    # "已逝"/"已故"/"已薨" = 曾存在但已故，保留（AI需要知道这些历史人物）
    _NEVER_EXISTED_KW = ("无", "不存在")
    dowager_lines = []
    if dynasty.dowager_info:
        for part in re.split(r'[；;]', dynasty.dowager_info):
            part = part.strip()
            if not part:
                continue
            title_part = part.split("：")[-1].strip() if "：" in part else part.split(":")[-1].strip() if ":" in part else part
            if any(title_part == kw or title_part.startswith(kw) for kw in _NEVER_EXISTED_KW):
                continue
            dowager_lines.append(part)
    dowager_section = "\n".join(dowager_lines) if dowager_lines else ""
    dowager_line = f"\n{dowager_section}" if dowager_section else ""
    # fix#5: 太后近况（与属性分离）
    dowager_status = getattr(dynasty, 'dowager_status', '') or ''
    if dowager_status.strip():
        dowager_line += f"\n太后近况：{dowager_status.strip()}"

    # P4-4: 武力-健康联动 — 计算武力显示值
    _martial_base = getattr(p, 'martial_base', -1)
    if _martial_base < 0:
        _martial_base = p.martial
    if _martial_base != p.martial and p.health < 30:
        martial_display = f"{p.martial}（基准{_martial_base}，因健康低迷-{_martial_base - p.martial}）"
    else:
        martial_display = str(p.martial)

    snapshot = f"""### 王朝（⚠以下所有年龄均为系统自动维护的最新值，dynasty_update中必须原样照抄，禁止+1或修改！）
{meta.dynasty_name}·{meta.era_name}{meta.current_year}年·{meta.current_season}（第{meta.current_turn}回合）
⚠ 当前年号纪年={meta.current_year}年，即皇帝已在位{meta.current_year}年{"（非新帝！禁止使用「新帝」称谓）" if meta.current_year > 5 else ""}
朝堂：{dynasty.court_status}
经济：{dynasty.economy_status}
军情：{dynasty.military_status}
文化：{dynasty.culture_status}
皇帝：{dynasty.emperor_name} ({dynasty.emperor_age}岁) | {dynasty.emperor_personality} | {dynasty.emperor_ability} (能力:{dynasty.emperor_ability_score}) | 健康:{dynasty.emperor_health}"""

    # fix#5: 皇帝近况
    emperor_status = getattr(dynasty, 'emperor_status', '') or ''
    if emperor_status.strip():
        snapshot += f"\n皇帝近况：{emperor_status.strip()}"

    snapshot += f"""
皇后：{dynasty.empress_name} ({dynasty.empress_age}岁) | {dynasty.empress_personality} | 能力:{dynasty.empress_ability} | 健康:{dynasty.empress_health} | 出身:{dynasty.empress_family}"""

    # fix#5: 皇后近况
    empress_status = getattr(dynasty, 'empress_status', '') or ''
    if empress_status.strip():
        snapshot += f"\n皇后近况：{empress_status.strip()}"

    snapshot += f"""{dowager_line}
皇嗣：{dynasty.heirs_info}"""

    # fix#5: 皇嗣近况（与属性分离）
    heirs_status = getattr(dynasty, 'heirs_status', '') or ''
    if heirs_status.strip():
        snapshot += f"\n皇嗣近况：{heirs_status.strip()}"

    snapshot += f"""

### 主角
{p.name}（第{p.generation}代家主），{p.age}岁，{p.sex}
出身：{p.origin} | 路线：{p.career_path}（{p.career_rank}）
属性：外貌{p.appearance}（{p.appearance_desc}）| 智慧{p.intelligence}（{p.intelligence_desc}）| 统率{p.leadership}（{p.leadership_desc}）| 武力{martial_display}（{p.martial_desc}）| 世故{p.worldliness}（{p.worldliness_desc}）
健康：{p.health} | 秉性：{p.trait_1} & {p.trait_2}
名声：{p.reputation}（{p.reputation_desc}）| 权势：{p.power}（{p.power_desc}）| 银两：{p.silver:.0f}两
月收入：{p.monthly_income:.0f}两 | 月支出：{p.monthly_expense:.0f}两"""

    # v2.1: 支出明细（从expense_items读取，含category供AI调整时使用）
    try:
        expense_items = db.get_expense_items()
        if expense_items:
            exp_parts = []
            for item in expense_items:
                if item.amount > 0:
                    exp_parts.append(f"{item.label}{item.amount:.1f}")
            if exp_parts:
                snapshot += f"\n支出构成：{'、'.join(exp_parts)}"
            # 为AI提供支出可调项明细（category/label/范围），供expense_changes使用
            adjustable = []
            for item in expense_items:
                if item.amount > 0 and item.min_amount < item.max_amount:
                    adjustable.append(
                        f"  {item.category}/{item.label}：当前{item.amount:.1f}两（范围{item.min_amount:.1f}~{item.max_amount:.1f}）"
                    )
            if adjustable:
                snapshot += "\n支出可调项（expense_changes中category/label必须与此完全一致）：\n" + "\n".join(adjustable)
    except Exception:
        pass  # 兼容旧存档无expense_items表

    # 第一代主角特殊标注
    if p.generation == 1:
        snapshot += "身份：第一代家主（祖宗），母父已故，无在世长辈\n"
    
    # P1-3.5: 主角父亲状态（非第一代可能有在世父亲）
    if p.father_alive and p.father_name:
        snapshot += f"主角之父：{p.father_name}，{p.father_age}岁，健康{p.father_health}\n"

    # P4-4: 武力-健康联动提示
    martial_base = getattr(p, 'martial_base', -1)
    if martial_base < 0:
        martial_base = p.martial
    from engine.turn_processor import MARTIAL_HEALTH_THRESHOLD, calculate_martial_penalty
    current_penalty = calculate_martial_penalty(martial_base, p.health)
    if current_penalty > 0:
        snapshot += (
            f"⚠️ 武力受健康影响：基准武力{martial_base}，"
            f"因健康({p.health})<{MARTIAL_HEALTH_THRESHOLD}，"
            f"当前实际武力{p.martial}（-{current_penalty}）。"
            f"健康恢复到{MARTIAL_HEALTH_THRESHOLD}以上则武力恢复。\n"
        )
    elif p.health < 50:
        snapshot += (
            f"注意：健康({p.health})偏低，"
            f"若降至{MARTIAL_HEALTH_THRESHOLD}以下将影响武力。\n"
        )

    # P4-2: 发展路线护栏 — 生成仕途/发展提示
    from rules.career_validator import generate_career_hints
    protagonist_attrs = {
        "intelligence": p.intelligence, "martial": p.martial,
        "worldliness": p.worldliness, "leadership": p.leadership,
    }
    career_hints = generate_career_hints(
        p.career_path, p.career_rank, protagonist_attrs, meta.current_turn
    )
    if career_hints:
        snapshot += f"\n### 发展路线参考\n{career_hints}\n"

    # 后宅
    snapshot += f"\n### 后宅（稳定度：{household.stability}）\n"
    if household.generation_chars:
        snapshot += f"字辈：{household.generation_chars}\n"
    
    # P1-2.2: 获取所有夫郎的母家成员
    all_family_members = db.get_all_spouse_family_members()
    
    if spouses:
        for s in spouses:
            pregnant_mark = "🤰怀孕中" if s.is_pregnant else ""
            # P2-2.1: 显示能力评价文字（如有）
            ability_text = f"，能力：{s.ability_desc}" if s.ability_desc else f"，能力{s.ability}"
            # P5-6: 恩宠状态
            favor_text = f"，恩宠：{s.favor_status}" if s.favor_status != "平常" else ""
            snapshot += (f"- {s.rank}·{s.name}，{s.age}岁，好感{s.affection}，"
                        f"健康{s.health}，黑化{s.blackening}{ability_text}{favor_text} {pregnant_mark}\n")
            # 母家基本信息
            if s.family_info or s.family_career or s.family_wealth:
                family_text = s.family_info or ""
                if s.family_career:
                    family_text += f"，{s.family_career}" if family_text else s.family_career
                if s.family_wealth:
                    family_text += f"（{s.family_wealth}）"
                snapshot += f"  母家：{family_text}\n"
            # P1-2.2: 母家成员结构化展示
            family_members = all_family_members.get(s.id, [])
            if family_members:
                snapshot += "  母家成员：\n"
                for fm in family_members:
                    status_mark = "" if fm.status == "在世" else f"（{fm.status}）"
                    age_text = f"，{fm.age}岁" if fm.age > 0 else ""
                    role_text = f"，{fm.role}" if fm.role and fm.role != "不详" else ""
                    snapshot += f"    └ {fm.relation}·{fm.name}（{fm.sex}）{age_text}{role_text}{status_mark}\n"
    else:
        snapshot += "- 暂无夫侍\n"

    # 子嗣
    snapshot += f"\n### 子嗣（共{len(children)}人）\n"
    if children:
        for c in children:
            heir_mark = "【继承人】" if getattr(c, 'is_heir', False) else (
                "【继承人】" if c.heir_rank == 1 else "")
            legit = "嫡出" if c.is_legitimate else "庶出"
            custody_mark = ""
            if c.raised_by_type == "spouse":
                # 找到抚养人名字
                raiser = next((s for s in spouses if s.id == c.raised_by_id), None)
                raiser_name = raiser.name if raiser else "未知"
                custody_mark = f"，由{raiser_name}抚养"
            elif c.raised_by_type == "grandfather":
                custody_mark = f"，由主角之父抚养"
            trait_mark = f"，秉性：{c.trait}" if c.trait else ""
            if getattr(c, 'trait_2', '') and c.trait_2:
                trait_mark += f"·{c.trait_2}"
            # Phase 3: 成长阶段与教育
            stage = getattr(c, 'growth_stage', '') or ""
            edu = getattr(c, 'education_type', '') or ""
            growth_info = ""
            if stage:
                growth_info += f"，{stage}"
            if edu:
                growth_info += f"·{edu}"
            # Phase 3: 关键属性（仅对少年以上子嗣展示）
            attr_info = ""
            if c.age >= 12 and c.sex == "女":
                attrs = []
                for attr, label in [("intelligence", "智"), ("leadership", "统"),
                                    ("martial", "武"), ("worldliness", "世")]:
                    val = getattr(c, attr, 50) or 50
                    if val >= 60:
                        attrs.append(f"{label}{val}")
                if attrs:
                    attr_info = f"，{'·'.join(attrs)}"
            # P0-B fix#6: 婚姻状态
            marriage_mark = ""
            if c.is_married:
                marriage_mark = f"，已婚（配偶：{c.spouse_info or '未详'}）"
            snapshot += f"- {c.name}（{c.sex}），{c.age}岁，{legit}，生父：{c.father_name}{custody_mark}{trait_mark}{growth_info}{attr_info}{marriage_mark} {heir_mark}\n"
    else:
        snapshot += "- 暂无子嗣\n"

    # 家庭关系（P1-4.1/4.2/4.3）
    relationships = db.get_all_family_relationships()
    if relationships:
        # 只展示关键关系（好感极高或极低的），避免上下文过长
        notable_rels = [r for r in relationships if r["affinity"] >= 75 or r["affinity"] <= 30]
        if notable_rels:
            snapshot += f"\n### 家庭关系（notable）\n"
            for r in notable_rels[:8]:  # 最多展示8条
                aff_desc = "亲密" if r["affinity"] >= 75 else "紧张"
                snapshot += f"- {r['person_a']} ↔ {r['person_b']}：{r['relation_type']}，{aff_desc}（{r['affinity']}）\n"

    # 奴仆
    if servants:
        snapshot += f"\n### 奴仆（共{len(servants)}人）\n"
        for s in servants:
            # P4-A fix4: 防空处理 master_name
            master_tag = f"[{s.master_name}]" if s.master_name else ""
            # R8-fix#18: 加入性格和能力，帮助AI写出有深度的奴仆叙事
            personality_tag = f"，性格:{s.personality}" if s.personality else ""
            ability_tag = f"，特长:{s.ability}" if s.ability else ""
            snapshot += f"- {master_tag}[{s.role}]{s.name}（{s.sex}），{s.age}岁，忠诚{s.loyalty}，外貌{s.appearance}，慎密{s.discretion}{personality_tag}{ability_tag}\n"

    # 产业
    if properties:
        snapshot += f"\n### 产业\n"
        for prop in properties:
            snapshot += f"- {prop.name}（{prop.type}）：月入{prop.monthly_income:.0f}两\n"

    return snapshot


def format_turn_result(result) -> str:
    """将 TurnResult 格式化为文本（供 AI 参考）"""
    lines = []
    
    stat_names = {
        "appearance": "外貌", "intelligence": "智慧", "leadership": "统率",
        "martial": "武力", "worldliness": "世故", "health": "健康"
    }
    
    if result.stat_changes:
        changes_str = ", ".join(
            f"{stat_names.get(k, k)} {'+'if v>0 else ''}{v}" 
            for k, v in result.stat_changes.items() if v != 0
        )
        if changes_str:
            lines.append(f"属性变化：{changes_str}")
    
    if result.silver_change != 0:
        lines.append(f"银两变化：{'+'if result.silver_change>0 else ''}{result.silver_change:.0f}两")
    
    if result.reputation_change:
        lines.append(f"名声变化：{'+'if result.reputation_change>0 else ''}{result.reputation_change}")
    
    if result.power_change:
        lines.append(f"权势变化：{'+'if result.power_change>0 else ''}{result.power_change}")
    
    if result.stability_change:
        lines.append(f"后宅稳定度变化：{'+'if result.stability_change>0 else ''}{result.stability_change}")
    
    # P5-6: 夫侍好感度变化
    if result.affection_changes:
        aff_str = ", ".join(
            f"{name} {'+'if delta>0 else ''}{delta}"
            for name, delta in result.affection_changes.items() if delta != 0
        )
        if aff_str:
            lines.append(f"夫侍好感变化：{aff_str}")
    
    if result.birth_event:
        lines.append(f"生育事件：{result.birth_event.get('father_name', '未知')}即将临盆")
    
    if result.is_new_year:
        lines.append("⏰ 新年到来，所有角色年龄+1")
    
    return "\n".join(lines) if lines else "无显著数值变化"


def retrieve_relevant_events(db: GameDB, player_choice: str, max_count: int = 8) -> str:
    """从事件日志中检索相关历史"""
    # 获取最近3回合的事件
    recent = db.get_recent_events(last_n_turns=3)
    
    # 按选择关键词搜索
    keywords = [w for w in player_choice if len(w) > 1]
    keyword_events = []
    for kw in keywords[:3]:
        found = db.search_events(kw, limit=2)
        keyword_events.extend(found)
    
    # 合并去重
    seen_ids = set()
    all_events = []
    for evt in recent + keyword_events:
        if evt.id not in seen_ids:
            seen_ids.add(evt.id)
            all_events.append(evt)
    
    # 截断
    selected = all_events[:max_count]
    
    if not selected:
        return "（暂无历史事件记录）"
    
    lines = []
    for evt in selected:
        lines.append(f"- 第{evt.turn}回合·{evt.season}（{evt.event_type}）：{evt.title}——{evt.description}")
    
    return "\n".join(lines)


def select_npcs_for_update(db: GameDB, max_count: int = 3) -> str:
    """选择需要推进故事线的 NPC"""
    current_turn = db.get_current_turn()
    npcs = db.get_npcs(alive=True)
    
    # ═══ P0-B fix#3: 过滤掉已是配偶的 NPC（避免状态分裂）═══
    spouse_names = {s.name for s in db.get_spouses(alive=False)}
    npcs = [n for n in npcs if n.name not in spouse_names]
    
    if not npcs:
        return "（暂无需要推进的NPC）"
    
    # 按"沉寂时间"排序，优先推进长期未出场的
    scored = []
    for npc in npcs:
        dormant = current_turn - (npc.last_active_turn or 0)
        importance = abs(npc.affinity - 50)  # 关系越极端越重要
        score = dormant * 2 + importance
        scored.append((score, npc))
    
    scored.sort(key=lambda x: x[0], reverse=True)
    selected = [npc for _, npc in scored[:max_count]]
    
    lines = []
    for npc in selected:
        # fix#10: 根据好感等级提示适当行为
        aff = npc.affinity
        if aff < 45:
            aff_hint = "冷淡，不会主动帮忙"
        elif aff < 56:
            aff_hint = "一般，仅礼貌互动"
        elif aff < 70:
            aff_hint = "友善，愿提供方便"
        elif aff < 80:
            aff_hint = "深交，愿实质帮助"
        else:
            aff_hint = "莫逆，可托付重事"
        lines.append(
            f"- {npc.name}（{npc.sex}，{npc.age}岁，{npc.role}）：与主角关系={npc.relation_to_protagonist}，"
            f"好感{aff}（{aff_hint}），{npc.personality}。"
            f"近况：{npc.notes or '无特别记录'}"
        )
    
    return "\n".join(lines)


def get_active_plotlines_text(db: GameDB) -> str:
    """获取活跃剧情线（含触发提示和超期警告）"""
    plotlines = db.get_active_plotlines()
    if not plotlines:
        return "（暂无进行中的剧情线）"
    
    current_turn = db.get_current_turn()
    lines = []
    for pl in plotlines:
        # 基本信息
        chars = ""
        if pl.involved_characters and pl.involved_characters != "[]":
            chars = f"，相关人物：{pl.involved_characters}"
        age = current_turn - pl.started_turn
        line = f"- 【{pl.title}】{pl.description}（始于第{pl.started_turn}回合，已持续{age}回合，优先级{pl.priority}{chars}）"
        
        # 触发提示：next_trigger_turn 到期
        if pl.next_trigger_turn > 0 and current_turn >= pl.next_trigger_turn:
            line += f" ⚡ 建议本回合重点推进此剧情线"
        
        # fix#16.2: 分级超期警告
        if age >= 6:
            line += (f"\n  ⚠⚠ 超期警告：已持续{age}回合，严重超期！"
                     f"你【必须】在本回合 plotline_updates 中 resolve 此剧情线。"
                     f"如果事态仍在发展，请 resolve 旧线并 new 1-2条更聚焦的新线")
        elif age >= 4:
            line += (f"\n  ⚠ 临期提醒：已持续{age}回合，接近生命周期上限（6回合）。"
                     f"请尽快推向收束，或在下1-2回合内 resolve")
        
        # 备注
        if pl.notes:
            line += f"\n  └ 备注：{pl.notes}"
        
        lines.append(line)
    
    return "\n".join(lines)




def _build_relationship_event_hints(db: GameDB) -> str:
    """
    分析当前家庭关系数据，生成事件提示供 AI 在叙事中自然体现。
    
    只在关系状态"值得叙述"时才生成提示，避免每回合都注入无关信息。
    """
    hints = []
    relationships = db.get_all_family_relationships()
    if not relationships:
        return ""
    
    spouses = db.get_spouses(alive=True)
    children = db.get_children(alive=True)
    spouse_names = {s.name for s in spouses}
    child_names = {c.name for c in children if c.name != "待取名"}
    
    for rel in relationships:
        pa, pb = rel["person_a"], rel["person_b"]
        aff = rel["affinity"]
        rtype = rel["relation_type"]
        
        # ── 夫侍间关系 ──
        if pa in spouse_names and pb in spouse_names:
            if aff <= 15:
                hints.append(f"⚠ {pa}与{pb}关系极度恶劣（好感{aff}），可能爆发激烈冲突、互相中伤或暗害。")
            elif aff <= 25:
                hints.append(f"⚠ {pa}与{pb}关系紧张（好感{aff}），暗中较劲、冷嘲热讽，可能影响后宅安宁。")
            elif aff >= 90:
                hints.append(f"💕 {pa}与{pb}情同姊妹（好感{aff}），可能联手行事、相互扶持。")
            elif aff >= 80:
                hints.append(f"💕 {pa}与{pb}关系融洽（好感{aff}），可在叙事中体现互帮互助。")
        
        # ── 养父子嗣关系 ──
        elif "养父" in rtype:
            if aff >= 80:
                hints.append(f"💕 {pa}与养父{pb}感情深厚（好感{aff}），视如亲生。")
            elif aff <= 30:
                hints.append(f"⚠ {pa}与养父{pb}关系疏远（好感{aff}），养子男可能感到被冷落或歧视。")
        
        # ── 姊妹兄弟关系 ──
        elif "姊妹" in rtype or "兄弟" in rtype or "姊弟" in rtype:
            if aff >= 85:
                hints.append(f"💕 {pa}与{pb}手足情深（好感{aff}），可能互相照应。")
            elif aff <= 20:
                hints.append(f"⚠ {pa}与{pb}姊妹阋墙（好感{aff}），可能争宠或争继承权。")
    
    # 限制最多6条提示，避免上下文过长
    if len(hints) > 6:
        # 按严重程度排序（⚠在前）
        hints.sort(key=lambda x: (0 if "⚠" in x else 1))
        hints = hints[:6]
    
    return "\n".join(hints) if hints else ""




def _build_harem_management_hints(db: GameDB) -> str:
    """
    P5-6: 分析后宅状态，生成精细管理提示供 AI 在叙事和选项中体现。
    
    只在有夫侍且状态值得关注时才生成提示，避免单身主角或独夫场景下的冗余信息。
    """
    spouses = db.get_spouses(alive=True)
    if not spouses:
        return ""
    
    hints = []
    current_turn = db.get_current_turn()
    household = db.get_household()
    
    # ── 多夫侍时的恩宠分配提示 ──
    if len(spouses) > 1:
        # 按恩宠状态分类
        favored = [s for s in spouses if s.favor_status == "受宠"]
        neglected = [s for s in spouses if s.favor_status == "冷落"]
        
        if neglected:
            names = "、".join(s.name for s in neglected)
            hints.append(f"⚠ 后宅恩宠不均：{names}处于冷落状态。建议在选项中安排恩宠/赏赐/陪伴来安抚。")
        
        if len(favored) > 0 and len(neglected) > 0:
            fav_names = "、".join(s.name for s in favored)
            hints.append(f"💡 {fav_names}近期受宠，其他夫侍可能心生嫉妒。考虑在叙事或家族小事件中体现争宠氛围。")
        
        # 提示AI在选项中加入后宅选择（带子选项）
        spouse_names = "、".join(s.name for s in spouses)
        if current_turn % 3 == 0 or any(s.affection < 50 for s in spouses):
            hints.append(
                f"💡 建议在本回合选项中加入一个后宅恩宠选项（category: \"陪伴夫侍\"），"
                f"并用 sub_options 列出恩宠倾向子选项。当前夫侍：{spouse_names}。"
                f"子选项应包含：专宠每位夫侍各一项 + 雨露均沾 + 自行安排。"
            )
    
    # ── 单夫侍场景下的陪伴提示 ──
    elif len(spouses) == 1:
        s = spouses[0]
        turns_since = current_turn - s.last_visited_turn if s.last_visited_turn > 0 else current_turn - s.joined_turn
        if turns_since >= 4:
            hints.append(f"⚠ 正夫{s.name}已有多季未得妻主陪伴（{turns_since}回合），可能心生幽怨。可在叙事中体现并在选项中提供陪伴选择。")
        if s.affection < 50:
            hints.append(f"⚠ 正夫{s.name}好感偏低（{s.affection}），叙事中应体现情感疏远，可在选项中安排挽回机会。")
    
    # ── 黑化预警 ──
    high_blk = [s for s in spouses if s.blackening >= 30]
    if high_blk:
        for s in high_blk:
            if s.blackening >= 60:
                hints.append(f"🔴 {s.name}黑化值极高（{s.blackening}），可能策划严重报复行动（下毒、陷害、造谣等），应在叙事中埋伏笔或爆发事件。")
            elif s.blackening >= 40:
                hints.append(f"🟡 {s.name}黑化值偏高（{s.blackening}），暗中可能有小动作（挑拨、冷嘲），可在家族小事件中体现。")
    
    # ── 稳定度预警 ──
    if household.stability < 60:
        hints.append(f"⚠ 后宅稳定度偏低（{household.stability}），宅斗风险上升。选项中应包含整顿/调解选择，category 用\"整顿后宅\"或\"管教后宅\"。")
    elif household.stability < 40:
        hints.append(f"🔴 后宅稳定度危险（{household.stability}），必须在选项中提供后宅危机处理选择！")
    
    # ── 怀孕中的夫侍需要特别关照 ──
    pregnant = [s for s in spouses if s.is_pregnant]
    if pregnant:
        for s in pregnant:
            hints.append(f"🤰 {s.name}怀孕中（{s.pregnancy_months}月），叙事中应体现安胎/照料情节。若有宅斗，孕中夫侍更脆弱。")
    
    # 限制提示数量
    if len(hints) > 5:
        hints.sort(key=lambda x: (0 if "🔴" in x else 1 if "⚠" in x else 2))
        hints = hints[:5]
    
    return "\n".join(hints) if hints else ""


