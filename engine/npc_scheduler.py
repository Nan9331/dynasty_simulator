"""
NPC 自主行为调度器 — Phase 3-B 核心模块

核心理念：NPC 不仅仅在主叙事中作为配角出现，
         它们有自己的生命周期和故事线。

每回合在主叙事生成之后，NPC调度器：
  1. 评分选出 2-3 个"本回合最应推进"的 NPC
  2. 构建专用 Prompt，让 AI 生成 NPC 自主行为
  3. 将行为结果写入数据库（好感变化、事件日志、新剧情线）
  4. 检查 NPC 行为对主角的间接影响

调度规则：
  - 距上次活跃越久 → 分越高（避免NPC"消失"）
  - 与主角关系越极端 → 分越高（爱恨推剧情）
  - 有活跃剧情线 → 额外加分
  - 太夫人/姐妹等传承衍生NPC → 额外加分（传承后需要交代）
  - 已在本回合主叙事中出现 → 跳过（避免重复）

成本控制：
  - NPC行为 Prompt ~2K tokens（比主叙事短）
  - 每回合最多选 3 个 NPC（通常2个）
  - 可通过 config.yaml 的 npc_action_enabled 开关控制
"""

import json
import random
from engine.database import GameDB


# ═══════════════════════════════════════════
# NPC 活跃度评分
# ═══════════════════════════════════════════

# 评分权重
NPC_SCORE_WEIGHTS = {
    "dormancy_per_turn": 3.0,       # 每沉寂1回合 +3 分
    "dormancy_cap": 30,             # 沉寂分上限（10回合就够了）
    "relation_extreme": 1.5,        # 关系极端度权重（|affinity-50|）
    "plotline_bonus": 15,           # 有活跃剧情线 +15
    "succession_npc_bonus": 10,     # 传承衍生NPC（太夫人/姐妹）+10
    "high_priority_npc_bonus": 8,   # 重要NPC（上官/师长/对手）+8
    "health_low_bonus": 5,          # 健康低的NPC +5（可能发生变故）
}

# 重要角色关键词（role 字段）
_IMPORTANT_ROLES = {"上官", "同僚", "师长", "对手", "盟友", "族长", "知府", "将军"}
_SUCCESSION_ROLES = {"太夫人", "正太夫人", "侧太夫人", "姊妹"}


def score_npc(npc, current_turn: int, active_plotline_chars: set[str]) -> float:
    """
    为单个 NPC 计算活跃度评分。
    
    Args:
        npc: NPC 数据对象
        current_turn: 当前回合
        active_plotline_chars: 活跃剧情线涉及的角色名集合
    
    Returns:
        评分（越高越应该推进）
    """
    w = NPC_SCORE_WEIGHTS
    score = 0.0
    
    # 1. 沉寂时间
    dormant_turns = current_turn - (npc.last_active_turn or 0)
    dormancy_score = min(w["dormancy_cap"], dormant_turns * w["dormancy_per_turn"])
    score += dormancy_score
    
    # 2. 关系极端度（好感偏离50越远越重要）
    relation_extreme = abs((npc.affinity or 50) - 50)
    score += relation_extreme * w["relation_extreme"]
    
    # 3. 剧情线加分
    if npc.name in active_plotline_chars:
        score += w["plotline_bonus"]
    
    # 4. 传承衍生NPC加分
    role = npc.role or ""
    if any(keyword in role for keyword in _SUCCESSION_ROLES):
        score += w["succession_npc_bonus"]
    
    # 5. 重要角色加分
    if any(keyword in role for keyword in _IMPORTANT_ROLES):
        score += w["high_priority_npc_bonus"]
    
    # 6. 健康低危加分
    if (npc.health or 80) < 30:
        score += w["health_low_bonus"]
    
    # 7. 微小随机扰动（避免同分NPC总是同序）
    score += random.uniform(0, 3)
    
    return score


def select_active_npcs(db: GameDB, max_count: int = 3,
                       exclude_names: set[str] = None) -> list[dict]:
    """
    选择本回合需要推进自主行为的 NPC。
    
    Args:
        db: 数据库
        max_count: 最多选几个
        exclude_names: 已在主叙事中出现的NPC名字（跳过）
    
    Returns:
        选中的 NPC 列表，每项包含 npc 对象和评分详情
    """
    current_turn = db.get_current_turn()
    npcs = db.get_npcs(alive=True)
    
    # ═══ P0-B fix#5: 过滤掉已是配偶的 NPC（避免状态分裂）═══
    spouse_names = {s.name for s in db.get_spouses(alive=False)}
    npcs = [n for n in npcs if n.name not in spouse_names]
    
    if not npcs:
        return []
    
    exclude = exclude_names or set()
    
    # 收集活跃剧情线涉及的角色
    plotlines = db.get_active_plotlines()
    plotline_chars = set()
    for pl in plotlines:
        chars = pl.involved_characters or ""
        if chars and chars != "[]":
            # 尝试解析 JSON 数组或逗号分隔
            try:
                char_list = json.loads(chars)
                if isinstance(char_list, list):
                    plotline_chars.update(str(c) for c in char_list)
            except (json.JSONDecodeError, TypeError):
                plotline_chars.update(c.strip() for c in chars.split("，"))
    
    # 评分
    scored = []
    for npc in npcs:
        # 跳过已在主叙事中出现的
        if npc.name in exclude:
            continue
        
        # 跳过刚活跃过的（同回合内）
        if (npc.last_active_turn or 0) >= current_turn:
            continue
        
        s = score_npc(npc, current_turn, plotline_chars)
        scored.append({
            "npc": npc,
            "score": s,
            "dormant_turns": current_turn - (npc.last_active_turn or 0),
            "in_plotline": npc.name in plotline_chars,
        })
    
    # 按评分降序
    scored.sort(key=lambda x: x["score"], reverse=True)
    
    # 选前 max_count 个，但评分太低的不选（< 5 分说明不需要推进）
    selected = [item for item in scored[:max_count] if item["score"] >= 5.0]
    
    return selected


# ═══════════════════════════════════════════
# NPC 行为结果处理
# ═══════════════════════════════════════════

def apply_npc_actions(db: GameDB, npc_actions: dict) -> list[str]:
    """
    将 AI 生成的 NPC 行为结果写入数据库。
    
    Args:
        npc_actions: AI 返回的 JSON dict，格式如下：
        {
            "npc_actions": [
                {
                    "npc_name": "张大人",
                    "action_summary": "一句话总结行为",
                    "action_narrative": "行为叙事（2-3句话）",
                    "attribute_changes": {"affinity": -5, "health": -2},
                    "impact_on_protagonist": "可能影响主角的...",
                    "new_plotline": {  // 可选
                        "title": "...",
                        "description": "...",
                        "priority": 5,
                        "involved_characters": "张大人、主角"
                    },
                    "mood": "concerned"  // 情绪标签（供叙事参考）
                }
            ]
        }
    
    Returns:
        处理日志消息列表
    """
    messages = []
    current_turn = db.get_current_turn()
    
    actions = npc_actions.get("npc_actions", [])
    if not actions:
        # 也尝试顶层列表
        if isinstance(npc_actions, list):
            actions = npc_actions
    
    if not actions or not isinstance(actions, list):
        return ["NPC行为数据为空"]
    
    existing_npcs = {n.name: n for n in db.get_npcs(alive=True)}
    
    for action in actions:
        if not isinstance(action, dict):
            continue
        
        npc_name = action.get("npc_name", "")
        if not npc_name or npc_name not in existing_npcs:
            continue
        
        npc = existing_npcs[npc_name]
        action_summary = action.get("action_summary", "")
        
        # ── 更新活跃时间 ──
        db.update_npc_activity(npc_name, current_turn)
        
        # ── 属性变化 ──
        attr_changes = action.get("attribute_changes", {})
        if isinstance(attr_changes, dict):
            update_kwargs = {}
            
            # 好感度变化
            aff_delta = attr_changes.get("affinity", 0)
            if aff_delta and isinstance(aff_delta, (int, float)):
                new_aff = max(0, min(100, (npc.affinity or 50) + int(aff_delta)))
                update_kwargs["affinity"] = new_aff
            
            # 健康变化
            hp_delta = attr_changes.get("health", 0)
            if hp_delta and isinstance(hp_delta, (int, float)):
                new_hp = max(0, min(100, (npc.health or 80) + int(hp_delta)))
                update_kwargs["health"] = new_hp
                
                # NPC 健康归零 → 标记死亡
                if new_hp <= 0:
                    update_kwargs["is_alive"] = False
                    update_kwargs["notes"] = (
                        (npc.notes or "") +
                        f" 第{current_turn}回合故去。{action_summary}"
                    )
                    messages.append(f"💀 {npc_name}不幸故去。{action_summary}")
            
            if update_kwargs:
                db.update_npc(npc.id, **update_kwargs)
        
        # ── 追加 notes（行为记录）──
        note_text = action_summary or action.get("action_narrative", "")
        if note_text:
            existing_notes = npc.notes or ""
            # 控制 notes 长度（保留最近的信息）
            if len(existing_notes) > 500:
                existing_notes = existing_notes[-300:]
            new_notes = f"{existing_notes} [{current_turn}回合]{note_text}"
            db.update_npc(npc.id, notes=new_notes)
        
        # ── 写入事件日志 ──
        narrative_text = action.get("action_narrative", action_summary)
        if narrative_text:
            db.insert_event(
                "npc_action",
                f"{npc_name}的动向",
                narrative_text,
                consequences=action.get("impact_on_protagonist", "")
            )
        
        # ── 新剧情线 ──
        new_plotline = action.get("new_plotline")
        if new_plotline and isinstance(new_plotline, dict):
            pl_title = new_plotline.get("title", "").strip()
            if pl_title:
                # 检查不重复
                existing_pl = db.get_plotline_by_title(pl_title)
                if not existing_pl:
                    involved = new_plotline.get("involved_characters", npc_name)
                    if isinstance(involved, list):
                        involved = "，".join(str(c) for c in involved)
                    priority = new_plotline.get("priority", 5)
                    if not isinstance(priority, int):
                        try:
                            priority = int(priority)
                        except (ValueError, TypeError):
                            priority = 5
                    
                    db.add_plotline({
                        "title": pl_title,
                        "description": new_plotline.get("description", ""),
                        "status": "active",
                        "involved_characters": involved,
                        "priority": min(10, max(1, priority)),
                        "next_trigger_turn": current_turn + random.randint(2, 5),
                    })
                    messages.append(f"📖 新剧情线：【{pl_title}】")
        
        messages.append(f"🎭 {npc_name}：{action_summary}")
    
    db.conn.commit()
    return messages


# ═══════════════════════════════════════════
# 复杂剧情推演触发条件
# ═══════════════════════════════════════════

def should_trigger_complex_reasoning(db: GameDB) -> tuple[bool, str]:
    """
    判断是否需要启动第三次 API 调用（复杂剧情推演）。
    
    使用 deepseek-reasoner（思考模式）处理，成本较高，
    所以只在真正需要时触发。
    
    Returns:
        (should_trigger, reason)
    """
    current_turn = db.get_current_turn()
    
    # 条件1: 高优先级剧情线到达触发回合
    plotlines = db.get_active_plotlines()
    for pl in plotlines:
        if pl.priority >= 8 and pl.next_trigger_turn > 0:
            if current_turn >= pl.next_trigger_turn:
                return True, f"高优剧情线【{pl.title}】到达触发点"
    
    # 条件2: 后宅稳定度极低（宅斗白热化）
    household = db.get_household()
    if household.stability < 25:
        return True, f"后宅稳定度极低（{household.stability}），宅斗白热化"
    
    # 条件3: 主角健康危急 + 多继承人（传承危机）
    protagonist = db.get_protagonist()
    if protagonist and protagonist.health < 25:
        from engine.succession import get_heir_candidates
        candidates = get_heir_candidates(db)
        if len(candidates) > 1:
            return True, f"主角健康危急（{protagonist.health}），多继承人争位"
    
    # 条件4: 存在 3 个以上活跃高优剧情线（局势复杂）
    high_priority = [pl for pl in plotlines if pl.priority >= 6]
    if len(high_priority) >= 3:
        return True, f"同时存在{len(high_priority)}条高优剧情线"
    
    # 条件5: 定期触发（每 8 回合一次，避免剧情停滞）
    if current_turn > 0 and current_turn % 8 == 0 and plotlines:
        return True, f"定期推演（第{current_turn}回合）"
    
    return False, ""


def get_reasoning_trigger_plotline(db: GameDB) -> dict | None:
    """
    获取应该用于复杂推演的剧情线。
    
    优先选择：到达触发回合的高优剧情线 > 最高优先级 > 最久未更新的
    
    Returns:
        剧情线 dict 或 None
    """
    current_turn = db.get_current_turn()
    plotlines = db.get_active_plotlines()
    
    if not plotlines:
        return None
    
    # 优先：到达触发回合的高优剧情线
    triggered = [
        pl for pl in plotlines
        if pl.priority >= 8 and pl.next_trigger_turn > 0
        and current_turn >= pl.next_trigger_turn
    ]
    if triggered:
        triggered.sort(key=lambda p: p.priority, reverse=True)
        pl = triggered[0]
        return {
            "id": pl.id,
            "title": pl.title,
            "description": pl.description,
            "priority": pl.priority,
            "involved_characters": pl.involved_characters,
            "age_turns": current_turn - pl.started_turn,
            "notes": pl.notes,
        }
    
    # 其次：最高优先级
    plotlines_sorted = sorted(plotlines, key=lambda p: p.priority, reverse=True)
    pl = plotlines_sorted[0]
    return {
        "id": pl.id,
        "title": pl.title,
        "description": pl.description,
        "priority": pl.priority,
        "involved_characters": pl.involved_characters,
        "age_turns": current_turn - pl.started_turn,
        "notes": pl.notes,
    }


def apply_reasoning_results(db: GameDB, reasoning: dict) -> list[str]:
    """
    将复杂推演结果写入数据库。
    
    推演结果可能包含：
    - 剧情线状态更新（推进/分支/完结）
    - NPC 属性/好感变化
    - 对主角的间接影响（注入下回合选项）
    - 王朝状态变化
    
    Args:
        reasoning: AI 返回的 JSON dict
    
    Returns:
        处理日志消息列表
    """
    messages = []
    current_turn = db.get_current_turn()
    
    # ── 剧情线更新 ──
    plotline_updates = reasoning.get("plotline_resolution", {})
    if plotline_updates:
        title = plotline_updates.get("title", "")
        status = plotline_updates.get("new_status", "")
        resolution = plotline_updates.get("resolution_text", "")
        
        if title:
            existing = db.get_plotline_by_title(title)
            if existing:
                update_kwargs = {}
                if status in ("resolved", "failed"):
                    update_kwargs["status"] = status
                    update_kwargs["notes"] = (
                        (existing.notes or "") +
                        f" [{current_turn}回合] {resolution}"
                    )
                    messages.append(f"📖 剧情线完结：【{title}】{resolution}")
                elif status == "escalated":
                    new_priority = min(10, existing.priority + 1)
                    update_kwargs["priority"] = new_priority
                    update_kwargs["next_trigger_turn"] = current_turn + 2
                    update_kwargs["notes"] = (
                        (existing.notes or "") +
                        f" [{current_turn}回合] 剧情升级：{resolution}"
                    )
                    messages.append(f"📖 剧情升级：【{title}】→ 优先级{new_priority}")
                
                if update_kwargs:
                    db.update_plotline(existing.id, **update_kwargs)
    
    # ── 新分支剧情线 ──
    new_branches = reasoning.get("new_branches", [])
    if isinstance(new_branches, list):
        for branch in new_branches[:2]:  # 最多2个分支
            if isinstance(branch, dict) and branch.get("title"):
                existing = db.get_plotline_by_title(branch["title"])
                if not existing:
                    involved = branch.get("involved_characters", "")
                    if isinstance(involved, list):
                        involved = "，".join(str(c) for c in involved)
                    branch_desc = branch.get("description", "")
                    db.add_plotline({
                        "title": branch["title"],
                        "description": branch_desc,
                        "status": "active",
                        "involved_characters": involved,
                        "priority": branch.get("priority", 6),
                        "next_trigger_turn": current_turn + random.randint(2, 4),
                    })
                    # P4-A fix7: 消息含描述
                    if branch_desc:
                        messages.append(f"📖 新分支：【{branch['title']}】\n     └─ {branch_desc}")
                    else:
                        messages.append(f"📖 新分支：【{branch['title']}】")
    
    # ── NPC 变化 ──
    npc_changes = reasoning.get("npc_consequences", [])
    if isinstance(npc_changes, list):
        for change in npc_changes:
            if not isinstance(change, dict):
                continue
            npc_name = change.get("npc_name", "")
            if not npc_name:
                continue
            
            npcs = db.get_npcs(alive=True)
            for npc in npcs:
                if npc.name == npc_name:
                    update = {}
                    aff_delta = change.get("affinity_change", 0)
                    if aff_delta:
                        update["affinity"] = max(0, min(100, npc.affinity + int(aff_delta)))
                    
                    role_change = change.get("role_change", "")
                    if role_change:
                        update["role"] = role_change
                    
                    if update:
                        db.update_npc(npc.id, **update)
                    break
    
    # ── 对主角的间接影响（注入额外选项提示）──
    protagonist_impact = reasoning.get("protagonist_impact", "")
    if protagonist_impact:
        # v2.1 fix #13: 过滤掉AI可能残留的具体数值预测（如"名声升至75"）
        import re
        protagonist_impact = re.sub(
            r'(名声|权势|健康|智慧|武力|统率|世故|外貌|银两)'
            r'(?:提升|下降|上升|增加|减少|升|降|增|减|变|达|至|到|为|升至|降至|增至|减至|升到|降到|变为|达到|提高|降低|跌至|涨至)'
            r'[^\d]*?(\d{1,3})',
            lambda m: m.group(1) + '可能变化',
            protagonist_impact
        )
        db.insert_event(
            "reasoning",
            "局势推演",
            protagonist_impact
        )
        messages.append(f"🔮 推演影响：{protagonist_impact}")
    
    # ── 王朝变化 ──
    dynasty_impact = reasoning.get("dynasty_impact", {})
    if isinstance(dynasty_impact, dict) and dynasty_impact:
        dynasty_updates = {}
        for field in ["court_status", "economy_status", "military_status"]:
            val = dynasty_impact.get(field, "")
            if val and isinstance(val, str):
                dynasty_updates[field] = val
        if dynasty_updates:
            db.update_dynasty(**dynasty_updates)
            messages.append("🏛️ 推演：王朝局势有变")
    
    db.conn.commit()
    return messages


# ═══════════════════════════════════════════
# 辅助：从主叙事中提取已出现的NPC名字
# ═══════════════════════════════════════════

def extract_mentioned_npcs(narrative: dict, db: GameDB) -> set[str]:
    """
    从主叙事 AI 返回中提取本回合已被提及的 NPC 名字。
    这些 NPC 不需要再被 NPC 调度器选中（避免重复推进）。
    
    Returns:
        NPC 名字集合
    """
    mentioned = set()
    
    # 从 npc_updates 提取
    for upd in narrative.get("npc_updates", []):
        name = upd.get("name", "")
        if name:
            mentioned.add(name)
    
    # 从叙事文本中匹配已知NPC名字
    known_npcs = {n.name for n in db.get_npcs(alive=True)}
    
    text_fields = [
        narrative.get("main_narrative", ""),
        narrative.get("narrative_summary", ""),
    ]
    for event in narrative.get("family_events", []):
        text_fields.append(event.get("description", ""))
    
    full_text = " ".join(text_fields)
    for name in known_npcs:
        if name and name in full_text:
            mentioned.add(name)
    
    return mentioned


# ═══════════════════════════════════════════
# Week 5: NPC 行为后验证器
# ═══════════════════════════════════════════

def validate_npc_actions(npc_actions: dict, narrative: dict,
                         db: GameDB) -> tuple[dict, list[str]]:
    """
    验证 NPC 自主行为结果，修正不合理内容。
    
    检查项：
    1. NPC 名字必须存在于数据库中
    2. 属性变化不得超出合理范围
    3. NPC 行为不得与主叙事矛盾（同一人不能同时在两处）
    4. 男性 NPC 不得有仕途/军事行为
    5. 健康变化不能过于剧烈
    
    Args:
        npc_actions: AI 生成的 NPC 行为 JSON
        narrative: 主叙事 JSON（用于矛盾检测）
        db: 数据库
    
    Returns:
        (cleaned_actions, warnings) - 清洗后的行为和警告列表
    """
    warnings = []
    actions = npc_actions.get("npc_actions", [])
    if not actions or not isinstance(actions, list):
        return npc_actions, ["NPC行为数据为空或格式错误"]
    
    existing_npcs = {n.name: n for n in db.get_npcs(alive=True)}
    mentioned_in_narrative = extract_mentioned_npcs(narrative, db)
    
    cleaned = []
    for action in actions:
        if not isinstance(action, dict):
            continue
        
        name = action.get("npc_name", "")
        
        # ── 检查1: NPC 是否存在 ──
        if name not in existing_npcs:
            warnings.append(f"跳过不存在的NPC「{name}」")
            continue
        
        npc = existing_npcs[name]
        
        # ── 检查2: 矛盾检测 ──
        if name in mentioned_in_narrative:
            warnings.append(
                f"「{name}」已在主叙事中出场，跳过其自主行为以避免矛盾"
            )
            continue
        
        # ── 检查3: 性别行为合规 ──
        action_text = (
            action.get("action_summary", "") +
            action.get("action_narrative", "")
        )
        if npc.sex == "男":
            _MALE_FORBIDDEN = ["上朝", "科举", "参军", "领兵", "弹劾", "奏折", "出征"]
            for kw in _MALE_FORBIDDEN:
                if kw in action_text:
                    warnings.append(
                        f"「{name}」（男性）行为含禁词「{kw}」，已清除"
                    )
                    action["action_summary"] = f"{name}在后宅中照料日常事务"
                    action["action_narrative"] = f"{name}安静地打理着后宅中的日常事务，日子如常。"
                    action["attribute_changes"] = {}
                    action["impact_on_protagonist"] = ""
                    action["new_plotline"] = None
                    break
        
        # ── 检查4: 属性变化合理性 ──
        attr_changes = action.get("attribute_changes", {})
        if isinstance(attr_changes, dict):
            # 好感度变化限制在 [-10, +10]
            aff = attr_changes.get("affinity", 0)
            if isinstance(aff, (int, float)):
                if abs(aff) > 10:
                    attr_changes["affinity"] = max(-10, min(10, int(aff)))
                    warnings.append(f"「{name}」好感变化{aff}过大，限制为{attr_changes['affinity']}")
            
            # 健康变化限制在 [-15, +5]
            hp = attr_changes.get("health", 0)
            if isinstance(hp, (int, float)):
                if hp < -15:
                    attr_changes["health"] = -15
                    warnings.append(f"「{name}」健康下降{hp}过大，限制为-15")
                elif hp > 5:
                    attr_changes["health"] = 5
            
            action["attribute_changes"] = attr_changes
        
        # ── 检查5: action_narrative 长度控制 ──
        narr = action.get("action_narrative", "")
        if len(narr) > 300:
            action["action_narrative"] = narr[:300]
            warnings.append(f"「{name}」叙事过长，已截断至300字")
        
        cleaned.append(action)
    
    result = {"npc_actions": cleaned}
    return result, warnings


def get_narrative_summary_for_npc(narrative: dict) -> str:
    """
    从主叙事中提取摘要，供 NPC 行为 Prompt 参考。
    
    这是防止 NPC 行为与主叙事矛盾的关键机制。
    """
    parts = []
    
    # 叙事摘要
    summary = narrative.get("narrative_summary", "")
    if summary:
        parts.append(f"本回合概述：{summary}")
    
    # 主要场景
    main_narr = narrative.get("main_narrative", "")
    if main_narr:
        # 取前150字作为场景提示
        parts.append(f"主要场景：{main_narr[:150]}")
    
    # 出场NPC
    npc_updates = narrative.get("npc_updates", [])
    if npc_updates:
        names = [u.get("name", "") for u in npc_updates if u.get("name")]
        if names:
            parts.append(f"本回合出场NPC：{', '.join(names)}（已在主叙事中，不重复推进）")
    
    # 家族事件
    family = narrative.get("family_events", [])
    if family:
        titles = [e.get("title", "") for e in family if e.get("title")]
        if titles:
            parts.append(f"家族事件：{', '.join(titles[:3])}")
    
    return "\n".join(parts) if parts else ""
