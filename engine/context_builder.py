"""
上下文构建器 — 门面模块（Facade）

原 1988 行代码已拆分到 prompts/ 目录下的 7 个子模块。
本文件仅做 re-export，保持所有现有 import 路径不变。

子模块对应关系：
  prompts/world_rules.py         → WORLD_RULES_CORE
  prompts/context_utils.py       → generate_state_snapshot, format_turn_result, ...
  prompts/narrative_prompts.py   → SYSTEM_PROMPT_NARRATIVE, build_narrative_prompt
  prompts/init_prompts.py        → SYSTEM_PROMPT_INIT, build_init_prompt
  prompts/npc_prompts.py         → SYSTEM_PROMPT_NPC, build_npc_prompt, NPC_TRIGGER_MAP, ...
  prompts/succession_prompts.py  → SYSTEM_PROMPT_SUCCESSION, build_succession_prompt, ...
  prompts/reasoning_prompts.py   → SYSTEM_PROMPT_REASONING, build_complex_reasoning_prompt
"""

# ── 世界观规则 ──
from prompts.world_rules import WORLD_RULES_CORE

# ── 共享工具函数 ──
from prompts.context_utils import (
    generate_state_snapshot,
    format_turn_result,
    retrieve_relevant_events,
    select_npcs_for_update,
    get_active_plotlines_text,
)

# ── 回合叙事 ──
from prompts.narrative_prompts import (
    SYSTEM_PROMPT_NARRATIVE,
    build_narrative_prompt,
)

# ── 开局初始化 ──
from prompts.init_prompts import (
    SYSTEM_PROMPT_INIT,
    build_init_prompt,
)

# ── NPC 生成 & 自主行为 ──
from prompts.npc_prompts import (
    SYSTEM_PROMPT_NPC,
    build_npc_prompt,
    build_batch_npc_prompt,
    NPC_TRIGGER_MAP,
    STARTER_NPC_CONTEXT,
    SYSTEM_PROMPT_NPC_ACTION,
    build_npc_action_prompt,
)

# ── 传承 & 冲突 ──
from prompts.succession_prompts import (
    SYSTEM_PROMPT_SUCCESSION,
    build_succession_prompt,
    SYSTEM_PROMPT_CONFLICT,
    build_conflict_prompt,
    build_post_succession_spouse_prompt,
)

# ── 复杂推演 ──
from prompts.reasoning_prompts import (
    SYSTEM_PROMPT_REASONING,
    build_complex_reasoning_prompt,
)

# ── 暴露所有公开符号 ──
__all__ = [
    'WORLD_RULES_CORE',
    'generate_state_snapshot', 'format_turn_result',
    'retrieve_relevant_events', 'select_npcs_for_update',
    'get_active_plotlines_text',
    'SYSTEM_PROMPT_NARRATIVE', 'build_narrative_prompt',
    'SYSTEM_PROMPT_INIT', 'build_init_prompt',
    'SYSTEM_PROMPT_NPC', 'build_npc_prompt', 'build_batch_npc_prompt',
    'NPC_TRIGGER_MAP', 'STARTER_NPC_CONTEXT',
    'SYSTEM_PROMPT_NPC_ACTION', 'build_npc_action_prompt',
    'SYSTEM_PROMPT_SUCCESSION', 'build_succession_prompt',
    'SYSTEM_PROMPT_CONFLICT', 'build_conflict_prompt',
    'build_post_succession_spouse_prompt',
    'SYSTEM_PROMPT_REASONING', 'build_complex_reasoning_prompt',
]
