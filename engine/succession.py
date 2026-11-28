"""
代际传承引擎 — 协调主角更替的全部流程

Phase 3-A 核心模块。

Week 1 实现：
  ✓ 传承触发检测（check_succession_trigger）
  ✓ 继承人排序算法（get_heir_candidates）
  ✓ 族谱维护（register_* 系列函数）
  ✓ 继承人指定/取消

Week 2 实现：
  ✓ 完整传承执行流程（execute_succession）
  ✓ 数据迁移 child → protagonist（_promote_heir）
  ✓ 旧主角夫侍/NPC 迁移处理（_migrate_household）
  ✓ 银两继承与丧葬分家（_calculate_inheritance）
  ✓ NPC 关系继承（_migrate_npc_relationships）
  ✓ 传承摘要构建（供 API 生成传承叙事）

Week 3 实现：
  ✓ 夺权冲突事件系统（generate_succession_conflict）
  ✓ 冲突解决与后果（resolve_succession_conflict）
  ✓ 传承后自动纳夫候选生成（generate_post_succession_spouse_candidates）
  ✓ 历代回顾（build_generation_review）
  ✓ 代际历史上下文注入（build_generation_context_for_narrative）
  ✓ 传承事务安全（_execute_with_rollback）
  ✓ Edge case 处理：摄政、幼年继位、独女继位
"""

import json
import logging


_log = logging.getLogger(__name__)

import random
from engine.database import GameDB


# ═══════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════

# 继承人排序权重
HEIR_SCORE_WEIGHTS = {
    "is_heir_bonus": 1000,         # 被指定为继承人的加分（几乎确定排第一）
    "legitimate_bonus": 200,       # 嫡出加分
    "age_per_year": 5,             # 每岁加分（年长优先）
    "intelligence_weight": 1.0,    # 智慧权重
    "leadership_weight": 1.5,      # 统率权重（最重要）
    "reputation_weight": 0.8,      # 名声权重
    "power_weight": 1.2,           # 权势权重
    "health_penalty_threshold": 30, # 健康低于此值扣分
    "health_penalty": -100,        # 健康过低的惩罚
}

# 退位最低年龄
ABDICATION_MIN_AGE = 50

# 继承人最低年龄
HEIR_MIN_AGE = 14


# ═══════════════════════════════════════════
# 传承触发检测
# ═══════════════════════════════════════════

def check_succession_trigger(db: GameDB) -> str | None:
    """
    每回合末调用，检查是否触发代际传承。
    
    Returns:
        'death'       — 主角死亡
        'abdication'  — 主角达到退位条件（需玩家确认）
        None          — 未触发
    """
    protagonist = db.get_protagonist()
    
    if not protagonist or not protagonist.is_alive:
        return None
    
    # 条件1: 主角死亡（健康归零）
    if protagonist.health <= 0:
        return "death"
    
    # 条件2: 退位提示（年龄过大且有成年女性继承人）
    # 注意：这只是一个"可以退位"的信号，不强制执行
    if protagonist.age >= ABDICATION_MIN_AGE:
        candidates = get_heir_candidates(db)
        if candidates:
            return "abdication"
    
    return None


# ═══════════════════════════════════════════
# 继承人排序算法
# ═══════════════════════════════════════════

def get_heir_candidates(db: GameDB) -> list[dict]:
    """
    获取所有合法继承人候选，按优先级从高到低排序。
    
    规则（硬编码）：
      1. 只有女性可继承家主之位
      2. 必须年满 14 岁
      3. 必须在世
      4. 被指定的继承人（is_heir=True）排最前
      5. 嫡出优先于庶出
      6. 同条件下按综合评分排序
    
    综合评分 = 指定加分 + 嫡出加分 + 年龄分 + 属性加权分
    
    Returns:
        排序后的候选人列表，每项包含 child 对象和评分详情
    """
    female_children = db.get_female_children(alive=True)
    
    candidates = []
    for child in female_children:
        if child.age < HEIR_MIN_AGE:
            continue
        
        score, breakdown = _calculate_heir_score(child)
        candidates.append({
            "child": child,
            "child_id": child.id,
            "name": child.name,
            "age": child.age,
            "is_legitimate": child.is_legitimate,
            "is_designated": child.is_heir,
            "score": score,
            "breakdown": breakdown,
        })
    
    # 按评分降序排列
    candidates.sort(key=lambda c: c["score"], reverse=True)
    
    return candidates


def _calculate_heir_score(child) -> tuple[float, dict]:
    """
    计算单个候选人的继承权评分。
    
    Returns:
        (总分, 分项详情字典)
    """
    w = HEIR_SCORE_WEIGHTS
    breakdown = {}
    score = 0.0
    
    # 被指定为继承人
    if child.is_heir:
        bonus = w["is_heir_bonus"]
        score += bonus
        breakdown["指定继承人"] = f"+{bonus}"
    
    # 嫡出加分
    if child.is_legitimate:
        bonus = w["legitimate_bonus"]
        score += bonus
        breakdown["嫡出"] = f"+{bonus}"
    
    # 年龄分
    age_score = child.age * w["age_per_year"]
    score += age_score
    breakdown["年龄"] = f"+{age_score:.0f}（{child.age}岁）"
    
    # 属性加权
    intel = (child.intelligence or 50) * w["intelligence_weight"]
    lead = (child.leadership or 50) * w["leadership_weight"]
    rep = (child.reputation or 0) * w["reputation_weight"]
    pwr = (child.power or 0) * w["power_weight"]
    
    attr_score = intel + lead + rep + pwr
    score += attr_score
    breakdown["属性综合"] = f"+{attr_score:.0f}（智{child.intelligence or 50} 统{child.leadership or 50} 名{child.reputation or 0} 权{child.power or 0}）"
    
    # 健康惩罚
    health = child.health or 50
    if health < w["health_penalty_threshold"]:
        penalty = w["health_penalty"]
        score += penalty
        breakdown["健康不佳"] = f"{penalty}（健康{health}）"
    
    return score, breakdown


def format_heir_candidates(candidates: list[dict]) -> str:
    """
    格式化继承人候选列表（用于终端渲染）。
    
    Returns:
        格式化字符串
    """
    if not candidates:
        return "暂无合格的女性继承人。"
    
    lines = []
    for i, c in enumerate(candidates, 1):
        child = c["child"]
        marker = " ★" if c["is_designated"] else ""
        legit = "嫡出" if c["is_legitimate"] else "庶出"
        father_name = child.father_name or "不详"
        
        lines.append(
            f"  {i}. {c['name']}{marker}（{c['age']}岁，{legit}，生父：{father_name}）"
            f"评分：{c['score']:.0f}"
        )
        # 属性概要
        attrs = []
        for attr, label in [("intelligence", "智"), ("leadership", "统"),
                            ("martial", "武"), ("worldliness", "世")]:
            val = getattr(child, attr, 50) or 50
            attrs.append(f"{label}{val}")
        lines.append(f"     属性：{'·'.join(attrs)}  健康：{child.health or 50}")
        
        if child.trait:
            trait_str = child.trait
            if child.trait_2:
                trait_str += f"、{child.trait_2}"
            lines.append(f"     秉性：{trait_str}")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════
# 继承人指定/取消
# ═══════════════════════════════════════════

def designate_heir(db: GameDB, child_id: int) -> tuple[bool, str]:
    """
    指定某子女为继承人。
    
    规则：
      - 只有女性可被指定
      - 必须在世
      - 会取消之前指定的继承人
    
    Returns:
        (成功, 消息)
    """
    child = db.get_child_by_id(child_id)
    if not child:
        return False, "找不到该子女。"
    
    if child.sex != "女":
        return False, "只有女性子女可被指定为继承人。"
    
    if not child.is_alive:
        return False, "该子女已不在世。"
    
    # 取消之前的指定
    all_children = db.get_children(alive=False)
    for c in all_children:
        if c.is_heir and c.id != child_id:
            db.update_child(c.id, is_heir=False)
    
    # 指定新继承人
    db.update_child(child_id, is_heir=True)
    db.update_protagonist(heir_designated_id=child_id)
    
    return True, f"已指定 {child.name} 为家族继承人。"


def revoke_heir(db: GameDB) -> tuple[bool, str]:
    """取消继承人指定"""
    protagonist = db.get_protagonist()
    if not protagonist or protagonist.heir_designated_id == 0:
        return False, "当前没有指定的继承人。"
    
    child = db.get_child_by_id(protagonist.heir_designated_id)
    name = child.name if child else "未知"
    
    db.update_child(protagonist.heir_designated_id, is_heir=False)
    db.update_protagonist(heir_designated_id=0)
    
    return True, f"已取消 {name} 的继承人身份。"


# ═══════════════════════════════════════════
# 族谱维护
# ═══════════════════════════════════════════

def register_protagonist_to_tree(db: GameDB) -> int:
    """
    将当前主角注册到族谱中（如尚未注册）。
    通常在游戏初始化时或传承后为新主角调用。
    
    Returns:
        tree_id
    """
    protagonist = db.get_protagonist()
    if not protagonist:
        return 0
    
    # 如果已有 tree_id，直接返回
    if protagonist.tree_id and protagonist.tree_id > 0:
        return protagonist.tree_id
    
    meta = db.get_game_meta()
    
    tree_id = db.add_family_tree_member({
        "name": protagonist.name,
        "sex": protagonist.sex,
        "generation": protagonist.generation,
        "birth_year": meta.current_year - protagonist.age,
        "birth_turn": 0,  # 第一代主角出生回合不详
        "is_protagonist": True,
        "protagonist_gen": protagonist.generation,
        "career_peak": protagonist.career_rank or "",
        "trait": f"{protagonist.trait_1 or ''} {protagonist.trait_2 or ''}".strip(),
        "origin": protagonist.origin or "",
    })
    
    db.update_protagonist(tree_id=tree_id)
    return tree_id


def register_child_to_tree(db: GameDB, child_id: int) -> int:
    """
    将子女注册到族谱中。在出生时或传承前调用。
    
    Returns:
        tree_id（如已注册则返回现有ID）
    """
    child = db.get_child_by_id(child_id)
    if not child:
        return 0
    
    # 已注册
    if child.tree_id and child.tree_id > 0:
        return child.tree_id
    
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    
    # 确定母亲（当前主角）的 tree_id
    mother_tree_id = protagonist.tree_id if protagonist else 0
    
    # 确定父亲的 tree_id
    father_tree_id = 0
    if child.father_name:
        father_tree = db.get_family_tree_by_name(child.father_name)
        if father_tree:
            father_tree_id = father_tree.id
    
    trait_str = child.trait or ""
    if child.trait_2:
        trait_str += f" {child.trait_2}"
    
    tree_id = db.add_family_tree_member({
        "name": child.name,
        "sex": child.sex,
        "generation": (protagonist.generation if protagonist else 1) + 1,
        "birth_year": meta.current_year - child.age,
        "birth_turn": child.birth_turn,
        "father_tree_id": father_tree_id,
        "mother_tree_id": mother_tree_id,
        "trait": trait_str.strip(),
        "origin": "嫡出" if child.is_legitimate else "庶出",
    })
    
    db.update_child(child_id, tree_id=tree_id)
    return tree_id


def register_spouse_to_tree(db: GameDB, spouse_id: int) -> int:
    """
    将夫侍注册到族谱中。在入门时或传承前调用。
    
    Returns:
        tree_id
    """
    from engine.database import Spouse
    spouses = db.get_spouses()
    spouse = None
    for s in spouses:
        if s.id == spouse_id:
            spouse = s
            break
    
    if not spouse:
        return 0
    
    # 检查是否已注册
    existing = db.get_family_tree_by_name(spouse.name)
    if existing:
        return existing.id
    
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    
    tree_id = db.add_family_tree_member({
        "name": spouse.name,
        "sex": "男",  # 夫侍均为男性
        "generation": protagonist.generation if protagonist else 1,
        "birth_year": meta.current_year - spouse.age,
        "origin": f"{spouse.rank}入门，{spouse.origin or ''}",
    })
    
    # 更新主角的配偶列表
    if protagonist and protagonist.tree_id:
        protag_tree = db.get_family_tree_member(protagonist.tree_id)
        if protag_tree:
            try:
                spouse_ids = json.loads(protag_tree.spouse_tree_ids or "[]")
            except (json.JSONDecodeError, TypeError):
                spouse_ids = []
            if tree_id not in spouse_ids:
                spouse_ids.append(tree_id)
                db.update_family_tree_member(
                    protagonist.tree_id,
                    spouse_tree_ids=json.dumps(spouse_ids)
                )
    
    return tree_id


def register_all_existing_to_tree(db: GameDB):
    """
    将所有现有角色注册到族谱（用于从旧存档升级）。
    幂等操作——已注册的不会重复。
    """
    # 1. 主角
    register_protagonist_to_tree(db)
    
    # 2. 夫侍
    try:
        spouses = db.get_spouses()
        for spouse in spouses:
            register_spouse_to_tree(db, spouse.id)
    except Exception:
        pass  # 旧存档可能没有完整的 spouses 表
    
    # 3. 子女
    try:
        children = db.get_children(alive=False)  # 包括已故
        for child in children:
            if child.name and child.name != "待取名" and not child.name.startswith("待取名_"):
                register_child_to_tree(db, child.id)
    except Exception:
        pass  # 旧存档可能没有完整的 children 表


# ═══════════════════════════════════════════
# 族谱显示
# ═══════════════════════════════════════════

def build_family_tree_text(db: GameDB) -> str:
    """
    构建文本格式的族谱（用于终端渲染或上下文构建）。
    
    格式示例：
    🏯 陆氏族谱
    ├─ 第1代 陆继业（家主）⚭ 周淑文（正夫）、李柔贤（侧夫）
    │  ├─ 陆承瑶（女，嫡出）★继承人
    │  ├─ 陆承琪（女，庶出）
    │  └─ 陆承淑（男，嫡出）
    """
    members = db.get_family_tree_all()
    if not members:
        return "族谱尚未建立。"
    
    protagonist = db.get_protagonist()
    family_name = protagonist.name[0] if protagonist and protagonist.name else "?"
    
    lines = [f"🏯 {family_name}氏族谱"]
    
    # 按代分组
    generations = {}
    for m in members:
        generations.setdefault(m.generation, []).append(m)
    
    for gen_num in sorted(generations.keys()):
        gen_members = generations[gen_num]
        
        # 找出本代家主
        protagonists = [m for m in gen_members if m.is_protagonist]
        spouses_of_protag = []
        children_of_protag = []
        
        for p in protagonists:
            # 配偶
            try:
                spouse_ids = json.loads(p.spouse_tree_ids or "[]")
            except (json.JSONDecodeError, TypeError):
                spouse_ids = []
            for sid in spouse_ids:
                s = db.get_family_tree_member(sid)
                if s:
                    spouses_of_protag.append(s)
        
        # 本代家主行
        for p in protagonists:
            alive_str = "" if p.death_year == 0 else f"，卒于{p.death_year}年"
            spouse_names = []
            for s in spouses_of_protag:
                spouse_names.append(s.name)
            spouse_str = f" ⚭ {'、'.join(spouse_names)}" if spouse_names else ""
            
            career_str = f"，{p.career_peak}" if p.career_peak else ""
            lines.append(f"├─ 第{gen_num}代 {p.name}（家主{career_str}{alive_str}）{spouse_str}")
        
        # 下一代子女
        next_gen = gen_num + 1
        next_gen_members = generations.get(next_gen, [])
        for i, child_m in enumerate(next_gen_members):
            is_last = (i == len(next_gen_members) - 1)
            connector = "└─" if is_last else "├─"
            
            sex_str = "女" if child_m.sex == "女" else "男"
            origin_str = child_m.origin or ""
            heir_str = " ★继承人" if child_m.is_protagonist else ""
            alive_str = ""
            if child_m.death_year > 0:
                alive_str = f"，卒于{child_m.death_year}年"
            
            lines.append(f"│  {connector} {child_m.name}（{sex_str}，{origin_str}{alive_str}）{heir_str}")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════
# 传承冲突检测（Week 2 会扩展）
# ═══════════════════════════════════════════

def check_succession_conflict(db: GameDB, designated_heir_id: int,
                               candidates: list[dict]) -> dict | None:
    """
    检查是否有人有实力和动机挑战指定的继承人。
    
    条件：
      - 存在其他候选人的 power > 指定继承人的 power * 1.3
      - 或其他候选人的 score（去除指定加分）> 指定继承人的 base_score * 1.2
    
    Returns:
        冲突信息 dict 或 None（无冲突）
    """
    if not candidates or len(candidates) < 2:
        return None
    
    # 找到被指定的继承人
    designated = None
    challengers = []
    for c in candidates:
        if c["child_id"] == designated_heir_id:
            designated = c
        else:
            challengers.append(c)
    
    if not designated or not challengers:
        return None
    
    designated_child = designated["child"]
    designated_power = designated_child.power or 0
    # 去除指定加分后的基础分
    designated_base_score = designated["score"] - HEIR_SCORE_WEIGHTS["is_heir_bonus"]
    
    for challenger in challengers:
        ch_child = challenger["child"]
        ch_power = ch_child.power or 0
        ch_score = challenger["score"]
        
        power_threat = ch_power > designated_power * 1.3 and ch_power > 20
        score_threat = ch_score > designated_base_score * 1.2 and ch_score > 300
        
        if power_threat or score_threat:
            return {
                "challenger_id": challenger["child_id"],
                "challenger_name": challenger["name"],
                "challenger_score": ch_score,
                "designated_name": designated["name"],
                "designated_base_score": designated_base_score,
                "reason": "权势威胁" if power_threat else "综合实力碾压",
            }
    
    return None


# ═══════════════════════════════════════════
# 归档当前主角（传承前调用）
# ═══════════════════════════════════════════

def archive_current_generation(db: GameDB, cause: str = "death",
                                heir_name: str = "") -> int:
    """
    将当前主角的在位信息归档到 generation_archive。
    
    Args:
        cause: 'death' 或 'abdication'
        heir_name: 继任者姓名
    
    Returns:
        archive_id
    """
    protagonist = db.get_protagonist()
    meta = db.get_game_meta()
    
    if not protagonist:
        return 0
    
    # 统计家族人数
    spouses = db.get_spouses()
    children = db.get_children(alive=True)
    servants = db.get_servants(alive=True)
    family_size = 1 + len(spouses) + len(children) + len(servants)
    
    # 提取重大事件
    events = db.get_recent_events(last_n_turns=999)  # 获取全部
    key_events = []
    for e in events[:20]:  # 最多记录20条
        if e.event_type in ("national", "family", "turn_summary"):
            key_events.append(f"{e.title}: {e.description[:50]}")
    
    reign_start_turn = getattr(protagonist, 'reign_start_turn', 1) or 1
    # 估算就任年份
    turns_elapsed = meta.current_turn - reign_start_turn
    years_elapsed = turns_elapsed // 4
    reign_start_year = meta.current_year - years_elapsed
    
    archive_id = db.add_generation_archive({
        "generation": protagonist.generation,
        "protagonist_name": protagonist.name,
        "reign_start_turn": reign_start_turn,
        "reign_end_turn": meta.current_turn,
        "reign_start_year": reign_start_year,
        "reign_end_year": meta.current_year,
        "career_peak": protagonist.career_rank or "",
        "family_size": family_size,
        "peak_silver": protagonist.silver,
        "peak_power": protagonist.power,
        "peak_reputation": protagonist.reputation,
        "key_events": json.dumps(key_events, ensure_ascii=False),
        "heir_name": heir_name,
        "cause_of_end": cause,
    })
    
    # 更新族谱中主角的去世/退位信息
    if protagonist.tree_id:
        update_data = {
            "career_peak": protagonist.career_rank or "",
        }
        if cause == "death":
            update_data["death_year"] = meta.current_year
            update_data["death_turn"] = meta.current_turn
            update_data["cause_of_death"] = "自然死亡"
        db.update_family_tree_member(protagonist.tree_id, **update_data)
    
    return archive_id


# ═══════════════════════════════════════════
# Week 2: 传承执行主流程
# ═══════════════════════════════════════════

def execute_succession(db: GameDB, heir_child_id: int, cause: str) -> dict:
    """
    执行完整的代际传承——从旧主角到新主角的全部数据迁移。
    
    这是传承系统的核心函数，协调所有子步骤：
      1. 归档旧主角（写入 generation_archive + 更新 family_tree）
      2. 迁移旧主角家务（夫侍→太夫人NPC，兄弟姐妹→NPC）
      3. 提拔继承人（child → 新 protagonist）
      4. 迁移 NPC 关系
      5. 构建传承摘要（供 API 生成叙事）
    
    Args:
        db: 数据库实例
        heir_child_id: 继承人的 child_id
        cause: 'death' 或 'abdication'
    
    Returns:
        传承摘要 dict，包含所有需要传递给叙事 API 的信息
    """
    old_protagonist = db.get_protagonist()
    heir_child = db.get_child_by_id(heir_child_id)
    meta = db.get_game_meta()
    
    if not old_protagonist or not heir_child:
        return {"error": "传承数据缺失"}
    
    summary = {
        "cause": cause,
        "old_protagonist": {
            "name": old_protagonist.name,
            "age": old_protagonist.age,
            "generation": old_protagonist.generation,
            "career_rank": old_protagonist.career_rank or "无功名",
            "career_path": old_protagonist.career_path or "",
            "trait_1": old_protagonist.trait_1 or "",
            "trait_2": old_protagonist.trait_2 or "",
            "reputation": old_protagonist.reputation,
            "power": old_protagonist.power,
        },
        "heir": {
            "name": heir_child.name,
            "age": heir_child.age,
            "sex": heir_child.sex,
            "is_legitimate": heir_child.is_legitimate,
            "father_name": heir_child.father_name or "不详",
            "trait": heir_child.trait or "",
            "trait_2": heir_child.trait_2 or "",
            "career_path": heir_child.career_path or "",
            "career_rank": heir_child.career_rank or "无功名",
            "intelligence": heir_child.intelligence or 50,
            "leadership": heir_child.leadership or 50,
            "martial": heir_child.martial or 50,
        },
        "year": meta.current_year,
        "era_name": meta.era_name,
        "turn": meta.current_turn,
        "new_generation": old_protagonist.generation + 1,
    }
    
    # ── Step 1: 归档旧主角 ──
    _log.info("  📜 归档旧主角...")
    archive_id = archive_current_generation(db, cause=cause, heir_name=heir_child.name)
    summary["archive_id"] = archive_id
    
    # 标记旧主角死亡/退位
    if cause == "death":
        db.update_protagonist(
            is_alive=False,
            death_turn=meta.current_turn,
            cause_of_death="自然死亡（健康归零）",
        )
    
    # ── Step 2: 迁移家务 ──
    _log.info("  🏠 迁移家务（夫侍/子女/奴仆）...")
    household_summary = _migrate_household(db, old_protagonist, heir_child_id, cause)
    summary["household_migration"] = household_summary
    
    # ── Step 3: 计算财产继承 ──
    _log.info("  💰 计算财产继承...")
    inheritance = _calculate_inheritance(db, old_protagonist, cause)
    summary["inheritance"] = inheritance
    
    # ── Step 4: 提拔继承人为新主角 ──
    _log.info("  👑 提拔继承人为新主角...")
    _promote_heir(db, heir_child, old_protagonist, inheritance)
    
    # ── Step 5: 迁移 NPC 关系 ──
    _log.info("  🤝 迁移 NPC 关系...")
    npc_migration = _migrate_npc_relationships(db, old_protagonist, heir_child)
    summary["npc_migration"] = npc_migration
    
    # ── Step 6: 注册新主角到族谱 ──
    _log.info("  📖 更新族谱...")
    _update_tree_for_succession(db, heir_child_id, old_protagonist)
    
    # ── Step 7: 清理旧数据 ──
    _log.info("  🧹 清理旧数据...")
    _cleanup_after_succession(db)
    
    # 获取最终的新主角状态
    new_protagonist = db.get_protagonist()
    summary["new_protagonist"] = {
        "name": new_protagonist.name,
        "age": new_protagonist.age,
        "generation": new_protagonist.generation,
        "career_rank": new_protagonist.career_rank or "无功名",
        "silver": new_protagonist.silver,
        "health": new_protagonist.health,
        "intelligence": new_protagonist.intelligence,
        "leadership": new_protagonist.leadership,
        "martial": new_protagonist.martial,
        "worldliness": new_protagonist.worldliness,
        "reputation": new_protagonist.reputation,
        "power": new_protagonist.power,
    }
    
    return summary


# ═══════════════════════════════════════════
# 内部函数：提拔继承人
# ═══════════════════════════════════════════

def _promote_heir(db: GameDB, heir_child, old_protagonist, inheritance: dict):
    """
    将子女数据迁移为新主角。
    
    迁移规则：
      - 基础属性（外貌/智慧/统率/武力/世故）直接复制
      - generation = old + 1
      - 银两 = 继承计算后的金额
      - career_path/career_rank 保持（子女在成长中可能已有仕途）
      - health 保持子女当前值
      - reputation/power 保持子女当前值（继承前积累）
      - 秉性迁移（trait → trait_1, trait_2 → trait_2）
      - 父亲信息 = 子女的生父信息
    """
    meta = db.get_game_meta()
    new_gen = old_protagonist.generation + 1
    
    # 获取生父信息
    father_name = heir_child.father_name or ""
    father_alive = False
    father_age = 0
    father_health = 0
    
    if heir_child.father_id:
        spouses = db.get_spouses(alive=False)
        for s in spouses:
            if s.id == heir_child.father_id:
                father_alive = s.is_alive
                father_age = s.age
                father_health = s.health if s.is_alive else 0
                break
    
    # 继承人的武力基准 = 当前武力值（健康联动重置）
    heir_martial = heir_child.martial or 50
    
    # 用 SQL 直接重写整个 protagonist 行
    # 而非 update_protagonist，因为需要重置大量字段
    db.conn.execute("DELETE FROM protagonist WHERE id=1")
    db.conn.execute(
        """INSERT INTO protagonist (
            id, name, generation, age, sex, origin,
            career_path, career_rank,
            appearance, intelligence, leadership, martial, martial_base, worldliness,
            health,
            trait_1, trait_2,
            appearance_desc, intelligence_desc, leadership_desc,
            martial_desc, worldliness_desc,
            reputation, reputation_desc, power, power_desc,
            silver, monthly_income, monthly_expense,
            is_alive, father_name, father_alive, father_age, father_health,
            origin_level,
            death_turn, cause_of_death, heir_designated_id, tree_id, reign_start_turn
        ) VALUES (
            1, ?, ?, ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?,
            ?, ?,
            ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?,
            ?, ?, ?, ?, ?
        )""",
        (
            heir_child.name,
            new_gen,
            heir_child.age,
            heir_child.sex,
            f"第{new_gen}代家主·{old_protagonist.name}之{'嫡' if heir_child.is_legitimate else '庶'}子",
            # career
            heir_child.career_path or "",
            heir_child.career_rank or "无功名",
            # attributes
            heir_child.appearance or 50,
            heir_child.intelligence or 50,
            heir_child.leadership or 50,
            heir_martial,
            heir_martial,  # martial_base = martial (reset)
            heir_child.worldliness or 50,
            # health
            heir_child.health or 80,
            # traits
            heir_child.trait or "",
            heir_child.trait_2 or "",
            # desc — 全部重置，让 AI 在传承叙事中重新生成
            "", "", "",
            "", "",
            # reputation & power
            heir_child.reputation or 0,
            "",
            heir_child.power or 0,
            "",
            # silver
            inheritance.get("heir_silver", 100),
            0.0,  # monthly_income reset
            0.0,  # monthly_expense reset
            # alive
            True,
            # father info
            father_name, father_alive, father_age, father_health,
            # origin_level — 继承母家的等级（家主之女，至少是官宦）
            max(old_protagonist.origin_level or 0, 3),
            # succession fields
            0, "", 0, 0,  # death_turn, cause_of_death, heir_designated_id, tree_id
            meta.current_turn,  # reign_start_turn
        )
    )
    db.conn.commit()
    
    # 从 children 表中删除继承人（已成为主角）
    db.conn.execute("DELETE FROM children WHERE id=?", (heir_child.id,))
    db.conn.commit()


# ═══════════════════════════════════════════
# 内部函数：家务迁移
# ═══════════════════════════════════════════

def _migrate_household(db: GameDB, old_protagonist, heir_child_id: int,
                       cause: str) -> dict:
    """
    处理旧主角的夫侍、子女、奴仆在传承中的去向。
    
    夫侍处理规则：
      - 在世夫侍 → 转为 NPC，角色为"太夫人"
      - 保留好感度作为对新主角的初始好感
      - 正夫 → "正太夫人"，侧夫 → "侧太夫人"
    
    子女处理规则：
      - 继承人 → 已在 _promote_heir 中处理
      - 其他成年女性子女 → 如已有仕途/婚配，转为 NPC
      - 未成年子女 → 留在 children 表，成为新主角的"弟妹"
      - 男性子女 → 如已嫁人，标注状态
    
    奴仆处理规则：
      - 忠诚度 >= 50 的奴仆留下，master_name 更新
      - 忠诚度 < 50 的奴仆有概率离开
    """
    summary = {
        "retired_spouses": [],   # 变为太夫人的夫侍
        "departed_children": [], # 离开家族的子女
        "remaining_children": [],# 留在家中的子女
        "departed_servants": [], # 离开的奴仆
        "remaining_servants": [],# 留下的奴仆
    }
    
    meta = db.get_game_meta()
    heir_child = db.get_child_by_id(heir_child_id)
    heir_name = heir_child.name if heir_child else "继承人"
    
    # ── 夫侍 → 太夫人 NPC ──
    spouses = db.get_spouses(alive=True)
    for spouse in spouses:
        # 确定太夫人称号
        if spouse.rank_level <= 1:
            tai_title = "正太夫人"
        elif spouse.rank_level <= 3:
            tai_title = "侧太夫人"
        else:
            tai_title = "太夫人"
        
        # 好感度→对新主角的初始好感
        # 正夫/嫡父对继承人的好感 = 原好感 * 0.7 + 基础30
        # 非嫡父对继承人的好感 = 原好感 * 0.5 + 基础20
        is_heir_father = (heir_child and spouse.id == heir_child.father_id)
        if is_heir_father:
            # 继承人生父，好感较高
            initial_affinity = min(90, int(spouse.affection * 0.8 + 20))
        else:
            initial_affinity = max(20, min(80, int(spouse.affection * 0.5 + 20)))
        
        npc_id = db.add_npc({
            "name": spouse.name,
            "sex": "男",
            "age": spouse.age,
            "role": tai_title,
            "position": f"旧家主{old_protagonist.name}之{spouse.rank}",
            "relation_to_protagonist": f"{'生父' if is_heir_father else '庶父'}·{tai_title}",
            "affinity": initial_affinity,
            "personality": spouse.personality or "",
            "ability": spouse.ability_desc or f"能力{spouse.ability}",
            "health": spouse.health,
            "family_info": spouse.family_info or "",
            "is_alive": True,
            "first_met_turn": spouse.joined_turn,
            "last_active_turn": meta.current_turn,
            "notes": f"原为{old_protagonist.name}之{spouse.rank}，传承后退为{tai_title}。"
                     f"好感{spouse.affection}→初始好感{initial_affinity}。"
                     f"{'继承人生父' if is_heir_father else ''}",
        })
        
        summary["retired_spouses"].append({
            "name": spouse.name,
            "old_rank": spouse.rank,
            "new_role": tai_title,
            "is_heir_father": is_heir_father,
            "affinity": initial_affinity,
        })
    
    # 清空 spouses 表（旧主角的夫侍已全部转为NPC）
    db.conn.execute("UPDATE spouses SET is_alive=FALSE, notes='传承后退为太夫人（已转NPC）'")
    db.conn.commit()
    
    # ── 子女处理 ──
    children = db.get_children(alive=True)
    for child in children:
        if child.id == heir_child_id:
            continue  # 继承人在 _promote_heir 中处理
        
        # 成年女性且已有仕途 → 转为NPC（独立发展）
        if child.sex == "女" and child.age >= 16 and child.career_rank:
            npc_id = db.add_npc({
                "name": child.name,
                "sex": "女",
                "age": child.age,
                "role": child.career_rank or "家族女子",
                "position": child.career_path or "",
                "relation_to_protagonist": "姊妹",
                "affinity": 60,  # 姐妹默认好感
                "personality": child.trait or "",
                "ability": f"智{child.intelligence or 50}·统{child.leadership or 50}·武{child.martial or 50}",
                "health": child.health or 70,
                "is_alive": True,
                "first_met_turn": child.birth_turn,
                "last_active_turn": meta.current_turn,
                "notes": f"第{old_protagonist.generation}代{old_protagonist.name}之"
                         f"{'嫡' if child.is_legitimate else '庶'}子，"
                         f"第{old_protagonist.generation + 1}代家主{heir_name}之姊妹。",
            })
            db.update_child(child.id, is_alive=False,
                           current_status=f"已独立（转NPC），{child.career_rank or ''}。")
            summary["departed_children"].append({
                "name": child.name, "age": child.age, "sex": "女",
                "reason": f"已有仕途（{child.career_rank}），独立发展",
            })
        
        # 已嫁人的男性子女 → 标记但不转NPC（嫁出去的泼出去的水）
        elif child.sex == "男" and child.is_married:
            db.update_child(child.id, current_status="已出嫁，归属夫家")
            summary["departed_children"].append({
                "name": child.name, "age": child.age, "sex": "男",
                "reason": "已出嫁",
            })
        
        # 其余子女留在家中
        else:
            summary["remaining_children"].append({
                "name": child.name, "age": child.age, "sex": child.sex,
                "status": f"{'未成年' if child.age < 14 else '成年'}",
            })
    
    # ── 奴仆处理 ──
    servants = db.get_servants(alive=True)
    new_protagonist = db.get_protagonist()  # 此时还是旧主角
    for servant in servants:
        loyalty = servant.loyalty or 50
        
        # 忠诚度低的奴仆可能离开
        if loyalty < 40:
            leave_chance = (40 - loyalty) / 100.0  # loyalty=0 → 40%离开
            if random.random() < leave_chance:
                db.conn.execute(
                    "UPDATE servants SET is_alive=FALSE, notes=? WHERE id=?",
                    (f"传承后离开（忠诚度{loyalty}过低）", servant.id)
                )
                summary["departed_servants"].append({
                    "name": servant.name, "loyalty": loyalty, "role": servant.role,
                })
                continue
        
        # 留下的奴仆：忠诚度轻微下降（新主人磨合期），master_name 更新
        new_loyalty = max(30, loyalty - random.randint(5, 15))
        db.conn.execute(
            "UPDATE servants SET loyalty=?, master_name=?, notes=COALESCE(notes,'') || ? WHERE id=?",
            (new_loyalty, heir_name,
             f" 传承后忠诚度{loyalty}→{new_loyalty}。", servant.id)
        )
        summary["remaining_servants"].append({
            "name": servant.name, "loyalty": new_loyalty, "role": servant.role,
        })
    
    db.conn.commit()
    return summary


# ═══════════════════════════════════════════
# 内部函数：财产继承
# ═══════════════════════════════════════════

def _calculate_inheritance(db: GameDB, old_protagonist, cause: str) -> dict:
    """
    计算继承人获得的银两。
    
    公式：
      总银两 = 主角银两 + 产业价值
      丧葬/禅让费用 = 总银两 * 费率
      分家费（给其他子女） = 总银两 * 子女数 * 比例
      继承人获得 = 总银两 - 丧葬费 - 分家费
    
    费率：
      死亡 → 丧葬费10%，每个其他子女分5%
      退位 → 禅让仪式5%，每个其他子女分8%（退位更从容，子女分得更多）
    """
    total_silver = old_protagonist.silver or 0
    
    # 产业收入不直接折现，但记录
    properties = db.conn.execute(
        "SELECT * FROM properties WHERE status='正常'"
    ).fetchall()
    property_count = len(properties)
    monthly_from_properties = sum(p["monthly_income"] for p in properties) if properties else 0
    
    # 其他在世子女数（排除继承人）
    other_children = db.get_children(alive=True)
    other_count = len(other_children) - 1  # 减去继承人
    if other_count < 0:
        other_count = 0
    
    # 费率计算
    if cause == "death":
        ceremony_rate = 0.10  # 丧葬费
        per_child_rate = 0.05  # 每个子女分家费
        ceremony_name = "丧葬费"
    else:
        ceremony_rate = 0.05  # 禅让仪式费
        per_child_rate = 0.08  # 退位时子女分得更多
        ceremony_name = "禅让仪式费"
    
    ceremony_cost = total_silver * ceremony_rate
    split_cost = total_silver * per_child_rate * other_count
    heir_silver = max(10, total_silver - ceremony_cost - split_cost)  # 至少保底10两
    
    return {
        "total_silver": total_silver,
        "ceremony_cost": round(ceremony_cost, 1),
        "ceremony_name": ceremony_name,
        "split_cost": round(split_cost, 1),
        "other_children_count": other_count,
        "heir_silver": round(heir_silver, 1),
        "property_count": property_count,
        "monthly_from_properties": monthly_from_properties,
    }


# ═══════════════════════════════════════════
# 内部函数：NPC 关系迁移
# ═══════════════════════════════════════════

def _migrate_npc_relationships(db: GameDB, old_protagonist, heir_child) -> dict:
    """
    迁移 NPC 与主角的关系到新主角。
    
    规则：
      - 与旧主角好感 >= 70 的 NPC → 对新主角好感 = 原好感 * 0.6 + 20
      - 与旧主角好感 30-70 的 NPC → 对新主角好感 = 50（中性重置）
      - 与旧主角好感 < 30 的 NPC → 对新主角好感 = 原好感 * 0.8 + 10（敌意略减）
      - 年龄过大（>70）或健康过低（<20）的NPC → 标记为可能故去
    """
    meta = db.get_game_meta()
    npcs = db.get_npcs(alive=True)
    
    migrated = []
    retired = []
    
    for npc in npcs:
        # 跳过刚转的太夫人（已经设好了初始好感）
        if "太夫人" in (npc.role or ""):
            continue
        
        old_affinity = npc.affinity or 50
        
        # 年老/病弱NPC可能在传承期间故去
        npc_age = npc.age or 40
        npc_health = npc.health or 50
        if npc_age > 70 or npc_health < 20:
            retire_chance = 0.3 if npc_age > 70 else 0.2
            if random.random() < retire_chance:
                db.update_npc(npc.id, is_alive=False,
                             notes=(npc.notes or "") + f" 传承期间({meta.current_year}年)故去。")
                retired.append({"name": npc.name, "age": npc_age, "reason": "年老故去"})
                continue
        
        # 计算新好感
        if old_affinity >= 70:
            new_affinity = min(85, int(old_affinity * 0.6 + 20))
        elif old_affinity >= 30:
            new_affinity = 50
        else:
            new_affinity = max(15, int(old_affinity * 0.8 + 10))
        
        # 更新NPC的关系描述
        old_relation = npc.relation_to_protagonist or ""
        # 在旧关系后附加"（旧主时期）"说明
        new_relation = old_relation
        if old_relation and "太夫人" not in old_relation:
            new_relation = f"{old_relation}（旧主{old_protagonist.name}时期）"
        
        db.update_npc(npc.id, affinity=new_affinity,
                     relation_to_protagonist=new_relation)
        
        migrated.append({
            "name": npc.name,
            "old_affinity": old_affinity,
            "new_affinity": new_affinity,
        })
    
    return {
        "migrated_npcs": migrated,
        "retired_npcs": retired,
    }


# ═══════════════════════════════════════════
# 内部函数：族谱更新
# ═══════════════════════════════════════════

def _update_tree_for_succession(db: GameDB, heir_child_id: int, old_protagonist):
    """更新族谱，标记新主角"""
    # 确保继承人已在族谱中
    heir_tree_id = register_child_to_tree(db, heir_child_id)
    
    if heir_tree_id:
        db.update_family_tree_member(
            heir_tree_id,
            is_protagonist=True,
            protagonist_gen=old_protagonist.generation + 1,
        )
        # 更新新主角的 tree_id
        db.update_protagonist(tree_id=heir_tree_id)
    
    # 确保所有现有成员都在族谱中
    register_all_existing_to_tree(db)


# ═══════════════════════════════════════════
# 内部函数：传承后清理
# ═══════════════════════════════════════════

def _cleanup_after_succession(db: GameDB):
    """
    传承后的数据清理：
      - 清空 spouse_candidates（旧的候选人无效）
      - 完结所有活跃剧情线（新主角重新开始）
      - 清空 turn_options（传承后不保留旧选项）
    """
    meta = db.get_game_meta()
    
    # 清空候选人
    db.conn.execute("DELETE FROM spouse_candidates")
    
    # 完结所有剧情线
    db.conn.execute(
        "UPDATE active_plotlines SET status='resolved', "
        "notes=COALESCE(notes,'') || ? WHERE status='active'",
        (f" [传承完结于第{meta.current_turn}回合]",)
    )
    
    # 清空当前回合选项
    db.conn.execute("DELETE FROM turn_options WHERE turn=?", (meta.current_turn,))
    
    # 重置 household 状态
    db.conn.execute(
        "UPDATE household SET stability=80, heir_status='暂无' WHERE id=1"
    )
    
    db.conn.commit()


# ═══════════════════════════════════════════
# 传承叙事摘要（供 context_builder 使用）
# ═══════════════════════════════════════════

def build_succession_context(db: GameDB, succession_summary: dict) -> str:
    """
    基于传承摘要构建传承叙事的上下文文本。
    这段文本会被传入 API，让 AI 生成传承叙事。
    
    Returns:
        格式化的上下文字符串
    """
    s = succession_summary
    cause_text = "主角亡故" if s["cause"] == "death" else "主角禅让退位"
    old = s["old_protagonist"]
    heir = s["heir"]
    inherit = s.get("inheritance", {})
    household = s.get("household_migration", {})
    
    lines = [
        f"## 传承触发",
        f"- 原因：{cause_text}",
        f"- 时间：{s.get('era_name', '')}·{s.get('year', '')}年（第{s.get('turn', '')}回合）",
        f"",
        f"## 旧家主",
        f"- 姓名：{old['name']}（第{old['generation']}代家主）",
        f"- 年龄：{old['age']}岁",
        f"- 官职：{old['career_rank']}",
        f"- 秉性：{old.get('trait_1', '')} {old.get('trait_2', '')}".strip(),
        f"- 名望/权势：{old['reputation']}/{old['power']}",
        f"",
        f"## 新家主（继承人）",
        f"- 姓名：{heir['name']}（第{s.get('new_generation', '?')}代家主）",
        f"- 年龄：{heir['age']}岁，{'嫡出' if heir['is_legitimate'] else '庶出'}",
        f"- 生父：{heir['father_name']}",
        f"- 秉性：{heir.get('trait', '')} {heir.get('trait_2', '')}".strip(),
        f"- 官职：{heir['career_rank']}",
        f"- 属性：智{heir['intelligence']}·统{heir['leadership']}·武{heir['martial']}",
    ]
    
    # 财产继承
    if inherit:
        lines.extend([
            f"",
            f"## 财产继承",
            f"- 家族总银两：{inherit.get('total_silver', 0):.1f}两",
            f"- {inherit.get('ceremony_name', '丧葬费')}：{inherit.get('ceremony_cost', 0):.1f}两",
            f"- 分家费（{inherit.get('other_children_count', 0)}名子女）：{inherit.get('split_cost', 0):.1f}两",
            f"- 继承人实得：{inherit.get('heir_silver', 0):.1f}两",
            f"- 产业{inherit.get('property_count', 0)}项，月入{inherit.get('monthly_from_properties', 0):.1f}两",
        ])
    
    # 家务迁移
    if household:
        retired = household.get("retired_spouses", [])
        if retired:
            lines.append(f"")
            lines.append(f"## 旧主夫侍去向")
            for sp in retired:
                father_tag = "（继承人生父）" if sp.get("is_heir_father") else ""
                lines.append(
                    f"- {sp['name']}：{sp['old_rank']} → {sp['new_role']}{father_tag}"
                )
        
        departed = household.get("departed_children", [])
        remaining = household.get("remaining_children", [])
        if departed or remaining:
            lines.append(f"")
            lines.append(f"## 兄弟姐妹")
            for c in departed:
                lines.append(f"- {c['name']}（{c['sex']}，{c['age']}岁）：{c['reason']}")
            for c in remaining:
                lines.append(f"- {c['name']}（{c['sex']}，{c['age']}岁）：{c['status']}，留在家中")
    
    # 历代档案
    archives = db.conn.execute(
        "SELECT * FROM generation_archive ORDER BY generation ASC"
    ).fetchall()
    if archives:
        lines.append(f"")
        lines.append(f"## 家族历代简史")
        for arch in archives:
            events = ""
            try:
                key_events = json.loads(arch["key_events"] or "[]")
                if key_events:
                    events = "；".join(key_events[:3])
            except (json.JSONDecodeError, TypeError):
                pass
            lines.append(
                f"- 第{arch['generation']}代 {arch['protagonist_name']}："
                f"{arch['reign_start_year']}~{arch['reign_end_year']}年，"
                f"官至{arch['career_peak'] or '无功名'}，"
                f"{'因故而终' if arch['cause_of_end'] == 'death' else '禅让退位'}"
            )
            if events:
                lines.append(f"  大事：{events}")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════
# Game Over 检测
# ═══════════════════════════════════════════

def check_game_over(db: GameDB) -> tuple[bool, str]:
    """
    检查是否 Game Over（无可用继承人）。
    
    Returns:
        (is_game_over, reason_text)
    """
    candidates = get_heir_candidates(db)
    if candidates:
        return False, ""
    
    # 检查是否有未成年女性子女（未来可能成为继承人）
    all_children = db.get_children(alive=True)
    future_heirs = [c for c in all_children
                    if c.sex == "女" and c.age < HEIR_MIN_AGE and c.is_alive]
    
    if future_heirs:
        youngest_years_to_wait = HEIR_MIN_AGE - min(c.age for c in future_heirs)
        return False, f"暂无合格继承人，最小女儿尚需{youngest_years_to_wait}年成长。"
    
    return True, "家族无合格的女性继承人，家族血脉断绝。"


# ═══════════════════════════════════════════
# Week 3: 夺权冲突事件系统
# ═══════════════════════════════════════════

# 冲突类型定义
CONFLICT_TYPES = {
    "power_challenge": {
        "title": "权势挑战",
        "description": "拥有更高权势的姐妹公然质疑继承人的能力",
        "base_difficulty": 60,
    },
    "legitimacy_dispute": {
        "title": "嫡庶之争",
        "description": "嫡出姐妹不服庶出继承人",
        "base_difficulty": 70,
    },
    "external_interference": {
        "title": "外力干预",
        "description": "母家或朝中势力试图扶持另一位继承人",
        "base_difficulty": 50,
    },
    "sibling_coup": {
        "title": "手足夺位",
        "description": "姐妹勾结外部势力试图夺权",
        "base_difficulty": 75,
    },
}

# 冲突解决选项模板
CONFLICT_RESOLUTION_OPTIONS = [
    {
        "label": "A",
        "strategy": "negotiate",
        "title": "协商和解",
        "description": "与挑战者谈判，许以权位或利益换取和平过渡",
        "required_attr": "worldliness",
        "difficulty_mod": -10,
        "success_effect": {"power": -5, "reputation": +5, "stability": +10},
        "failure_effect": {"power": -15, "reputation": -10, "stability": -20},
    },
    {
        "label": "B",
        "strategy": "suppress",
        "title": "强硬压制",
        "description": "凭借母亲遗威和自身实力强行镇压挑战者",
        "required_attr": "leadership",
        "difficulty_mod": 0,
        "success_effect": {"power": +10, "reputation": -5, "stability": +5},
        "failure_effect": {"power": -20, "reputation": -15, "stability": -30},
    },
    {
        "label": "C",
        "strategy": "outsmart",
        "title": "智取化解",
        "description": "利用信息和计谋瓦解挑战者的支持基础",
        "required_attr": "intelligence",
        "difficulty_mod": -5,
        "success_effect": {"power": +5, "reputation": +10, "stability": +15},
        "failure_effect": {"power": -10, "reputation": -5, "stability": -15},
    },
    {
        "label": "D",
        "strategy": "yield",
        "title": "主动让位",
        "description": "承认自身不足，让位给挑战者（改变继承人）",
        "required_attr": None,
        "difficulty_mod": 0,
        "success_effect": {},  # 特殊处理：切换继承人
        "failure_effect": {},
    },
]


def generate_succession_conflict(db: GameDB, designated_heir_id: int,
                                  candidates: list[dict]) -> dict | None:
    """
    基于 check_succession_conflict 的结果，生成完整的夺权冲突事件。
    
    如果存在冲突，返回一个包含冲突信息和可用选项的 dict；
    否则返回 None。
    
    Returns:
        {
            "has_conflict": True,
            "conflict_type": "power_challenge",
            "challenger": {...},
            "designated": {...},
            "options": [...],
            "narrative_hint": "...",
        } 或 None
    """
    conflict = check_succession_conflict(db, designated_heir_id, candidates)
    if not conflict:
        return None
    
    # 确定冲突类型
    challenger_id = conflict["challenger_id"]
    designated_name = conflict["designated_name"]
    challenger_name = conflict["challenger_name"]
    reason = conflict["reason"]
    
    # 获取挑战者详细信息
    challenger_child = db.get_child_by_id(challenger_id)
    designated_child = db.get_child_by_id(designated_heir_id)
    
    if not challenger_child or not designated_child:
        return None
    
    # 选择冲突类型
    if reason == "权势威胁":
        if challenger_child.is_legitimate and not designated_child.is_legitimate:
            conflict_type = "legitimacy_dispute"
        else:
            conflict_type = "power_challenge"
    else:
        # 综合实力碾压
        if (challenger_child.power or 0) > (designated_child.power or 0) * 1.5:
            conflict_type = "sibling_coup"
        else:
            conflict_type = "external_interference"
    
    ct = CONFLICT_TYPES[conflict_type]
    
    # 计算冲突难度
    base_diff = ct["base_difficulty"]
    # 挑战者越强，难度越高
    challenger_strength = (challenger_child.power or 0) + (challenger_child.reputation or 0)
    designated_strength = (designated_child.power or 0) + (designated_child.reputation or 0)
    strength_ratio = challenger_strength / max(1, designated_strength)
    difficulty = min(95, max(20, int(base_diff * strength_ratio)))
    
    # 构建选项
    options = []
    for opt_template in CONFLICT_RESOLUTION_OPTIONS:
        opt = opt_template.copy()
        opt["difficulty"] = max(10, difficulty + opt.get("difficulty_mod", 0))
        
        # 如果选项D（让位），挑战者ID
        if opt["strategy"] == "yield":
            opt["yield_to_id"] = challenger_id
        
        options.append(opt)
    
    return {
        "has_conflict": True,
        "conflict_type": conflict_type,
        "conflict_title": ct["title"],
        "conflict_description": ct["description"],
        "difficulty": difficulty,
        "challenger": {
            "child_id": challenger_id,
            "name": challenger_name,
            "age": challenger_child.age,
            "power": challenger_child.power or 0,
            "reputation": challenger_child.reputation or 0,
            "intelligence": challenger_child.intelligence or 50,
            "leadership": challenger_child.leadership or 50,
            "trait": challenger_child.trait or "",
            "is_legitimate": challenger_child.is_legitimate,
        },
        "designated": {
            "child_id": designated_heir_id,
            "name": designated_name,
            "age": designated_child.age,
            "power": designated_child.power or 0,
            "reputation": designated_child.reputation or 0,
            "intelligence": designated_child.intelligence or 50,
            "leadership": designated_child.leadership or 50,
            "trait": designated_child.trait or "",
            "is_legitimate": designated_child.is_legitimate,
        },
        "options": options,
        "narrative_hint": (
            f"{challenger_name}（{challenger_child.age}岁，"
            f"{'嫡出' if challenger_child.is_legitimate else '庶出'}）"
            f"对{designated_name}的继承权发起挑战。"
            f"冲突类型：{ct['title']}——{ct['description']}。"
        ),
    }


def resolve_succession_conflict(db: GameDB, conflict: dict,
                                 chosen_strategy: str) -> dict:
    """
    解决夺权冲突，根据玩家选择和骰运决定结果。
    
    Args:
        db: 数据库
        conflict: generate_succession_conflict 的返回值
        chosen_strategy: 'negotiate' / 'suppress' / 'outsmart' / 'yield'
    
    Returns:
        {
            "success": bool,
            "strategy": str,
            "result_text": str,
            "new_heir_id": int,  # 最终继承人ID（可能因yield或失败而改变）
            "stat_changes": {},   # 对继承人的属性变化
            "challenger_fate": str, # 挑战者的结局
        }
    """
    designated = conflict["designated"]
    challenger = conflict["challenger"]
    
    # 特殊处理：主动让位
    if chosen_strategy == "yield":
        return {
            "success": True,
            "strategy": "yield",
            "result_text": (
                f"{designated['name']}审时度势，主动将家主之位让与"
                f"{challenger['name']}。此举虽显谦退，却也保全了家族和睦。"
            ),
            "new_heir_id": challenger["child_id"],
            "stat_changes": {},
            "challenger_fate": "成为新继承人",
        }
    
    # 找到对应的选项模板
    opt = None
    for o in CONFLICT_RESOLUTION_OPTIONS:
        if o["strategy"] == chosen_strategy:
            opt = o
            break
    
    if not opt:
        opt = CONFLICT_RESOLUTION_OPTIONS[0]  # 默认协商
    
    # 计算成功率
    difficulty = conflict["difficulty"] + opt.get("difficulty_mod", 0)
    
    # 继承人相关属性加成
    attr_name = opt.get("required_attr", "intelligence")
    heir_attr = designated.get(attr_name, 50) if attr_name else 50
    
    # 成功率 = 100 - difficulty + (属性 - 50) * 0.5
    success_rate = max(10, min(90, 100 - difficulty + (heir_attr - 50) * 0.5))
    
    roll = random.random() * 100
    success = roll < success_rate
    
    if success:
        effects = opt["success_effect"]
        challenger_fates = [
            f"被迫接受{designated['name']}的继承权",
            f"被冷落疏远，权势大降",
            f"外放为地方小官，远离权力中枢",
        ]
        result_text = (
            f"{designated['name']}以「{opt['title']}」策略成功化解了"
            f"{challenger['name']}的挑战。"
        )
        challenger_fate = random.choice(challenger_fates)
        new_heir_id = designated["child_id"]
    else:
        effects = opt["failure_effect"]
        # 失败不一定丢失继承权，但代价惨重
        if random.random() < 0.3:
            # 30% 概率失去继承权
            result_text = (
                f"{designated['name']}的「{opt['title']}」策略失败，"
                f"{challenger['name']}趁势夺权，获得族中大部分支持。"
            )
            challenger_fate = "成功夺权，成为新继承人"
            new_heir_id = challenger["child_id"]
        else:
            result_text = (
                f"{designated['name']}的「{opt['title']}」策略未能奏效，"
                f"虽保住了继承权，但付出了沉重代价。"
                f"{challenger['name']}虽败犹荣，在族中声望有增。"
            )
            challenger_fate = "虽败犹荣，仍有一定影响力"
            new_heir_id = designated["child_id"]
    
    # 应用属性变化到继承人
    stat_changes = {}
    for stat, delta in effects.items():
        if stat == "stability":
            # 更新 household stability
            try:
                current = db.conn.execute(
                    "SELECT stability FROM household WHERE id=1"
                ).fetchone()
                if current:
                    new_val = max(0, min(100, current[0] + delta))
                    db.conn.execute(
                        "UPDATE household SET stability=? WHERE id=1", (new_val,)
                    )
            except Exception:
                pass
        else:
            # power/reputation 变化记在 child 上
            child_id = new_heir_id
            child = db.get_child_by_id(child_id)
            if child:
                current_val = getattr(child, stat, 0) or 0
                new_val = max(0, min(100, current_val + delta))
                db.update_child(child_id, **{stat: new_val})
                stat_changes[stat] = delta
    
    db.conn.commit()
    
    # 更新挑战者状态
    if challenger_fate == "成功夺权，成为新继承人":
        db.update_child(challenger["child_id"], is_heir=True)
        db.update_child(designated["child_id"], is_heir=False)
    elif "远离" in challenger_fate or "冷落" in challenger_fate:
        # 挑战者权势下降
        ch = db.get_child_by_id(challenger["child_id"])
        if ch:
            db.update_child(
                challenger["child_id"],
                power=max(0, (ch.power or 0) - 15),
                reputation=max(0, (ch.reputation or 0) - 10)
            )
    
    db.conn.commit()
    
    return {
        "success": success,
        "strategy": chosen_strategy,
        "strategy_name": opt["title"],
        "result_text": result_text,
        "new_heir_id": new_heir_id,
        "stat_changes": stat_changes,
        "challenger_fate": challenger_fate,
        "success_rate": success_rate,
    }


# ═══════════════════════════════════════════
# Week 3: 传承后自动纳夫候选
# ═══════════════════════════════════════════

def check_needs_spouse_candidates(db: GameDB) -> bool:
    """检查新主角是否需要生成夫郎候选人"""
    spouses = db.get_spouses(alive=True)
    # 过滤掉已转为NPC的旧夫侍（通过 is_alive 和 notes 判断）
    active_spouses = [s for s in spouses if s.is_alive and "传承后退为太夫人" not in (s.notes or "")]
    return len(active_spouses) == 0


def build_post_succession_spouse_context(db: GameDB) -> str:
    """
    为传承后的新主角构建夫郎候选人生成上下文。
    
    Returns:
        上下文文本，传给 build_batch_npc_prompt 的 context 参数
    """
    protagonist = db.get_protagonist()
    meta = db.get_game_meta()
    
    if not protagonist:
        return ""
    
    # 获取家族历史
    archives = db.conn.execute(
        "SELECT * FROM generation_archive ORDER BY generation ASC"
    ).fetchall()
    
    family_history = ""
    if archives:
        history_lines = []
        for arch in archives[-3:]:
            history_lines.append(
                f"第{arch['generation']}代{arch['protagonist_name']}："
                f"官至{arch['career_peak'] or '无功名'}"
            )
        family_history = "；".join(history_lines)
    
    context = (
        f"新家主{protagonist.name}（第{protagonist.generation}代，{protagonist.age}岁）"
        f"刚刚继承家主之位，目前尚未婚配。\n"
        f"家族背景：{family_history or '新兴家族'}\n"
        f"主角路线：{protagonist.career_path or '未定'}（{protagonist.career_rank or '无功名'}）\n"
        f"主角属性：外貌{protagonist.appearance}·智慧{protagonist.intelligence}·"
        f"统率{protagonist.leadership}·武力{protagonist.martial}·世故{protagonist.worldliness}\n"
        f"秉性：{protagonist.trait_1} {protagonist.trait_2}\n"
        f"\n"
        f"需要生成3位夫郎候选人。候选人应当：\n"
        f"- 年龄比主角小1-5岁（主角{protagonist.age}岁）\n"
        f"- 门第各有高低（高门/平级/寒门各一）\n"
        f"- 性格各异，与主角秉性形成互补或冲突\n"
        f"- 各有家族背景和隐藏利弊\n"
        f"注意：候选人是男性！男性名字用惠、淑、柔等字。\n"
    )
    
    return context


# ═══════════════════════════════════════════
# Week 3: 历代回顾
# ═══════════════════════════════════════════

def build_generation_review(db: GameDB) -> str:
    """
    构建历代家主详细回顾（供 history 命令使用）。
    
    Returns:
        格式化的历代回顾文本
    """
    archives = db.get_all_generation_archives()
    if not archives:
        return "尚未有代际传承记录。这是第一代家主的时代。"
    
    protagonist = db.get_protagonist()
    lines = []
    
    for arch in archives:
        cause_text = "亡故" if arch.cause_of_end == "death" else "禅让"
        reign_years = arch.reign_end_year - arch.reign_start_year
        
        lines.append(f"┌─ 第{arch.generation}代 {arch.protagonist_name} ─┐")
        lines.append(f"│ 在位：{arch.reign_start_year}～{arch.reign_end_year}年（{reign_years}年）")
        lines.append(f"│ 官至：{arch.career_peak or '布衣'}")
        lines.append(f"│ 鼎盛：银两{arch.peak_silver:.0f}两·权势{arch.peak_power}·名声{arch.peak_reputation}")
        lines.append(f"│ 家族：{arch.family_size}人")
        
        # 解析重大事件
        try:
            events = json.loads(arch.key_events or "[]")
            if events:
                lines.append(f"│ 大事：")
                for e in events[:5]:
                    lines.append(f"│   · {e}")
        except (json.JSONDecodeError, TypeError):
            pass
        
        lines.append(f"│ 结局：{cause_text}{'，传位于' + arch.heir_name if arch.heir_name else ''}")
        lines.append(f"└{'─' * 30}┘")
        lines.append("")
    
    # 当前在位
    if protagonist:
        meta = db.get_game_meta()
        lines.append(f"┌─ 第{protagonist.generation}代 {protagonist.name}（当前在位）─┐")
        lines.append(f"│ 在位：约{meta.current_year}年至今")
        lines.append(f"│ 官职：{protagonist.career_rank or '无功名'}")
        lines.append(f"│ 属性：智{protagonist.intelligence}·统{protagonist.leadership}·武{protagonist.martial}")
        lines.append(f"│ 银两：{protagonist.silver:.0f}两·权势{protagonist.power}·名声{protagonist.reputation}")
        lines.append(f"└{'─' * 30}┘")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════
# Week 3: 代际历史上下文注入
# ═══════════════════════════════════════════

def build_generation_context_for_narrative(db: GameDB) -> str:
    """
    构建代际历史上下文段（注入到 build_narrative_prompt 的 state_snapshot 中）。
    
    只在第2代及以后注入。内容简洁（~200-300 tokens），不影响叙事成本太多。
    
    Returns:
        代际历史文本，或空字符串（第1代无需注入）
    """
    protagonist = db.get_protagonist()
    if not protagonist or protagonist.generation <= 1:
        return ""
    
    archives = db.get_all_generation_archives()
    if not archives:
        return ""
    
    lines = ["### 家族历史"]
    
    # 最多取最近3代
    for arch in archives[-3:]:
        cause_text = "亡故" if arch.cause_of_end == "death" else "禅让"
        reign_years = arch.reign_end_year - arch.reign_start_year
        lines.append(
            f"第{arch.generation}代·{arch.protagonist_name}："
            f"在位{reign_years}年，官至{arch.career_peak or '布衣'}，"
            f"权势{arch.peak_power}，{cause_text}"
            f"{'，传位于' + arch.heir_name if arch.heir_name else ''}"
        )
    
    # 当前主角身份标注
    lines.append(
        f"当前第{protagonist.generation}代·{protagonist.name}："
        f"继承自{archives[-1].protagonist_name}"
    )
    
    return "\n".join(lines)


# ═══════════════════════════════════════════
# Week 3: 传承事务安全 & Edge Case
# ═══════════════════════════════════════════

def execute_succession_safe(db: GameDB, heir_child_id: int, cause: str) -> dict:
    """
    事务安全版的 execute_succession。
    在整个传承过程中使用事务保护，如果任何步骤失败可回滚。
    
    这是 execute_succession 的安全包装器。
    
    Returns:
        传承摘要 dict，或包含 error 的 dict
    """
    # 先保存一个检查点
    try:
        db.conn.execute("SAVEPOINT succession_checkpoint")
    except Exception:
        pass  # SQLite 不支持嵌套事务时忽略
    
    try:
        result = execute_succession(db, heir_child_id, cause)
        
        if "error" in result:
            # 传承失败，回滚
            try:
                db.conn.execute("ROLLBACK TO succession_checkpoint")
            except Exception:
                pass
            return result
        
        # 传承成功，验证数据完整性
        validation = validate_post_succession(db)
        if not validation["valid"]:
            _log.warning(f"  ⚠️ 传承后数据验证警告：{validation['warnings']}")
            # 不回滚，只是警告（数据问题可能可以修复）
            result["validation_warnings"] = validation["warnings"]
        
        # 释放检查点
        try:
            db.conn.execute("RELEASE succession_checkpoint")
        except Exception:
            pass
        
        return result
        
    except Exception as e:
        # 异常，回滚
        try:
            db.conn.execute("ROLLBACK TO succession_checkpoint")
        except Exception:
            pass
        return {"error": f"传承过程异常：{str(e)}"}


def validate_post_succession(db: GameDB) -> dict:
    """
    验证传承后数据库状态的完整性。
    
    Returns:
        {"valid": bool, "warnings": list[str]}
    """
    warnings = []
    
    protagonist = db.get_protagonist()
    if not protagonist:
        warnings.append("传承后找不到主角数据")
        return {"valid": False, "warnings": warnings}
    
    # 检查基本属性
    if not protagonist.name:
        warnings.append("主角姓名为空")
    if protagonist.age <= 0:
        warnings.append(f"主角年龄异常：{protagonist.age}")
    if protagonist.generation <= 0:
        warnings.append(f"主角代数异常：{protagonist.generation}")
    
    # 检查不应存在的旧数据
    # 继承人不应仍在 children 表中
    children = db.get_children(alive=True)
    for c in children:
        if c.name == protagonist.name:
            warnings.append(f"继承人{c.name}仍在children表中")
    
    # 检查 spouses 是否正确处理
    spouses = db.get_spouses(alive=True)
    active_spouses = [s for s in spouses if "传承后退为太夫人" not in (s.notes or "")]
    # 传承后应该没有活跃夫侍（全部转为太夫人NPC），除非新主角已有
    # 这只是一个提示性检查
    
    # 检查 generation_archive 是否有记录
    archives = db.get_all_generation_archives()
    if protagonist.generation > 1 and not archives:
        warnings.append("第2代以上主角但无代际存档记录")
    
    return {"valid": len(warnings) == 0, "warnings": warnings}


def handle_young_heir(db: GameDB, heir_child_id: int) -> dict:
    """
    处理幼年继位的特殊情况（继承人年龄 < 16）。
    
    幼年继位不阻止传承，但会：
    1. 标记"摄政"状态
    2. 寻找合适的摄政人选（太夫人中权威最高的，或族中长辈NPC）
    3. 在摄政期间主角属性受限
    
    Returns:
        {"needs_regency": bool, "regent_name": str, "regent_info": str}
    """
    child = db.get_child_by_id(heir_child_id)
    if not child:
        return {"needs_regency": False}
    
    if child.age >= 16:
        return {"needs_regency": False}
    
    years_until_adult = 16 - child.age
    
    # 寻找摄政人选：优先太夫人（旧主角夫侍转NPC），其次族中长辈
    npcs = db.get_npcs(alive=True)
    regent_candidates = []
    
    for npc in npcs:
        role = npc.role or ""
        if "太夫人" in role:
            regent_candidates.append({
                "name": npc.name,
                "role": role,
                "affinity": npc.affinity or 50,
                "score": (npc.affinity or 50) + 20,  # 太夫人有加分
                "type": "太夫人",
            })
        elif npc.relation_to_protagonist and "长辈" in npc.relation_to_protagonist:
            regent_candidates.append({
                "name": npc.name,
                "role": npc.role or "族中长辈",
                "affinity": npc.affinity or 50,
                "score": npc.affinity or 50,
                "type": "族长辈",
            })
    
    regent_candidates.sort(key=lambda x: x["score"], reverse=True)
    
    if regent_candidates:
        regent = regent_candidates[0]
        regent_name = regent["name"]
        regent_info = (
            f"新家主年仅{child.age}岁，尚需{years_until_adult}年方能亲政。"
            f"{regent_name}（{regent['role']}）担任摄政，代为执掌家务。"
        )
    else:
        regent_name = "族中长辈"
        regent_info = (
            f"新家主年仅{child.age}岁，尚需{years_until_adult}年方能亲政。"
            f"暂由族中长辈共同辅政。"
        )
    
    return {
        "needs_regency": True,
        "regent_name": regent_name,
        "regent_info": regent_info,
        "years_until_adult": years_until_adult,
        "heir_age": child.age,
    }


def handle_sole_heir(candidates: list[dict]) -> dict:
    """
    处理独女继位的情况（只有一个继承人候选）。
    
    独女继位简化流程：跳过冲突检测，直接继位。
    但记录这个特殊情况供叙事参考。
    
    Returns:
        {"is_sole_heir": bool, "narrative_hint": str}
    """
    if len(candidates) != 1:
        return {"is_sole_heir": False}
    
    sole = candidates[0]
    return {
        "is_sole_heir": True,
        "heir_child_id": sole["child_id"],
        "heir_name": sole["name"],
        "narrative_hint": (
            f"{sole['name']}是家中唯一合格的女性继承人，"
            f"无人可与之争锋。{'嫡出正统，名正言顺。' if sole['is_legitimate'] else '虽为庶出，但别无选择。'}"
        ),
    }
