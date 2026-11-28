"""
Prompt 模块 — 将原 context_builder.py 拆分为职责单一的子模块

模块结构：
  world_rules.py         — 核心世界观规则（所有 Prompt 共享）
  context_utils.py       — 状态快照、事件检索等共享工具函数
  narrative_prompts.py   — 回合叙事 Prompt
  init_prompts.py        — 开局初始化 Prompt + 随机约束
  npc_prompts.py         — NPC 生成 + NPC 自主行为 Prompt
  succession_prompts.py  — 传承 + 冲突 Prompt
  reasoning_prompts.py   — 复杂剧情推演 Prompt
"""
