"""
序列化器 — 将数据库 dataclass 转为前端 JSON

从 terminal_renderer.py 提取数据逻辑，输出纯数据（dict），
前端自行决定如何展示。
"""

import json
from dataclasses import asdict
from engine.database import GameDB


# ── 属性分档描述（与 terminal_renderer 同步） ──

_ATTR_DEFAULT_DESCS = {
    "appearance": [(95, "倾国之姿"), (80, "容貌出众"), (60, "清秀端庄"), (40, "容貌平平"), (20, "相貌普通"), (0, "面容丑陋")],
    "intelligence": [(95, "经天纬地之才"), (80, "才思敏捷"), (60, "心思敏捷"), (40, "资质中等"), (20, "学业迟钝"), (0, "愚钝不堪")],
    "leadership": [(95, "雄才伟略"), (80, "统御有方"), (60, "初具领导风范"), (40, "统率一般"), (20, "尚未展露才能"), (0, "毫无统率之能")],
    "martial": [(95, "武艺超群"), (80, "武艺精湛"), (60, "身体强健"), (40, "体格尚可"), (20, "体格纤弱"), (0, "体弱多病")],
    "worldliness": [(95, "洞察秋毫"), (80, "老成持重"), (60, "通晓人情"), (40, "尚知进退"), (20, "涉世未深"), (0, "懵懂无知")],
    "reputation": [(95, "名满天下"), (80, "声名远播"), (60, "小有名气"), (40, "籍籍无名"), (20, "名声不佳"), (0, "声名狼藉")],
    "power": [(95, "权倾朝野"), (80, "位高权重"), (60, "渐有势力"), (40, "小有根基"), (20, "人微言轻"), (0, "微末之身")],
}


def _get_default_desc(attr_key: str, value: int) -> str:
    for threshold, desc in _ATTR_DEFAULT_DESCS.get(attr_key, []):
        if value >= threshold:
            return desc
    return ""


def _format_year(year: int) -> str:
    """将年份数字转为古风中文：1→元年，2→二年，11→十一年"""
    if year == 1:
        return "元年"
    _D = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九"]
    if year < 10:
        return f"{_D[year]}年"
    if year == 10:
        return "十年"
    if year < 100:
        tens, ones = divmod(year, 10)
        s = f"{_D[tens]}十" if tens > 1 else "十"
        if ones:
            s += _D[ones]
        return s + "年"
    if year == 100:
        return "一百年"
    return f"{year}年"


# ═══════════════════════════════════════════
# 游戏元数据
# ═══════════════════════════════════════════

def serialize_game_meta(db: GameDB) -> dict:
    meta = db.get_game_meta()
    return {
        "current_turn": meta.current_turn,
        "current_season": meta.current_season,
        "current_year": meta.current_year,
        "current_year_display": _format_year(meta.current_year),
        "era_name": meta.era_name,
        "dynasty_name": meta.dynasty_name,
        "options_context": meta.options_context,
        "title": f"{meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}·{meta.current_season}",
    }


# ═══════════════════════════════════════════
# 王朝概况
# ═══════════════════════════════════════════

def serialize_dynasty(db: GameDB) -> dict:
    d = db.get_dynasty()
    return {
        "court_status": d.court_status,
        "economy_status": d.economy_status,
        "military_status": d.military_status,
        "culture_status": d.culture_status,
        "emperor": {
            "name": d.emperor_name,
            "age": d.emperor_age,
            "ability": d.emperor_ability,
            "ability_score": d.emperor_ability_score,
            "personality": d.emperor_personality,
            "health": d.emperor_health,
            "status": d.emperor_status,
        },
        "empress": {
            "name": d.empress_name,
            "age": d.empress_age,
            "ability": d.empress_ability,
            "personality": d.empress_personality,
            "health": d.empress_health,
            "family": d.empress_family,
            "status": d.empress_status,
        },
        "dowager_info": d.dowager_info,
        "dowager_status": d.dowager_status,
        "dowagers": _parse_dowagers(d.dowager_info, d.dowager_status),
        "heirs_info": d.heirs_info,
        "heirs_status": d.heirs_status,
    }


def _parse_dowagers(dowager_info: str, dowager_status: str) -> list:
    """
    将太后信息字符串拆分为独立人物列表，提取结构化字段。
    
    输入可能格式：
      "太后：周氏 (62岁) | 能力:55 | 健康:58；太皇太后：已逝"
      "太后：已逝；太皇太后：已逝"
      "太后：周氏 (82岁)| 泼辣沉稳 | 能力:55 | 健康:58 | 母家:河南周氏"
    
    输出结构化字段（与 empress 一致）：
      name, age, personality, ability, health, family, status
    """
    import re
    if not dowager_info:
        return []
    
    # 解析 dowager_status 中的个人近况
    status_map = {}
    if dowager_status:
        for part in _split_semicolons(dowager_status):
            part = part.strip()
            if not part:
                continue
            if '：' in part:
                key, val = part.split('：', 1)
                status_map[key.strip()] = val.strip()
            elif ':' in part:
                key, val = part.split(':', 1)
                status_map[key.strip()] = val.strip()
    
    # 按分号拆分人物
    parts = _split_semicolons(dowager_info)
    result = []
    
    for part in parts:
        part = part.strip()
        if not part:
            continue
        
        # 识别称号
        title = "太后"
        if "太皇太后" in part:
            title = "太皇太后"
        elif "太仪" in part:
            title = "太仪"
        
        # 跳过"无"条目（如 "太后：无"），但保留"已逝"条目
        content_after_title = re.sub(r'^(太皇太后|太后|太仪)\s*[：:]\s*', '', part).strip()
        if content_after_title in ('无', '—', '-', ''):
            continue
        
        # 标记"已逝"（不跳过，前端可渲染为灰色）
        is_deceased = bool(re.search(r'已逝|已故|薨', part))
        
        # 提取姓氏（停在逗号/管道符/括号等分隔符处）
        surname_match = re.search(r'[：:]\s*([^\s，,|（(：:]+氏)', part)
        surname = surname_match.group(1) if surname_match else None
        
        # 提取年龄
        age_match = re.search(r'(\d+)\s*岁', part)
        age = int(age_match.group(1)) if age_match else None
        
        # 拆分字段：优先用 | 分隔，若只得到一个段则尝试中/英文逗号
        content = re.sub(r'^(太皇太后|太后|太仪)\s*[：:]\s*', '', part).strip()
        segments = [s.strip() for s in content.split('|') if s.strip()]
        if len(segments) <= 1 and ('，' in content or ',' in content):
            segments = [s.strip() for s in re.split(r'[，,]', content) if s.strip()]
        
        # 从字段中提取结构化数据
        ability = None
        health = None
        family = None
        personality_parts = []
        
        for seg in segments:
            seg = seg.strip()
            # 跳过姓名+年龄部分（段首匹配，避免误跳含姓氏的母家字段）
            if surname and seg.startswith(surname):
                continue
            # 能力
            ability_m = re.match(r'能力\s*[：:]\s*(\d+)', seg)
            if ability_m:
                ability = int(ability_m.group(1))
                continue
            # 健康
            health_m = re.match(r'健康\s*[：:]\s*(\d+)', seg)
            if health_m:
                health = int(health_m.group(1))
                continue
            # 母家/出身
            family_m = re.match(r'(?:母家|出身)\s*[：:]\s*(.+)', seg)
            if family_m:
                family = family_m.group(1).strip()
                continue
            # 剩余视为性格描述
            if seg and not re.match(r'\d+岁', seg):
                personality_parts.append(seg)
        
        personality = '、'.join(personality_parts) if personality_parts else None
        
        # 查找对应的近况
        status_text = ""
        if surname:
            bare_surname = surname.replace("氏", "")
            for key, val in status_map.items():
                if bare_surname in key or surname in key:
                    status_text = val
                    break
        if not status_text and title in status_map:
            status_text = status_map[title]
        
        result.append({
            "title": title,
            "name": surname,
            "age": age,
            "personality": personality,
            "ability": ability,
            "health": health,
            "family": family,
            "info": part,       # 保留原始文本作为后备
            "status": status_text,
            "is_deceased": is_deceased,
        })
    
    # 如果无法拆分，作为单个条目（但跳过纯"无"值）
    if not result and dowager_info.strip():
        # P2-fix: 兜底也检查"无"变体，避免创建空壳条目
        cleaned_all = re.sub(r'^(太皇太后|太后|太仪)\s*[：:]\s*', '', dowager_info.strip()).strip()
        if cleaned_all in ('无', '—', '-', ''):
            return []
        # 尝试从原始文本提取基本信息
        surname_match = re.search(r'(\S+氏)', dowager_info)
        age_match = re.search(r'(\d+)\s*岁', dowager_info)
        result.append({
            "title": "太后",
            "name": surname_match.group(1) if surname_match else None,
            "age": int(age_match.group(1)) if age_match else None,
            "personality": None,
            "ability": None,
            "health": None,
            "family": None,
            "info": dowager_info.strip(),
            "status": dowager_status or "",
            "is_deceased": bool(re.search(r'已逝|已故|薨', dowager_info)),
        })
    
    return result


def _split_semicolons(text: str) -> list:
    """按中英文分号拆分，兼容各种格式"""
    import re
    # 先按中文分号拆，再按英文分号拆
    parts = re.split(r'[;；]', text)
    return [p.strip() for p in parts if p.strip()]


# ═══════════════════════════════════════════
# 主角面板
# ═══════════════════════════════════════════

def serialize_protagonist(db: GameDB) -> dict:
    p = db.get_protagonist()

    def _attr(key, value, desc_field_value):
        desc = desc_field_value if desc_field_value else _get_default_desc(key, value)
        return {"value": value, "desc": desc}

    # 收入明细
    income_items = []
    try:
        from engine.turn_processor import get_salary
        salary = get_salary(p.career_rank)
        if salary > 0:
            income_items.append({"label": "俸禄", "amount": round(salary, 1)})
    except Exception:
        pass
    try:
        for prop in db.get_properties():
            if prop.monthly_income > 0:
                income_items.append({"label": prop.name, "amount": round(prop.monthly_income, 1)})
    except Exception:
        pass

    # 支出明细
    expense_items = []
    try:
        items = db.get_expense_items()
        for item in items:
            if item.amount > 0:
                expense_items.append({
                    "label": item.label,
                    "amount": round(item.amount, 1),
                    "category": item.category,
                })
    except Exception:
        pass

    return {
        "name": p.name,
        "generation": p.generation,
        "age": p.age,
        "sex": p.sex,
        "origin": p.origin,
        "origin_level": p.origin_level,
        "health": p.health,
        "is_alive": p.is_alive,
        "career_path": p.career_path,
        "career_rank": p.career_rank,
        "silver": p.silver,
        "monthly_income": round(sum(i["amount"] for i in income_items), 1) if income_items else p.monthly_income,
        "monthly_expense": round(sum(i["amount"] for i in expense_items), 1) if expense_items else p.monthly_expense,
        "income_items": income_items,
        "expense_items": expense_items,
        "traits": [p.trait_1, p.trait_2],
        "attributes": {
            "appearance": _attr("appearance", p.appearance, p.appearance_desc),
            "intelligence": _attr("intelligence", p.intelligence, p.intelligence_desc),
            "leadership": _attr("leadership", p.leadership, p.leadership_desc),
            "martial": _attr("martial", p.martial, p.martial_desc),
            "worldliness": _attr("worldliness", p.worldliness, p.worldliness_desc),
            "reputation": _attr("reputation", p.reputation, p.reputation_desc),
            "power": _attr("power", p.power, p.power_desc),
        },
        "father": {
            "name": p.father_name,
            "alive": p.father_alive,
            "age": p.father_age,
            "health": p.father_health,
        } if p.father_name else None,
        "heir_designated_id": p.heir_designated_id,
    }


# ═══════════════════════════════════════════
# 家族 / 后宅
# ═══════════════════════════════════════════

def serialize_family(db: GameDB) -> dict:
    spouses = db.get_spouses(alive=True)
    all_family_members = db.get_all_spouse_family_members()
    children = db.get_children(alive=True)
    servants = db.get_servants(alive=True)
    household = db.get_household()
    properties = db.get_properties()
    protagonist = db.get_protagonist()

    return {
        "family_name": protagonist.name.split('·')[0] if '·' in protagonist.name else (protagonist.name[0] + '氏' if protagonist.name else '—'),
        "generation": protagonist.generation,
        "household": {
            "stability": household.stability,
            "heir_status": household.heir_status,
            "generation_chars": household.generation_chars,
            "family_summary": household.family_summary,
        },
        "spouses": [_serialize_spouse(s, all_family_members.get(s.id, [])) for s in spouses],
        "children": [_serialize_child(c) for c in children],
        "servants": [_serialize_servant(s) for s in servants],
        "properties": [_serialize_property(p) for p in properties],
    }


def _serialize_spouse(s, family_members=None) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "age": s.age,
        "rank": s.rank,
        "rank_level": s.rank_level,
        "origin": s.origin,
        "origin_level": s.origin_level,
        "ability": s.ability,
        "ability_desc": s.ability_desc,
        "appearance": s.appearance,
        "personality": s.personality,
        "health": s.health,
        "affection": s.affection,
        "blackening": s.blackening,
        "family_info": s.family_info,
        "family_career": s.family_career,
        "family_wealth": s.family_wealth,
        "is_pregnant": s.is_pregnant,
        "pregnancy_months": s.pregnancy_months,
        "favor_status": s.favor_status,
        "family_members": [
            {
                "name": m.name,
                "relation": m.relation,
                "sex": m.sex,
                "role": m.role,
                "status": m.status,
                "age": m.age,
            }
            for m in (family_members or [])
        ],
    }


def _serialize_child(c) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "sex": c.sex,
        "age": c.age,
        "father_name": c.father_name,
        "is_legitimate": c.is_legitimate,
        "health": c.health,
        "appearance": c.appearance,
        "intelligence": c.intelligence,
        "leadership": c.leadership,
        "martial": c.martial,
        "worldliness": c.worldliness,
        "trait": c.trait,
        "trait_2": c.trait_2,
        "is_heir": c.is_heir,
        "career_path": c.career_path,
        "career_rank": c.career_rank,
        "growth_stage": c.growth_stage,
        "education_type": c.education_type,
        "current_status": c.current_status,
        "is_married": c.is_married,
    }


def _serialize_servant(s) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "sex": s.sex,
        "role": s.role,
        "age": s.age,
        "master_name": s.master_name,
        "ability": s.ability,
        "personality": s.personality,
        "loyalty": s.loyalty,
        "discretion": s.discretion,
        "health": s.health,
        "monthly_cost": s.monthly_cost,
    }


def _serialize_property(p) -> dict:
    return {
        "id": p.id,
        "type": p.type,
        "name": p.name,
        "location": p.location,
        "monthly_income": p.monthly_income,
        "status": p.status,
        "notes": p.notes,
    }


# ═══════════════════════════════════════════
# NPC / 关系网
# ═══════════════════════════════════════════

def serialize_npcs(db: GameDB) -> list:
    npcs = db.get_npcs(alive=True)
    # ═══ P0-B fix#4: 过滤掉已是配偶的 NPC ═══
    spouse_names = {s.name for s in db.get_spouses(alive=False)}
    return [
        {
            "id": n.id,
            "name": n.name,
            "sex": n.sex,
            "age": n.age,
            "role": n.role,
            "position": n.position,
            "relation_to_protagonist": n.relation_to_protagonist,
            "affinity": n.affinity,
            "personality": n.personality,
            "ability": n.ability,
            "health": n.health,
        }
        for n in npcs
        if n.name not in spouse_names
    ]


def serialize_relationships(db: GameDB) -> list:
    protag = db.get_protagonist()
    rels = db.get_relationships(protag.name)
    return [
        {
            "person_a": r["person_a"],
            "person_b": r["person_b"],
            "relation_type": r["relation_type"],
            "affinity": r["affinity"],
        }
        for r in rels
    ]


# ═══════════════════════════════════════════
# 剧情线
# ═══════════════════════════════════════════

def serialize_plotlines(db: GameDB) -> list:
    plotlines = db.get_active_plotlines()
    return [
        {
            "id": p.id,
            "title": p.title,
            "description": p.description,
            "status": p.status,
            "priority": p.priority,
        }
        for p in plotlines
    ]


# ═══════════════════════════════════════════
# 选项
# ═══════════════════════════════════════════

def serialize_options(db: GameDB) -> dict:
    meta = db.get_game_meta()
    options = db.get_turn_options(meta.current_turn)
    
    def _clean_desc(desc: str) -> str:
        """Remove system-internal hints from option descriptions"""
        if not desc:
            return ""
        import re
        # Remove text like "（系统自动生成候选人子选项，此处不要写具体姓名！）"
        desc = re.sub(r'[（(]系统[^）)]*[）)]', '', desc)
        return desc.strip()
    
    return {
        "options_context": meta.options_context,
        "options": [
            {
                "label": opt.get("label", "?"),
                "title": opt.get("title", ""),
                "description": _clean_desc(opt.get("description", "")),
                "risk": opt.get("risk", ""),
                "reward": opt.get("reward", ""),
                "is_sub_option": opt.get("is_sub_option", False) or "-" in str(opt.get("label", "")),
                "parent_label": opt.get("parent_label", ""),
            }
            for opt in options
        ],
    }


# ═══════════════════════════════════════════
# 族谱
# ═══════════════════════════════════════════

def serialize_family_tree(db: GameDB) -> list:
    members = db.get_family_tree_all()
    return [
        {
            "id": m.id,
            "name": m.name,
            "sex": m.sex,
            "generation": m.generation,
            "birth_year": m.birth_year,
            "death_year": m.death_year,
            "father_tree_id": m.father_tree_id,
            "mother_tree_id": m.mother_tree_id,
            "spouse_tree_ids": json.loads(m.spouse_tree_ids) if m.spouse_tree_ids else [],
            "is_protagonist": m.is_protagonist,
            "protagonist_gen": m.protagonist_gen,
            "career_peak": m.career_peak,
            "cause_of_death": m.cause_of_death,
            "trait": m.trait,
            "origin": m.origin,
        }
        for m in members
    ]


# ═══════════════════════════════════════════
# 历代家主
# ═══════════════════════════════════════════

def serialize_generation_history(db: GameDB) -> list:
    archives = db.get_all_generation_archives()
    return [
        {
            "generation": a.generation,
            "protagonist_name": a.protagonist_name,
            "reign_start_year": a.reign_start_year,
            "reign_end_year": a.reign_end_year,
            "career_peak": a.career_peak,
            "peak_silver": a.peak_silver,
            "peak_power": a.peak_power,
            "peak_reputation": a.peak_reputation,
            "family_size": a.family_size,
            "key_events": json.loads(a.key_events) if a.key_events else [],
            "heir_name": a.heir_name,
            "cause_of_end": a.cause_of_end,
        }
        for a in archives
    ]


# ═══════════════════════════════════════════
# 王朝事件年表
# ═══════════════════════════════════════════

def serialize_dynasty_events(db: GameDB) -> list:
    events = db.get_dynasty_events(limit=50)
    return [
        {
            "turn": e.get("turn", 0),
            "event_type": e.get("event_type", ""),
            "severity": e.get("severity", ""),
            "title": e.get("title", ""),
            "description": e.get("description", ""),
        }
        for e in events
    ]


# ═══════════════════════════════════════════
# 回合结果序列化（turn_result + narrative）
# ═══════════════════════════════════════════

def _safe_dynasty_events(events: list) -> list:
    """将 DynastyEvent dataclass 列表安全转为 JSON-serializable 的 dict 列表"""
    from dataclasses import asdict
    result = []
    for evt in events:
        if isinstance(evt, dict):
            result.append(evt)
        elif hasattr(evt, '__dataclass_fields__'):
            result.append(asdict(evt))
        else:
            # fallback: 尝试 __dict__
            try:
                result.append(vars(evt))
            except Exception:
                result.append({"title": str(evt)})
    return result


def serialize_turn_result(turn_result, narrative: dict) -> dict:
    """将 TurnResult + narrative dict → 前端 JSON"""

    # 防御：narrative 可能为 str（AI 返回原始文本而非 JSON）
    if not isinstance(narrative, dict):
        narrative = {}

    # 属性变化
    # 注意：attr_change_reasons[stat] 是字符串（如"闭门苦读"），不是 dict
    stat_changes = {}
    change_reasons = getattr(turn_result, 'attr_change_reasons', {})
    for key, delta in getattr(turn_result, 'stat_changes', {}).items():
        reason_val = change_reasons.get(key, "")
        # reason_val 可能是 str 或 dict，统一处理
        if isinstance(reason_val, dict):
            reason_text = reason_val.get("reason", "")
        else:
            reason_text = str(reason_val) if reason_val else ""
        stat_changes[key] = {
            "delta": delta,
            "reason": reason_text,
        }

    # 收支明细
    quarterly = getattr(turn_result, 'quarterly_breakdown', {})

    return {
        # 叙事部分（从 AI 生成的 narrative dict）
        "narrative": {
            "national_events": narrative.get("national_events", []),
            "family_events": narrative.get("family_events", []),
            "npc_updates": narrative.get("npc_updates", []),
            "options_context": narrative.get("options_context", ""),
        },
        # NPC 自主行为叙事
        "npc_action_narrative": _safe_npc_action(turn_result),
        # 数值变化
        "stat_changes": stat_changes,
        "silver_change": turn_result.silver_change,
        "quarterly_breakdown": quarterly,
        "one_time_expenses": _safe_one_time_expenses(turn_result),
        # 后宅变化
        "stability_change": turn_result.stability_change,
        "affection_changes": turn_result.affection_changes,
        "favor_changes": _safe_favor_changes(turn_result),
        # 事件
        "birth_event": turn_result.birth_event if turn_result.birth_event else None,
        "career_change": turn_result.career_change if turn_result.career_change else None,
        "dynasty_events": _safe_dynasty_events(getattr(turn_result, 'dynasty_events', [])),
        "succession_trigger": turn_result.succession_trigger,
        # 推演
        "reasoning_results": getattr(turn_result, 'reasoning_results', []),
        "plotline_messages": getattr(turn_result, 'plotline_messages', []),
        # 季度预估
        "quarterly_forecast": getattr(turn_result, 'quarterly_forecast', {}),
        # 系统消息
        "messages": turn_result.messages,
    }


def _safe_npc_action(turn_result) -> dict | None:
    """安全提取 NPC 行为叙事"""
    nar = getattr(turn_result, 'npc_action_narrative', {})
    if not nar:
        return None
    if isinstance(nar, str):
        return None
    return {
        "npc_actions": nar.get("npc_actions", []) if isinstance(nar, dict) else [],
    }


def _safe_one_time_expenses(turn_result) -> list:
    """安全提取一次性支出"""
    items = getattr(turn_result, 'one_time_expenses', [])
    result = []
    for e in items:
        try:
            if isinstance(e, (list, tuple)) and len(e) >= 2:
                result.append({
                    "label": str(e[0]),
                    "amount": float(e[1]),
                    "reason": str(e[2]) if len(e) > 2 else "",
                })
            elif isinstance(e, dict):
                result.append({
                    "label": e.get("label", ""),
                    "amount": e.get("amount", 0),
                    "reason": e.get("reason", ""),
                })
        except (IndexError, TypeError, ValueError):
            continue
    return result


def _safe_favor_changes(turn_result) -> dict:
    """安全提取恩宠变化"""
    raw = getattr(turn_result, 'favor_changes', {})
    result = {}
    for name, v in raw.items():
        try:
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                result[name] = {"old": str(v[0]), "new": str(v[1])}
            elif isinstance(v, dict):
                result[name] = {"old": v.get("old", ""), "new": v.get("new", "")}
        except (IndexError, TypeError):
            continue
    return result


# ═══════════════════════════════════════════
# 完整状态快照（一次性获取所有面板数据）
# ═══════════════════════════════════════════

def serialize_full_state(db: GameDB) -> dict:
    """获取完整游戏状态快照，供前端初始化或刷新"""
    return {
        "meta": serialize_game_meta(db),
        "dynasty": serialize_dynasty(db),
        "protagonist": serialize_protagonist(db),
        "family": serialize_family(db),
        "npcs": serialize_npcs(db),
        "relationships": serialize_relationships(db),
        "plotlines": serialize_plotlines(db),
        "options": serialize_options(db),
        "family_tree": serialize_family_tree(db),
    }
