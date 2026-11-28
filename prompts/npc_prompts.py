"""
NPC 生成 & NPC 自主行为 Prompt
"""

from engine.database import GameDB
from prompts.world_rules import WORLD_RULES_CORE
from prompts.context_utils import generate_state_snapshot


SYSTEM_PROMPT_NPC = (
    "你是一个架空古代「女尊男卑」世界的 NPC 生成器。\n"
    "请根据提供的上下文，生成一个新的 NPC。\n\n"
    + WORLD_RULES_CORE +
    """
## NPC 生成步骤（必须执行）
1. 第一步：确定性别（随机或根据上下文决定）。
2. 第二步：根据绝对规则锁定其身份、职业和能力范围。如果NPC是男性，则其职业绝不可能是官员、将军、秀才、管家、侍卫等，其能力评价不应包含"文韬武略""治国之才"等，而应是"温柔贤淑""持家有方"等。
3. 第三步：生成详细属性。
4. 第四步：最后校验——检查是否违反"女尊男卑"和"性别职业绑定"设定。

## NPC 要求
- NPC需与主角有联系，不能凭空产生
- NPC有独立故事线，行动需符合其出身、年龄、身份、性格
- NPC行动需符合年龄（禁止9岁怀孕、8岁打仗等逻辑错误）
- ⚠ position 必须是有意义的身份描述，不要写"无""暂无"。女性写具体职务（如"知县""绸缎铺掌柜"），男性写身份状态（如"待字闺中""邻家之男""书香门第公子"）

## 重要：JSON 格式规则
- 所有数值字段必须直接填写阿拉伯数字
- 禁止使用注释或尾随逗号

## 输出 JSON 格式（示例）
{
  "name": "周承芳",
  "sex": "女",
  "age": 28,
  "role": "官员",
  "position": "知县",
  "relation_to_protagonist": "同乡旧识",
  "affinity": 55,
  "personality": "刚正不阿，不苟言笑",
  "ability": "政务能力出众，颇有才干",
  "health": 82,
  "family_info": "出身寒门，凭科举入仕",
  "life_events": ["三年前高中进士", "去年平定县内匪患"],
  "notes": "对主角家族有旧恩"
}
"""
)




def build_npc_prompt(db: GameDB, context: str) -> list[dict]:
    """构建 NPC 生成的 API 调用消息（单个 NPC）"""
    state = generate_state_snapshot(db)
    return [
        {"role": "system", "content": SYSTEM_PROMPT_NPC},
        {"role": "user", "content": (
            f"## 当前游戏状态\n{state}\n\n## NPC 生成需求\n{context}\n\n"
            "请生成NPC。数值字段用阿拉伯数字，直接输出合法JSON。\n"
            "注意性别与职业绑定：女性担任外部职务（官员、商人、掌柜、伙计、帮工、管家等），男性担任内部身份（丫鬟、乳父等）或无业。"
        )}
    ]


def build_batch_npc_prompt(db: GameDB, context: str, count: int = 2) -> list[dict]:
    """
    构建批量 NPC 生成的 API 调用消息
    
    与 build_npc_prompt 的区别：要求 AI 一次返回多个 NPC 的 JSON 数组，
    减少 API 调用次数。
    
    Args:
        db: 数据库连接
        context: 生成需求描述（如"主角刚开始苦读备考，需要生成同窗和师长"）
        count: 需要生成的 NPC 数量
    """
    state = generate_state_snapshot(db)
    
    # 获取已有 NPC 名字，避免重名
    existing_npcs = db.get_npcs(alive=True)
    existing_names = [n.name for n in existing_npcs]
    existing_text = f"已有NPC：{', '.join(existing_names)}。请勿重名。" if existing_names else ""
    
    return [
        {"role": "system", "content": SYSTEM_PROMPT_NPC},
        {"role": "user", "content": (
            f"## 当前游戏状态\n{state}\n\n"
            f"## NPC 生成需求\n{context}\n\n"
            f"{existing_text}\n\n"
            f"请一次生成 {count} 个NPC，输出为 JSON 数组格式。"
            f"数值字段用阿拉伯数字，直接输出合法JSON。\n"
            f"注意性别与职业绑定：女性担任外部职务（官员、商人、掌柜、伙计、帮工、管家等），男性担任内部身份（丫鬟、乳父等）或无业。\n"
            f"格式示例：\n"
            f'[{{"name":"周承芳","sex":"女","age":28,"role":"官员","position":"知县",'
            f'"relation_to_protagonist":"同乡旧识","affinity":55,'
            f'"personality":"刚正不阿","ability":"政务出众",'
            f'"health":82,"family_info":"寒门出身",'
            f'"life_events":["三年前高中进士"],"notes":"对主角有旧恩"}},'
            f'{{"name":"陈淑柔","sex":"男","age":20,"role":"邻家","position":"邻居之男",'
            f'"relation_to_protagonist":"幼时玩伴","affinity":60,'
            f'"personality":"温柔内敛","ability":"擅男红",'
            f'"health":85,"family_info":"农家之男",'
            f'"life_events":["去年嫁入邻县"],"notes":"偶尔回乡探亲"}}]'
        )}
    ]


# ═══════════════════════════════════════════
# NPC 生成触发配置（选择类别 → 生成上下文）
# ═══════════════════════════════════════════

# 定义每种选择类别可能触发的 NPC 原型
# context_hint 供 AI 理解场景，archetypes 供日志/调试
NPC_TRIGGER_MAP = {
    "苦读诗书": {
        "context_hint": (
            "主角正在苦读诗书、备考科举。"
            "请生成与此路线相关的NPC，例如：同窗学友（女性，一起备考的士子）、"
            "书院师长（女性，教授经义的先生）、科举前辈（女性，已有功名的学姐）。"
        ),
        "archetypes": ["同窗学友", "书院师长", "科举前辈"],
    },
    "尝试经商": {
        "context_hint": (
            "主角正在尝试经商、做生意。"
            "请生成与此路线相关的NPC，例如：商户掌柜（女性，市集上的生意人）、"
            "商业竞争对手（女性，同行业的商人）、忠心伙计（女性，帮忙打理生意的下属）。"
        ),
        "archetypes": ["商户掌柜", "商业对手", "忠心伙计"],
    },
    "习武练兵": {
        "context_hint": (
            "主角正在习武练兵、强身健体。"
            "请生成与此路线相关的NPC，例如：武馆师傅（女性，教授武艺的教头）、"
            "练武同门（女性，一起习武的姐妹）、退伍军人（女性，有行伍经验的前辈）。"
        ),
        "archetypes": ["武馆师傅", "练武同门", "退伍军人"],
    },
    "专注公务": {
        "context_hint": (
            "主角正在专注于公务、办差。"
            "请生成与此路线相关的NPC，例如：直属上官（女性，主角的顶头上司）、"
            "同僚（女性，同级别的官员）、幕僚师爷（女性，帮忙处理公务的谋士）。"
        ),
        "archetypes": ["直属上官", "同僚", "幕僚师爷"],
    },
    "拓展人脉": {
        "context_hint": (
            "主角正在拓展人脉、结交朋友。"
            "请生成与此路线相关的NPC，例如：世家千金（女性，名门闺秀）、"
            "江湖侠士（女性，行走江湖的豪侠）、商界名流（女性，有头有脸的大商人）。"
            "也可生成内宅男性NPC，如某位千金的夫郎等。"
        ),
        "archetypes": ["世家千金", "江湖侠士", "商界名流"],
    },
    "冒险行动": {
        "context_hint": (
            "主角正在进行冒险行动、以身犯险。"
            "请生成与此路线相关的NPC，例如：江湖侠女（女性，路见不平的豪杰）、"
            "山寨匪首（女性，占山为王的女匪）、落难旅人（男性或女性，路上遇到的人）。"
        ),
        "archetypes": ["江湖侠女", "匪首", "落难旅人"],
    },
    "照顾家庭": {
        "context_hint": (
            "主角正在照顾家庭、打理内务。"
            "请生成与此路线相关的NPC，例如：邻家主君（女性，隔壁邻居的女主人）、"
            "夫郎的旧友（男性，夫郎以前的朋友）、家族长辈（女性，族中有威望的姑姑/婶婶）。"
        ),
        "archetypes": ["邻家主君", "夫郎旧友", "家族长辈"],
    },
    "讨好上官": {
        "context_hint": (
            "主角正在讨好上官、经营仕途关系。"
            "请生成与此路线相关的NPC，例如：上级官员（女性，有权势的上官）、"
            "上官的幕僚（女性，上官身边的心腹）、官场对手（女性，与主角争夺上官恩宠的同僚）。"
        ),
        "archetypes": ["上级官员", "上官幕僚", "官场对手"],
    },
}

# 开局 NPC 生成配置（根据主角出身）
STARTER_NPC_CONTEXT = {
    "寒门": (
        "主角出身寒门，第一代家主（祖宗），母父已故，孤身打拼。请生成2个与主角生活背景相关的NPC：\n"
        "1. 一个女性NPC：可以是邻家的女掌柜、乡学的先生、远房堂姊妹等；\n"
        "2. 一个NPC（性别自选）：可以是街坊邻居、幼时玩伴等。\n"
        "   若为男性，role 应体现本人身份（如'邻家''街坊'），position 应描述本人而非其母亲的职业（如'邻家少年''街坊之男'），"
        "不可让男性NPC的 role/position 看起来像本人在从事外事职业。\n"
        "⚠ 性别规则提醒：所有外事职业（掌柜、伙计、帮工、里正、郎中、师傅等）必须是女性；男性只能从事内务相关（丫鬟、乳父等）或无业。\n"
        "NPC 需与主角有合理的关系纽带，不能凭空出现。注意：主角母父已不在世，不要生成与母父相关的NPC。"
    ),
    "农家": (
        "主角出身农家，第一代家主（祖宗），母父已故，孤身打拼。请生成2个与主角生活背景相关的NPC：\n"
        "1. 一个女性NPC：可以是村中里正、远房堂姨母、附近镇上的掌柜等；\n"
        "2. 一个NPC（性别自选）：可以是同村的发小、隔壁田庄的人等。\n"
        "   若为男性，role 应体现本人身份（如'邻家''村中'），position 应描述本人而非其母亲的职业（如'同村少年''田庄主父之男儿'），"
        "不可让男性NPC的 role/position 看起来像本人在从事外事职业。\n"
        "⚠ 性别规则提醒：所有外事职业（掌柜、伙计、帮工、里正、郎中、师傅等）必须是女性；男性只能从事内务相关（丫鬟、乳父等）或无业。\n"
        "NPC 需与主角有合理的关系纽带，不能凭空出现。注意：主角母父已不在世，不要生成与母父相关的NPC。"
    ),
    "商户": (
        "主角出身商户，第一代家主（祖宗），母父已故，继承了一间小铺面。请生成2个与主角生活背景相关的NPC：\n"
        "1. 一个女性NPC：可以是铺子上的老掌柜、同行的竞争对手、远房堂姊妹等；\n"
        "2. 一个NPC（性别自选）：可以是邻铺主人的男儿、街坊少年等。\n"
        "   若为男性，role 应体现本人身份（如'邻家''街坊'），position 应描述本人而非其母亲的职业（如'主父之男儿''待字闺中的邻家少年'），"
        "不可让男性NPC的 role/position 看起来像本人在从事外事职业（伙计、帮工、掌柜等属于女性职业）。\n"
        "⚠ 性别规则提醒：所有外事职业（掌柜、伙计、帮工、里正、郎中、师傅等）必须是女性；男性只能从事内务相关（丫鬟、乳父等）或无业。\n"
        "NPC 需与主角有合理的关系纽带，不能凭空出现。注意：主角母父已不在世，不要生成与母父相关的NPC。"
    ),
}



SYSTEM_PROMPT_NPC_ACTION = (
    "你是一个架空古代「女尊男卑」世界的 NPC 行为生成器。\n"
    "根据以下NPC的状态和处境，生成它们在本回合的自主行动。\n\n"
    + WORLD_RULES_CORE +
    """
## NPC 行为生成规则

1. 每个NPC生成1个行动，行动要符合其性格、身份、年龄、当前处境
2. 行动之间可以互相影响（如两个NPC的关系变化）
3. 行动结果可能对主角产生间接影响（用 impact_on_protagonist 标注）
4. 男性NPC的行动范围：后宅内务、社交、艺术、养育子嗣、亲戚走动等
5. 女性NPC的行动范围：仕途、军务、商业、政治、社交、巡视等
6. NPC行动应推进其个人故事线，避免重复或无意义行为
7. 如果NPC间有矛盾或盟友关系，行动应体现这种动态
8. action_narrative 限制2-3句话，简洁有力
9. ⚠ 这些NPC不在主叙事的场景中。它们在别处独立行动，不得出现在主叙事已描写的场景里
10. NPC行为应参考"行为倾向"提示，但不必完全受限——偶尔的意外行为更有趣
11. ⚠ 说亲/牵线规则：若主角已有正夫，媒人/亲友类NPC不可再提议说正夫；如仍要说亲，只能提议纳侍（侧夫、庶夫等低位份），并须在叙事中明确说明纳侍而非正夫。若主角未婚，方可说正夫之亲

## 输出JSON格式

```json
{
  "npc_actions": [
    {
      "npc_name": "张大人",
      "action_summary": "在朝堂上弹劾了李侍郎",
      "action_narrative": "张大人联合数名御史，在朝会上弹劾李侍郎贪墨军饷。一时间朝堂哗然，皇帝命三司会审。",
      "attribute_changes": {"affinity": -5},
      "impact_on_protagonist": "主角的上官被弹劾，可能波及主角",
      "new_plotline": null,
      "mood": "determined"
    }
  ]
}
```

## 重要
- 所有字符串用英文双引号
- 叙事中的对话和引用请用中文双引号（"…"），不要用英文单引号
- 数值用阿拉伯数字
- 无新剧情线时 new_plotline 写 null
- attribute_changes 的 affinity 表示对主角好感变化（-10~+10），health变化（-15~+5）
- mood 可选：content, worried, angry, scheming, grieving, hopeful, determined, neutral
"""
)


def build_npc_action_prompt(db: GameDB, selected_npcs: list[dict],
                           narrative_summary: str = "") -> list[dict]:
    """
    构建 NPC 自主行为的 API 调用消息。
    
    Args:
        db: 数据库
        selected_npcs: select_active_npcs 返回的列表，每项含 npc 和 score
        narrative_summary: 主叙事摘要（防止NPC行为与主叙事矛盾）
    
    Returns:
        API 消息列表
    """
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    plotlines = db.get_active_plotlines()
    household = db.get_household()
    
    # R8-fix#11: 注入主角婚姻状态，NPC行为需感知后宅情况
    spouses = db.get_spouses(alive=True)
    if spouses:
        spouse_lines = [f"{s.rank}·{s.name}（好感{s.affection}）" for s in spouses]
        has_zhengfu = any(s.rank == "正夫" for s in spouses)
        spouse_info = "后宅夫侍：" + "、".join(spouse_lines)
        if has_zhengfu:
            spouse_info += "\n⚠ 主角已有正夫。如有NPC说亲/牵线，只能提议纳侍（侧夫、庶夫等），不可再议正夫。"
    else:
        spouse_info = "婚姻状态：未婚"
    
    # ── 构建NPC状态描述 + 性格行为提示 ──
    npc_descs = []
    for item in selected_npcs:
        npc = item["npc"]
        dormant = item.get("dormant_turns", 0)
        in_plotline = item.get("in_plotline", False)
        
        desc = (
            f"【{npc.name}】{npc.sex}，{npc.age}岁，{npc.role or '无特定身份'}\n"
            f"  与主角关系：{npc.relation_to_protagonist or '一般'}\n"
            f"  性格：{npc.personality or '未知'}\n"
            f"  好感度：{npc.affinity}（对主角）\n"
            f"  健康：{npc.health or 80}\n"
            f"  已沉寂{dormant}回合未出场"
        )
        if npc.notes:
            notes = npc.notes.strip()
            if len(notes) > 200:
                notes = notes[-200:]
            desc += f"\n  近况：{notes}"
        if in_plotline:
            desc += "\n  ★ 有活跃剧情线涉及此人"
        
        # Week 5: 性格驱动行为提示
        behavior_hint = _get_personality_behavior_hint(npc)
        if behavior_hint:
            desc += f"\n  💡 行为倾向：{behavior_hint}"
        
        npc_descs.append(desc)
    
    npc_block = "\n\n".join(npc_descs)
    
    # ── 剧情线简况 ──
    plotline_block = ""
    if plotlines:
        pl_lines = []
        for pl in plotlines[:5]:
            chars = pl.involved_characters or ""
            pl_lines.append(
                f"- 【{pl.title}】{pl.description}（优先级{pl.priority}，"
                f"涉及：{chars}）"
            )
        plotline_block = "## 当前活跃剧情线\n" + "\n".join(pl_lines)
    
    # ── Week 5: 主叙事摘要（防矛盾）──
    narrative_block = ""
    if narrative_summary:
        narrative_block = (
            f"## ⚠ 本回合主叙事摘要（NPC行为不得与以下内容矛盾）\n"
            f"{narrative_summary}\n"
            f"注意：以上NPC不在主叙事场景中，它们在其他地方独立行动。"
        )
    
    user_message = f"""## 当前时间
{meta.dynasty_name}·{meta.era_name}{meta.current_year}年·{meta.current_season}（第{meta.current_turn}回合）

## 主角概况
{protagonist.name}，{protagonist.age}岁，{protagonist.career_path or '未入仕'}·{protagonist.career_rank or '无品级'}
权势{protagonist.power}，名声{protagonist.reputation}
后宅稳定度：{household.stability if household else '未知'}
{spouse_info}

{narrative_block}

## 本回合需推进的NPC
{npc_block}

{plotline_block}

请为以上每个NPC各生成1个自主行动。严格输出JSON格式。
"""
    
    return [
        {"role": "system", "content": SYSTEM_PROMPT_NPC_ACTION},
        {"role": "user", "content": user_message},
    ]


# ═══════════════════════════════════════════
# Week 5: 性格驱动行为提示
# ═══════════════════════════════════════════

# 性格关键词 → 行为倾向映射
_PERSONALITY_BEHAVIOR_MAP = {
    # 正面性格
    "刚正": "倾向揭发不法、直言进谏、拒绝贿赂",
    "仁慈": "倾向施恩、调停纷争、帮助弱者",
    "多谋": "倾向暗中布局、收集情报、设置后手",
    "豪爽": "倾向结交新友、大方赠礼、仗义执言",
    "温柔": "倾向照顾家人、化解矛盾、默默支持",
    "贤惠": "倾向操持家务、教导子嗣、维护和谐",
    "忠诚": "倾向坚守承诺、保护主人、拒绝利诱",
    "机敏": "倾向察言观色、灵活应变、提前预判",
    # 负面性格
    "阴险": "倾向暗算对手、散布谣言、拉拢打压",
    "贪婪": "倾向谋取私利、中饱私囊、索要好处",
    "善妒": "倾向嫉妒他人、挑拨离间、暗中使绊",
    "懦弱": "倾向退缩逃避、依附强者、随波逐流",
    "暴躁": "倾向冲动行事、当面冲突、难以忍耐",
    "狠辣": "倾向果断清除异己、不择手段、心狠手辣",
}


def _get_personality_behavior_hint(npc) -> str:
    """根据NPC性格生成行为倾向提示"""
    personality = npc.personality or ""
    hints = []
    
    for keyword, behavior in _PERSONALITY_BEHAVIOR_MAP.items():
        if keyword in personality:
            hints.append(behavior)
    
    # 基于好感度的额外提示
    if (npc.affinity or 50) <= 20:
        hints.append("对主角怀有敌意，可能暗中作对")
    elif (npc.affinity or 50) >= 85:
        hints.append("对主角极为忠心，可能主动为主角办事")
    
    # 基于年龄
    if npc.age and npc.age >= 60:
        hints.append("年事已高，行动力有限，但经验丰富")
    elif npc.age and npc.age <= 18:
        hints.append("年纪尚轻，行为冲动但充满活力")
    
    return "；".join(hints[:3]) if hints else ""


# ═══════════════════════════════════════════
# Phase 3-B: 复杂剧情推演 Prompt
# ═══════════════════════════════════════════

