"""
子女成长系统 — 每回合推进子女属性变化

设计理念：
  - 子女不是静态数据，在成年之前属性会随教育和时间变化
  - 为代际传承做准备：继承人的属性来自成长过程的积累
  - 程序计算属性变化，AI 不参与（避免注意力分散）

成长阶段：
  0-4岁   幼年：属性缓慢随机波动，无法教育
  5-11岁  童年：可开始教育（私塾/习武），对应属性稳定增长
  12-15岁 少年：属性增长加速，可能获得第二秉性
  16+岁   成年（女性）：可参与家族事务、仕途、继承
  14+岁   成年（男性）：可嫁人

每回合（=1季度）调用一次 grow_children()。
"""

import random
from engine.database import GameDB


# ═══════════════════════════════════════════
# 成长阶段定义
# ═══════════════════════════════════════════

def _get_growth_stage(age: int, sex: str) -> str:
    """根据年龄和性别判断成长阶段"""
    if age < 5:
        return "幼年"
    elif age < 12:
        return "童年"
    elif age < 16 if sex == "女" else age < 14:
        return "少年"
    else:
        return "成年"


# ═══════════════════════════════════════════
# 教育类型对属性的加成
# ═══════════════════════════════════════════

# 每回合（季度）的属性增长量 — 受教育类型影响
EDUCATION_GROWTH = {
    "私塾": {
        # 读书：智慧主增，世故副增
        "intelligence": (1, 3),   # 每季度 +1~3
        "worldliness": (0, 1),
        "leadership": (0, 1),
    },
    "习武": {
        # 习武：武力主增，健康副增
        "martial": (1, 3),
        "health": (0, 2),        # 习武强身
        "leadership": (0, 1),
    },
    "经商学徒": {
        # 跟随家族经商：世故主增，智慧副增
        "worldliness": (1, 3),
        "intelligence": (0, 1),
    },
    "闺阁教养": {
        # 男性子女的默认教育
        "worldliness": (0, 2),
        "appearance": (0, 1),    # 学习仪态，外貌微增
    },
    "": {
        # 无正式教育：属性几乎不增长
        "worldliness": (0, 1),
    },
}

# 幼年自然波动范围（不受教育影响）
INFANT_FLUCTUATION = {
    "intelligence": (-1, 1),
    "martial": (-1, 1),
    "worldliness": (0, 0),
    "health": (-2, 1),          # 幼儿易病
}

# 少年阶段额外加速系数
ADOLESCENT_BONUS = 1.5


# ═══════════════════════════════════════════
# 自动分配教育类型
# ═══════════════════════════════════════════

def _auto_assign_education(child, protagonist) -> str:
    """
    为尚无教育安排的子女自动分配教育类型。
    
    规则：
    - 男性子女 → 闺阁教养（男子不读书入仕）
    - 女性子女 → 根据母亲路线和子女属性倾向选择
    """
    if child.sex == "男":
        return "闺阁教养"
    
    # 女性子女：根据母亲路线和自身属性倾向
    if not protagonist:
        return "私塾"
    
    career_path = getattr(protagonist, 'career_path', '') or ''
    
    # 属性倾向判断
    intel = child.intelligence or 50
    martial_val = child.martial or 50
    
    if "武" in career_path and martial_val >= intel:
        return "习武"
    elif "商" in career_path:
        return "经商学徒"
    else:
        return "私塾"


# ═══════════════════════════════════════════
# 第二秉性生成
# ═══════════════════════════════════════════

_TRAIT_POOL_POSITIVE = ["聪慧", "坚韧", "仁厚", "果敢", "沉稳", "机敏", "勤勉", "正直", "豁达", "温良"]
_TRAIT_POOL_NEUTRAL = ["谨慎", "倔强", "内敛", "好胜", "敏感", "固执", "寡言", "多思", "率真", "执着"]
_TRAIT_POOL_NEGATIVE = ["懦弱", "浮躁", "猜忌", "骄纵", "冷淡", "偏激", "怠惰", "虚荣", "急躁", "阴郁"]

# 教育类型对第二秉性的倾向影响
_EDUCATION_TRAIT_BIAS = {
    "私塾": ["聪慧", "勤勉", "多思", "谨慎", "正直"],
    "习武": ["坚韧", "果敢", "好胜", "执着", "率真"],
    "经商学徒": ["机敏", "沉稳", "豁达", "多思", "谨慎"],
    "闺阁教养": ["温良", "内敛", "敏感", "谨慎", "仁厚"],
}


def _maybe_generate_second_trait(child) -> str | None:
    """
    少年阶段（12-15岁）可能获得第二秉性。
    每回合 15% 概率触发，一旦有了就不再生成。
    
    Returns: 新秉性或None
    """
    if child.trait_2:
        return None  # 已有第二秉性
    
    if random.random() > 0.15:
        return None  # 未触发
    
    existing_trait = child.trait or ""
    education = child.education_type or ""
    
    # 教育类型倾向（40%概率）
    biased_pool = _EDUCATION_TRAIT_BIAS.get(education, [])
    
    # 排除与第一秉性相同的
    biased_pool = [t for t in biased_pool if t != existing_trait]
    
    roll = random.random()
    if roll < 0.40 and biased_pool:
        return random.choice(biased_pool)
    elif roll < 0.75:
        pool = [t for t in _TRAIT_POOL_POSITIVE + _TRAIT_POOL_NEUTRAL if t != existing_trait]
        return random.choice(pool) if pool else None
    else:
        pool = [t for t in _TRAIT_POOL_NEGATIVE if t != existing_trait]
        return random.choice(pool) if pool else None


# ═══════════════════════════════════════════
# 核心函数：每回合调用
# ═══════════════════════════════════════════

def grow_children(db: GameDB) -> list[str]:
    """
    每回合调用，推进所有在世子女的成长。
    
    Returns:
        成长日志消息列表（用于调试/叙事提示）
    """
    children = db.get_children(alive=True)
    protagonist = db.get_protagonist()
    messages = []
    
    for child in children:
        age = child.age
        sex = child.sex
        stage = _get_growth_stage(age, sex)
        updates = {}
        
        # 更新成长阶段
        if stage != (child.growth_stage or ""):
            updates["growth_stage"] = stage
            if stage == "成年" and sex == "女":
                messages.append(f"📢 {child.name}已成年（{age}岁），可参与家族事务")
            elif stage == "成年" and sex == "男":
                messages.append(f"📢 {child.name}已到适嫁之龄（{age}岁）")
            elif stage == "童年":
                messages.append(f"📒 {child.name}已到入学年龄（{age}岁）")
        
        # ─── 幼年（0-4）：自然波动 ───
        if stage == "幼年":
            for attr, (lo, hi) in INFANT_FLUCTUATION.items():
                current = getattr(child, attr, 50) or 50
                delta = random.randint(lo, hi)
                new_val = max(0, min(100, current + delta))
                if new_val != current:
                    updates[attr] = new_val
        
        # ─── 童年（5-11）：教育驱动增长 ───
        elif stage == "童年":
            # 自动分配教育（如果尚未分配）
            education = child.education_type or ""
            if not education and age >= 5:
                education = _auto_assign_education(child, protagonist)
                updates["education_type"] = education
            
            growth_table = EDUCATION_GROWTH.get(education, EDUCATION_GROWTH[""])
            for attr, (lo, hi) in growth_table.items():
                current = getattr(child, attr, 50) or 50
                delta = random.randint(lo, hi)
                new_val = min(100, current + delta)
                if new_val != current:
                    updates[attr] = new_val
        
        # ─── 少年（12-15）：加速增长 + 第二秉性 ───
        elif stage == "少年":
            education = child.education_type or ""
            if not education:
                education = _auto_assign_education(child, protagonist)
                updates["education_type"] = education
            
            growth_table = EDUCATION_GROWTH.get(education, EDUCATION_GROWTH[""])
            for attr, (lo, hi) in growth_table.items():
                current = getattr(child, attr, 50) or 50
                # 少年阶段加速
                delta = int(random.randint(lo, hi) * ADOLESCENT_BONUS)
                new_val = min(100, current + delta)
                if new_val != current:
                    updates[attr] = new_val
            
            # 尝试生成第二秉性
            new_trait = _maybe_generate_second_trait(child)
            if new_trait:
                updates["trait_2"] = new_trait
                messages.append(f"🧠 {child.name}在成长中显露出「{new_trait}」的秉性")
        
        # ─── 成年（16+女/14+男）：缓慢增长，受经历驱动 ───
        elif stage == "成年":
            # 成年后属性基本稳定，微小自然增长
            if sex == "女":
                # 女性成年后可能通过仕途/经历增长（由 AI 叙事驱动）
                # 这里只做微小自然增长
                for attr in ["worldliness", "leadership"]:
                    current = getattr(child, attr, 50) or 50
                    if current < 80 and random.random() < 0.3:
                        updates[attr] = min(100, current + 1)
            else:
                # 男性成年后世故微增
                current = getattr(child, 'worldliness', 50) or 50
                if current < 70 and random.random() < 0.2:
                    updates["worldliness"] = min(100, current + 1)
        
        # ─── 健康自然波动（所有阶段） ───
        health = getattr(child, 'health', 95) or 95
        if age < 5:
            # 幼儿较脆弱
            health_delta = random.randint(-2, 1)
        elif age < 12:
            health_delta = random.randint(-1, 1)
        else:
            health_delta = random.randint(-1, 0) if random.random() < 0.3 else 0
        
        if health_delta != 0:
            new_health = max(0, min(100, health + health_delta))
            if new_health != health:
                updates["health"] = new_health
                if new_health <= 0:
                    updates["is_alive"] = False
                    messages.append(f"💀 {child.name}不幸夭折（{age}岁）")
        
        # ─── 写入数据库 ───
        if updates:
            db.update_child(child.id, **updates)
    
    return messages


# ═══════════════════════════════════════════
# 辅助：获取子女成长摘要（供上下文构建器使用）
# ═══════════════════════════════════════════

def get_growth_summary(db: GameDB) -> str:
    """生成子女成长状况摘要，供 context_builder 注入 Prompt"""
    children = db.get_children(alive=True)
    if not children:
        return ""
    
    lines = []
    for child in children:
        stage = _get_growth_stage(child.age, child.sex)
        edu = child.education_type or "无"
        traits = child.trait or "未显"
        if child.trait_2:
            traits += f"、{child.trait_2}"
        
        line = f"  {child.name}（{child.sex}，{child.age}岁，{stage}）"
        if stage in ("童年", "少年"):
            line += f"教育：{edu}，"
        line += f"秉性：{traits}"
        
        # 突出属性
        attrs = []
        for attr_name, label in [("intelligence", "智"), ("martial", "武"),
                                  ("leadership", "统"), ("worldliness", "世")]:
            val = getattr(child, attr_name, 50) or 50
            if val >= 70:
                attrs.append(f"{label}{val}")
        if attrs:
            line += f"，突出：{'、'.join(attrs)}"
        
        if child.is_heir:
            line += " ★继承人"
        
        lines.append(line)
    
    return "【子女成长状况】\n" + "\n".join(lines)
