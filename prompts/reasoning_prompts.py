"""
复杂剧情推演 Prompt
"""

from engine.database import GameDB
from prompts.world_rules import WORLD_RULES_CORE


SYSTEM_PROMPT_REASONING = (
    "你是一个架空古代「女尊男卑」世界的剧情推演引擎。\n"
    "你需要对给定的复杂剧情线进行深度推演，生成合理的发展方向和后果。\n\n"
    + WORLD_RULES_CORE +
    """
## 推演规则

1. 基于人物性格、能力、关系和当前局势进行合理推演
2. 推演结果应制造戏剧冲突，但不能脱离逻辑
3. 推演可能导致：剧情升级、分支、解决、或连锁反应
4. 必须考虑各方人物的立场和动机
5. 推演结果对主角应有直接或间接影响

## 输出JSON格式

```json
{
  "reasoning_summary": "一句话总结推演结论",
  "plotline_resolution": {
    "title": "原剧情线标题",
    "new_status": "escalated/resolved/failed",
    "resolution_text": "推演结果叙述（2-3句话）"
  },
  "new_branches": [
    {
      "title": "新分支剧情线标题",
      "description": "描述",
      "priority": 6,
      "involved_characters": "角色A、角色B"
    }
  ],
  "npc_consequences": [
    {
      "npc_name": "某NPC",
      "affinity_change": -5,
      "role_change": ""
    }
  ],
  "protagonist_impact": "对主角的影响描述（定性描述，禁止写具体数值）",
  "dynasty_impact": {},
  "next_turn_hint": "下回合可能发生什么的提示"
}
```

## 重要
- 所有字符串用英文双引号，数值用阿拉伯数字
- new_status 只能是 escalated / resolved / failed 三选一
- new_branches 最多2个，不一定要有
- npc_consequences 只改动有必要的NPC
- dynasty_impact 可含 court_status/economy_status/military_status
- ⚠ protagonist_impact **只写定性描述**（如"名声因争议而波动""健康因操劳可能下降""仕途前景因此受阻"），**绝对禁止写具体数值**（如"名声升至75""权势增至25"）。具体数值变化由叙事系统的 stat_changes 控制，推演无权决定数值。
"""
)


def build_complex_reasoning_prompt(db: GameDB,
                                   trigger_plotline: dict,
                                   trigger_reason: str) -> list[dict]:
    """
    构建复杂剧情推演的 API 调用消息。
    
    Args:
        db: 数据库
        trigger_plotline: get_reasoning_trigger_plotline 返回的 dict
        trigger_reason: 触发原因文字
    
    Returns:
        API 消息列表
    """
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    household = db.get_household()
    
    # ── 涉及角色详情 ──
    involved_chars = trigger_plotline.get("involved_characters", "")
    char_details = []
    if involved_chars:
        char_names = set()
        try:
            import json as _json
            names = _json.loads(involved_chars)
            if isinstance(names, list):
                char_names = set(str(n) for n in names)
        except Exception:
            char_names = set(c.strip() for c in involved_chars.split("，"))
        
        npcs = db.get_npcs(alive=True)
        for npc in npcs:
            if npc.name in char_names:
                char_details.append(
                    f"- {npc.name}（{npc.sex}，{npc.age}岁，{npc.role}）："
                    f"性格{npc.personality}，好感{npc.affinity}，"
                    f"近况：{(npc.notes or '无')[-150:]}"
                )
    
    char_block = "\n".join(char_details) if char_details else "（无特定角色详情）"
    
    # ── 近期事件 ──
    recent_events = db.get_recent_events(last_n_turns=3)
    event_lines = []
    for ev in recent_events[:8]:
        event_lines.append(f"- {ev.title}：{ev.description[:80]}")
    events_block = "\n".join(event_lines) if event_lines else "（无近期事件）"
    
    user_message = f"""## 推演触发
触发原因：{trigger_reason}
时间：{meta.dynasty_name}·{meta.era_name}{meta.current_year}年（第{meta.current_turn}回合）

## 核心剧情线
【{trigger_plotline['title']}】{trigger_plotline['description']}
优先级：{trigger_plotline['priority']}，已持续{trigger_plotline.get('age_turns', 0)}回合
备注：{trigger_plotline.get('notes', '无')}

## 涉及角色
{char_block}

## 主角状态（仅供推演参考，推演结果不应包含具体数值预测）
{protagonist.name}，{protagonist.age}岁，{protagonist.career_path or '未入仕'}
权势{protagonist.power}，名声{protagonist.reputation}，健康{protagonist.health}
后宅稳定度：{household.stability if household else '未知'}

## 近期事件
{events_block}

请对核心剧情线进行深度推演。protagonist_impact 只写定性影响（如"名声因此事受损""仕途前景更加明朗"），不写具体数值。严格输出JSON格式。
"""
    
    return [
        {"role": "system", "content": SYSTEM_PROMPT_REASONING},
        {"role": "user", "content": user_message},
    ]
