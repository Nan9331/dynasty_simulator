"""
传承 & 冲突 Prompt
"""

from engine.database import GameDB
from prompts.world_rules import WORLD_RULES_CORE
from prompts.npc_prompts import build_batch_npc_prompt


SYSTEM_PROMPT_SUCCESSION = (
    "你是一个架空古代「女尊男卑」世界的叙事生成器，正在生成一段代际传承叙事。\n\n"
    + WORLD_RULES_CORE +
    """
## 你的任务
生成一段代际传承的叙事，包括：
1. 传承仪式/丧礼的描写（如是死亡则为丧礼，如是退位则为禅让仪式）
2. 新家主继位的场景描写
3. 新家主面临的挑战和机遇
4. 新一代的初始选项

## 输出格式（严格 JSON）
{
  "succession_narrative": "传承叙事正文（300-500字，描写传承仪式、新旧交替的场景，要有情感深度）",
  "new_era_narrative": "新时代开篇叙事（200-400字，描写新家主继位后的局面、面临的挑战）",
  "national_events": [
    {"title": "事件标题", "description": "同时期发生的国家大事，1-2条"}
  ],
  "family_events": [
    {"title": "事件标题", "description": "传承过程中的家族事件", "consequences": "影响"}
  ],
  "options": [
    {
      "label": "A",
      "title": "新家主的第一个重要选择",
      "description": "详细描述",
      "risk": "可能的风险",
      "reward": "可能的收益",
      "category": "选择类别关键词"
    }
  ],
  "dynasty_update": {
    "court_change": "朝堂可能在传承期间有变化",
    "economy_change": "",
    "military_change": ""
  },
  "attr_desc_updates": {
    "appearance_desc": "新主角的外貌描述（必填，≤15字）",
    "intelligence_desc": "新主角的智慧描述（必填，≤15字）",
    "leadership_desc": "新主角的统率描述（必填，≤15字）",
    "martial_desc": "新主角的武力描述（必填，≤15字）",
    "worldliness_desc": "新主角的世故描述（必填，≤15字）",
    "reputation_desc": "新主角的名声描述（必填，≤15字）",
    "power_desc": "新主角的权势描述（必填，≤15字）"
  },
  "narrative_summary": "传承概括（一句话，如'第二代家主陆承瑶继位'）",
  "plotline_updates": [
    {
      "action": "new",
      "title": "新家主的主线剧情标题",
      "description": "新家主面临的首要挑战",
      "involved_characters": "相关人物",
      "priority": 8,
      "next_trigger_turn": 0
    }
  ]
}

## category 可选值
苦读诗书、尝试经商、习武练兵、专注公务、照顾家庭、拓展人脉、修身养性、冒险行动、谨慎行事、讨好上官、整顿后宅

## 写作要求
- attr_desc_updates 中所有7个描述字段都必须填写（新主角刚继位，需要完整的属性描述）
- 传承叙事应有情感深度：丧礼要有哀伤但不绝望，禅让要有庄重和期许
- 新时代叙事要点明新家主的独特挑战（与旧主角不同的处境）
- 选项要围绕新家主刚继位的核心问题：巩固地位/处理遗产/发展方向
- 文笔典雅，有古风韵味但不晦涩
- 如新家主尚未婚配，选项中应包含纳夫相关的选择
- 后宫位份不用带女字旁的字："妃"→"仪"，"嫔"→"使"，"妃嫔"→"仪使"
"""
)


def build_succession_prompt(db: GameDB, succession_summary: dict) -> list[dict]:
    """
    构建传承叙事的 API 调用消息。
    
    Args:
        db: 数据库实例
        succession_summary: execute_succession() 返回的摘要
    
    Returns:
        messages 列表，可直接传给 api.generate_narrative()
    """
    from engine.succession import build_succession_context
    
    context_text = build_succession_context(db, succession_summary)
    
    # 获取当前王朝状态
    dynasty = db.conn.execute("SELECT * FROM dynasty WHERE id=1").fetchone()
    dynasty_info = ""
    if dynasty:
        dynasty_info = (
            f"\n## 当前王朝状态\n"
            f"- 朝堂：{dynasty['court_status'] or '平稳'}\n"
            f"- 经济：{dynasty['economy_status'] or '正常'}\n"
            f"- 军情：{dynasty['military_status'] or '太平'}\n"
            f"- 皇帝：{dynasty['emperor_name'] or '不详'}（{dynasty['emperor_age'] or '?'}岁）\n"
        )
    
    # 检查新主角是否需要婚配
    new_protagonist = db.get_protagonist()
    spouses = db.get_spouses(alive=True)
    needs_marriage = len(spouses) == 0
    marriage_hint = ""
    if needs_marriage:
        marriage_hint = (
            "\n## 特别提示\n"
            "新家主尚未婚配，这是一个重要议题。选项中应至少有一个涉及"
            "纳夫/议亲的选择。新家主刚继位，纳正夫既是家族大事，也是巩固"
            "地位的手段。\n"
        )
    
    user_message = f"""{context_text}
{dynasty_info}
{marriage_hint}
请基于以上传承信息，生成传承叙事和新家主的开局内容。严格输出JSON格式。
"""
    
    return [
        {"role": "system", "content": SYSTEM_PROMPT_SUCCESSION},
        {"role": "user", "content": user_message},
    ]




SYSTEM_PROMPT_CONFLICT = (
    "你是一个架空古代「女尊男卑」世界的叙事生成器，正在生成一段传承夺权冲突的叙事。\n\n"
    + WORLD_RULES_CORE +
    """
## 你的任务
生成一段传承中的夺权冲突叙事，要紧张刺激、充满戏剧张力。

## 输出格式（严格 JSON）
{
  "conflict_narrative": "冲突叙事正文（200-400字，描写双方对峙、族中反应、紧张氛围）",
  "resolution_narrative": "冲突解决叙事（200-300字，根据玩家选择和结果描写解决过程）",
  "aftermath_narrative": "冲突后续（100-200字，描写冲突对家族的影响）",
  "family_events": [
    {"title": "事件标题", "description": "冲突相关事件", "consequences": "影响"}
  ]
}

## 写作要求
- 冲突描写要有张力，但不要过于血腥暴力
- 要体现女尊男卑世界的特色
- 角色的行为要符合其秉性
- 后宫位份不用带女字旁的字："妃"→"仪"，"嫔"→"使"
"""
)


def build_conflict_prompt(db: GameDB, conflict: dict,
                          resolution: dict) -> list[dict]:
    """
    构建夺权冲突叙事的 API 调用消息。
    
    Args:
        conflict: generate_succession_conflict 的返回值
        resolution: resolve_succession_conflict 的返回值
    """
    challenger = conflict["challenger"]
    designated = conflict["designated"]
    meta = db.get_game_meta()
    
    user_message = f"""## 传承冲突背景
时间：{meta.era_name}·{meta.current_year}年
冲突类型：{conflict['conflict_title']}——{conflict['conflict_description']}

## 对立双方
指定继承人：{designated['name']}（{designated['age']}岁，{'嫡出' if designated['is_legitimate'] else '庶出'}，秉性：{designated['trait']}，权势{designated['power']}，名声{designated['reputation']}）
挑战者：{challenger['name']}（{challenger['age']}岁，{'嫡出' if challenger['is_legitimate'] else '庶出'}，秉性：{challenger['trait']}，权势{challenger['power']}，名声{challenger['reputation']}）

## 冲突解决
玩家选择策略：{resolution['strategy_name']}
结果：{'成功' if resolution['success'] else '失败'}
成功率：{resolution['success_rate']:.0f}%
最终继承人：{'不变' if resolution['new_heir_id'] == designated['child_id'] else challenger['name'] + '夺权成功'}
挑战者结局：{resolution['challenger_fate']}
结果描述：{resolution['result_text']}

请基于以上信息，生成冲突叙事。严格输出JSON格式。
"""
    
    return [
        {"role": "system", "content": SYSTEM_PROMPT_CONFLICT},
        {"role": "user", "content": user_message},
    ]


# ═══════════════════════════════════════════
# Week 3: 传承后夫郎候选 Prompt
# ═══════════════════════════════════════════

def build_post_succession_spouse_prompt(db: GameDB) -> list[dict]:
    """
    构建传承后自动生成夫郎候选人的 API 调用消息。
    使用现有的 SYSTEM_PROMPT_NPC 但带上传承特定上下文。
    """
    from engine.succession import build_post_succession_spouse_context
    context = build_post_succession_spouse_context(db)
    return build_batch_npc_prompt(db, context, count=3)


