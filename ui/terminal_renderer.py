"""
终端渲染器 — 使用 Rich 库渲染游戏面板

面板由程序从数据库直接渲染，不经过 AI。
AI 只输出叙事文字，节省大量 token。
"""

import re
import shutil
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.columns import Columns
from rich.rule import Rule
from rich.tree import Tree
from rich import box

# 自动检测终端宽度，最小90、最大160
_terminal_width = max(90, min(160, shutil.get_terminal_size(fallback=(120, 40)).columns))
console = Console(width=_terminal_width)


# ── 属性分档默认描述（用于 reason 与 desc 重复时的兜底替换） ──
_ATTR_DEFAULT_DESCS = {
    "appearance": [(95, "倾国之姿"), (80, "容貌出众"), (60, "清秀端庄"), (40, "容貌平平"), (20, "相貌普通"), (0, "面容丑陋")],
    "intelligence": [(95, "经天纬地之才"), (80, "才思敏捷"), (60, "心思敏捷"), (40, "资质中等"), (20, "学业迟钝"), (0, "愚钝不堪")],
    "leadership": [(95, "雄才伟略"), (80, "统御有方"), (60, "初具领导风范"), (40, "统率一般"), (20, "尚未展露才能"), (0, "毫无统率之能")],
    "martial": [(95, "武艺超群"), (80, "武艺精湛"), (60, "身体强健"), (40, "体格尚可"), (20, "体格纤弱"), (0, "体弱多病")],
    "worldliness": [(95, "洞察秋毫"), (80, "老成持重"), (60, "通晓人情"), (40, "尚知进退"), (20, "涉世未深"), (0, "懵懂无知")],
    "reputation": [(95, "名满天下"), (80, "声名远播"), (60, "小有名气"), (40, "籍籍无名"), (20, "名声不佳"), (0, "声名狼藉")],
    "power": [(95, "权倾朝野"), (80, "位高权重"), (60, "渐有势力"), (40, "小有根基"), (20, "人微言轻"), (0, "微末之身")],
}

def _get_default_attr_desc(attr_key: str, value: int) -> str:
    """根据属性名和数值返回默认分档描述"""
    for threshold, desc in _ATTR_DEFAULT_DESCS.get(attr_key, []):
        if value >= threshold:
            return desc
    return ""


def _format_year(year: int) -> str:
    """将年份数字转为古风中文显示：1→元年，2→二年，11→十一年，100→一百年"""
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
    # 100+ fallback
    return f"{year}年"


def _fix_consort_terms(text: str) -> str:
    """将带女字旁的后宫称谓替换为女尊世界用词：妃→仪，嫔→使"""
    if not text:
        return text
    # "妃嫔"整词 → "仪使"
    text = text.replace("妃嫔", "仪使")
    # 具体封号：贵妃→贵仪, 贤妃→贤仪, 德妃→德仪, 淑妃→淑仪, 太妃→太仪 等
    text = re.sub(r'([贵贤德淑丽惠庄敬端太])妃', r'\1仪', text)
    # 剩余独立的"妃" → "仪"
    text = text.replace("妃", "仪")
    # 嫔 → 使（如"贵嫔"→"贵使"、"淑嫔"→"淑使"）
    text = text.replace("嫔", "使")
    return text


def _ensure_title_colon(text: str, title: str) -> str:
    """确保文本以 'Title：Content' 格式开头，补全缺失的冒号。
    
    处理以下情况：
    - "太后孙氏，66岁..." → "太后：孙氏，66岁..."
    - "太后：孙氏，66岁..." → 不变
    - "太皇太后已逝" → "太皇太后：已逝"
    - "太皇太后：已逝" → 不变
    """
    if not text or not title:
        return text
    # 已经有冒号的情况（中文或英文冒号）
    colon_pattern = re.compile(rf'^{re.escape(title)}\s*[：:]')
    if colon_pattern.match(text):
        # 统一用中文冒号
        return re.sub(rf'^({re.escape(title)})\s*[：:]', rf'\1：', text)
    # 没有冒号，在title后插入冒号
    if text.startswith(title):
        content = text[len(title):].strip()
        # 去掉开头可能的逗号
        if content and content[0] in '，,':
            content = content[1:].strip()
        return f"{title}：{content}"
    # text不以title开头，加上title前缀
    return f"{title}：{text}"


def _render_candidate_desc(console, desc: str, indent: str):
    """fix#3: 渲染多行候选人信息卡片，不同类型的行用不同颜色"""
    for line in desc.split("\n"):
        line = line.strip()
        if not line:
            continue
        # 联姻优劣势用醒目颜色
        if line.startswith("✦ "):
            console.print(f"{indent}   [green]{line}[/green]")
        elif line.startswith("⚠ "):
            console.print(f"{indent}   [yellow]{line}[/yellow]")
        elif line.startswith("特长："):
            console.print(f"{indent}   [cyan]{line}[/cyan]")
        elif "聘礼" in line or "陪嫁" in line:
            console.print(f"{indent}   [magenta]{line}[/magenta]")
        else:
            console.print(f"{indent}   [dim]{line}[/dim]")


def render_turn(db, turn_result, narrative: dict, show_cost: bool = False, api_client=None):
    """渲染完整的回合输出"""
    meta = db.get_game_meta()
    
    console.print()
    
    # ═══ 标题栏 ═══
    year_str = _format_year(meta.current_year)
    title = (
        f"🏯 {meta.dynasty_name}·{meta.era_name}{year_str}·{meta.current_season} "
        f"（第{meta.current_turn}回合）"
    )
    console.print(Panel(title, style="bold cyan", box=box.DOUBLE))
    
    # ═══ 王朝概况 ═══
    render_dynasty(db)
    
    # ═══ P3-C: 本回合王朝大事 ═══
    dynasty_events = getattr(turn_result, 'dynasty_events', [])
    if dynasty_events:
        _render_dynasty_events(dynasty_events)
    
    # ═══ 主角面板 ═══
    render_protagonist(db, turn_result)
    
    # ═══ 家族状态 ═══
    render_family(db)
    
    # ═══ 家族谱系 ═══
    render_family_tree(db)
    
    # ═══ 后宅详情 ═══
    render_household(db)
    
    # ═══ 子嗣列表 ═══
    render_children(db)
    
    # ═══ 关系图谱 ═══
    render_relationships(db)
    
    # ═══ AI 叙事部分 ═══
    console.print()
    
    # 全国大事件
    national = narrative.get("national_events", [])
    if national:
        console.print(Rule("🌍 全国大事件", style="yellow"))
        for evt in national:
            console.print(f"  📜 [bold]{evt.get('title', '')}[/bold]")
            console.print(f"     {evt.get('description', '')}")
        console.print()
    
    # 家族小事件
    family = narrative.get("family_events", [])
    if family:
        console.print(Rule("🏘️ 家族小事件", style="green"))
        for i, evt in enumerate(family, 1):
            console.print(f"  {i}. [bold]{evt.get('title', '')}[/bold]")
            console.print(f"     {evt.get('description', '')}")
            if evt.get("consequences"):
                console.print(f"     [dim]→ {evt['consequences']}[/dim]")
        console.print()
    
    # NPC 动态
    npc_updates = narrative.get("npc_updates", [])
    if npc_updates:
        console.print(Rule("👥 NPC 动态", style="magenta"))
        for npc in npc_updates:
            console.print(f"  • [bold]{npc.get('name', '')}[/bold]：{npc.get('event', '')}")
        console.print()
    
    # P3-B: NPC 自主行为（第二次 API 调用的结果）
    npc_action_narrative = getattr(turn_result, 'npc_action_narrative', {})
    if npc_action_narrative:
        _render_npc_self_actions(npc_action_narrative)
    
    # P4-A fix7: 合并剧情线变动 + 复杂推演结果
    plotline_messages = getattr(turn_result, 'plotline_messages', [])
    reasoning_results = getattr(turn_result, 'reasoning_results', [])
    all_plotline_msgs = plotline_messages + reasoning_results
    if all_plotline_msgs:
        _render_reasoning_results(all_plotline_msgs)
    
    # 选项
    options = narrative.get("options", [])
    if options:
        console.print(Rule("🎯 本回合事件与选项", style="red"))
        # P5-A fix8: 选项引导语（优先从 narrative，回退到 DB）
        options_ctx = narrative.get("options_context", "")
        if not options_ctx:
            meta = db.get_game_meta()
            options_ctx = meta.options_context
        if options_ctx:
            console.print(f"  [italic]{options_ctx}[/italic]")
            console.print()
        for opt in options:
            label = opt.get("label", "?")
            title = opt.get("title", "")
            desc = opt.get("description", "")
            risk = opt.get("risk", "")
            reward = opt.get("reward", "")
            
            # 子选项额外缩进，显示更紧凑
            is_sub = opt.get("is_sub_option", False) or "-" in str(label)
            indent = "     " if is_sub else "  "
            
            console.print(f"{indent}[bold red]{label}[/bold red]. [bold]{title}[/bold]")
            if is_sub:
                # P5-A fix6a + fix#3: 子选项显示丰富的候选人信息卡片
                if desc:
                    _render_candidate_desc(console, desc, indent)
            else:
                # 主选项显示完整描述
                console.print(f"{indent}   {desc}")
                console.print(f"{indent}   [yellow]⚠ {risk}[/yellow] | [green]✦ {reward}[/green]")
            console.print()
    
    # API 成本（可选）
    if show_cost and api_client:
        summary = api_client.get_cost_summary()
        console.print(
            f"[dim]📊 API: {summary['total_calls']}次调用 | "
            f"缓存命中率{summary['cache_hit_rate']} | "
            f"累计{summary['estimated_cost_rmb']}[/dim]"
        )
    
    # Phase 3: 传承触发提示
    succession = getattr(turn_result, 'succession_trigger', '')
    if succession == "death":
        console.print()
        console.print(Panel(
            "[bold red]主角已故[/bold red]\n\n"
            "家族将迎来新一代掌权者。\n"
            "输入 [bold]heir[/bold] 查看继承人候选，或等待自动传承。",
            title="⚰️ 代际传承",
            border_style="red",
        ))
    elif succession == "abdication":
        console.print()
        console.print(
            "[yellow]💡 主角已年过半百，可考虑传位。"
            "输入 [bold]heir[/bold] 查看继承人，或 [bold]tree[/bold] 查看族谱。[/yellow]"
        )


def _parse_per_person_status(status_str: str) -> dict[str, str]:
    """
    R8-fix#2: 将合并的近况字符串解析为 {标识符: 近况} 字典。
    
    支持格式：
      "周氏：精神矍铄；吴氏：卧病在床"  → {"周氏": "精神矍铄", "吴氏": "卧病在床"}
      "大皇子：入学读书；二皇子：角力更甚" → {"大皇子": "入学读书", "二皇子": "角力更甚"}
      "精神矍铄，关注朝政"                → {} (无法按人拆分，返回空dict)
    """
    if not status_str or not status_str.strip():
        return {}
    
    result = {}
    # 按分号拆分
    parts = [p.strip() for p in re.split(r'[；;]', status_str) if p.strip()]
    
    for part in parts:
        # 尝试匹配 "X氏：内容" 或 "称号：内容"
        m = re.match(r'^([^：:]{1,10})[：:]\s*(.+)$', part)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            if val:
                result[key] = val
    
    return result


def _extract_surname_from_line(info_line: str) -> str | None:
    """
    R8-fix#2: 从太后信息行提取姓氏（不含"氏"字）。
    
    "太后：周氏 (62岁) | ..."  → "周"
    "太皇太后：已逝"           → None
    """
    m = re.search(r'([^\s|,，:：()（）]{1,3})氏', info_line)
    return m.group(1) if m else None


def _format_dowager_line(raw: str, title: str = "太后") -> str:
    """
    P4A-fix1: 将太后/太皇太后信息重格式化为统一的 | 分隔格式。
    
    无论 AI 输出逗号分隔、| 分隔还是混合格式，都统一为：
        太后：X氏 (XX岁) | 性格描述 | 能力:XX | 健康:XX | 母家:XX
    
    对于"已逝""已薨"等特殊状态，保持原样不解析。
    """
    if not raw:
        return raw
    
    # 去掉标题前缀（如果有），只保留内容部分
    content = raw
    for prefix_pat in [f"{title}：", f"{title}:"]:
        if content.startswith(prefix_pat):
            content = content[len(prefix_pat):].strip()
            break
    
    # 特殊状态直接返回
    if any(kw in content for kw in ("已逝", "已故", "已薨", "已崩", "无")):
        return f"{title}：{content}"
    
    # 尝试提取各字段
    # 姓氏：X氏（1-3字+氏）
    name_match = re.search(r'([^\s|,，:：()（）]+氏)', content)
    name = name_match.group(1) if name_match else None
    
    # 年龄：XX岁 或 (XX岁)
    age_match = re.search(r'(\d+)\s*岁', content)
    age = age_match.group(1) if age_match else None
    
    # 能力分数：能力:XX 或 能力：XX 或 能力XX 或 (能力分数XX)
    ability_match = re.search(r'能力[：:\s]*(\d+)', content)
    ability = ability_match.group(1) if ability_match else None
    
    # 健康分数：健康:XX 或 健康：XX
    health_match = re.search(r'健康[：:\s]*(\d+)', content)
    health = health_match.group(1) if health_match else None
    
    # 母家/出身：母家:XX 或 母家XX
    family_match = re.search(r'母家[：:\s]*([^\s|,，;；]+)', content)
    family = family_match.group(1) if family_match else None
    
    # 性格描述：排除掉已提取的字段后，剩余的短语
    # 先用 | 或逗号分割所有片段
    fragments = re.split(r'[|,，]', content)
    personality = None
    _skip_patterns = re.compile(r'(氏|\d+岁|能力|健康|母家|出身)')
    for frag in fragments:
        frag = frag.strip()
        if frag and not _skip_patterns.search(frag) and len(frag) >= 2:
            # 去掉括号内容
            frag_clean = re.sub(r'[()（）]', '', frag).strip()
            if frag_clean and len(frag_clean) >= 2:
                personality = frag_clean
                break
    
    # 如果连姓氏都没提取到，说明格式完全不匹配，原样返回
    if not name:
        return f"{title}：{content}"
    
    # 重新拼接为标准格式
    parts = []
    if age:
        parts.append(f"{name} ({age}岁)")
    else:
        parts.append(name)
    if personality:
        parts.append(personality)
    if ability:
        parts.append(f"能力:{ability}")
    if health:
        parts.append(f"健康:{health}")
    if family:
        parts.append(f"母家:{family}")
    
    return f"{title}：{' | '.join(parts)}"


def render_dynasty(db):
    """渲染王朝概况"""
    dynasty = db.get_dynasty()
    meta = db.get_game_meta()
    
    table = Table(
        title="🏛️ 王朝概况",
        show_header=False,
        box=box.ROUNDED,
        border_style="blue",
        min_width=60,
        width=min(_terminal_width - 2, 140),  # 留出边距，最大不超过140
    )
    table.add_column("项目", style="cyan", width=12, no_wrap=True)
    table.add_column("内容", style="white", no_wrap=False, overflow="fold")
    
    # 国号、年号分行显示，国号不加"朝"
    table.add_row("国号", meta.dynasty_name)
    table.add_row("年号", meta.era_name)
    table.add_row("朝堂", dynasty.court_status)
    table.add_row("经济", dynasty.economy_status)
    table.add_row("军情", dynasty.military_status)
    table.add_row("文化", dynasty.culture_status)
    
    # 皇帝：姓名 (年龄) | 性格 | 能力描述 (能力:XX) | 健康:XX
    emperor_parts = [f"{dynasty.emperor_name} ({dynasty.emperor_age}岁)"]
    if dynasty.emperor_personality:
        emperor_parts.append(dynasty.emperor_personality)
    if dynasty.emperor_ability:
        ability_score = getattr(dynasty, 'emperor_ability_score', 0)
        if ability_score:
            emperor_parts.append(f"{dynasty.emperor_ability} (能力:{ability_score})")
        else:
            emperor_parts.append(dynasty.emperor_ability)
    emperor_parts.append(f"健康:{dynasty.emperor_health}")
    table.add_row("在位皇帝", " | ".join(emperor_parts))
    
    # fix#5: 皇帝近况
    emperor_status = getattr(dynasty, 'emperor_status', '') or ''
    if emperor_status.strip():
        table.add_row("", f"  └─ 近况：{emperor_status.strip()}")
    
    # 皇室概况 — 按长幼尊卑排序：太皇太后 → 太后 → 皇后 → 皇嗣
    royal_lines = []
    
    # ① 太后/太皇太后（先于皇后）
    # R8-fix#2: 每位太后的近况紧跟在她的属性行下方
    dowager_status_raw = getattr(dynasty, 'dowager_status', '') or ''
    dowager_status_map = _parse_per_person_status(dowager_status_raw.strip())
    matched_status_keys = set()  # 已配对的key
    
    if dynasty.dowager_info:
        info = _fix_consort_terms(dynasty.dowager_info)
        parts = [p.strip() for p in re.split(r'[；;]', info) if p.strip()]
        
        grand_dowager_lines = []  # [(formatted_line, surname)]
        dowager_lines = []
        other_lines = []
        
        _NEVER_EXISTED_KEYWORDS = ("无", "不存在")
        
        for p in parts:
            title_part = p.split("：")[-1].strip() if "：" in p else p.split(":")[-1].strip() if ":" in p else p
            if any(title_part == kw or title_part.startswith(kw) for kw in _NEVER_EXISTED_KEYWORDS):
                continue
            
            surname = _extract_surname_from_line(p)
            
            if "太皇太后" in p:
                grand_dowager_lines.append((_format_dowager_line(p, "太皇太后"), surname))
            elif "太后" in p:
                dowager_lines.append((_format_dowager_line(p, "太后"), surname))
            else:
                other_lines.append((p, surname))
        
        if not grand_dowager_lines and not dowager_lines and not other_lines:
            if not any(kw in info for kw in _NEVER_EXISTED_KEYWORDS):
                royal_lines.append(f"太后：{info}")
                # 整体fallback: 近况无法配对，直接追加
                if dowager_status_raw.strip():
                    royal_lines.append(f"  └─ 近况：{dowager_status_raw.strip()}")
                    matched_status_keys = set(dowager_status_map.keys())  # 全部标记已用
        else:
            for line, surname in grand_dowager_lines + dowager_lines + other_lines:
                royal_lines.append(line)
                # 按姓氏匹配近况
                if surname and dowager_status_map:
                    for key, val in dowager_status_map.items():
                        if key not in matched_status_keys and surname in key:
                            royal_lines.append(f"  └─ 近况：{val}")
                            matched_status_keys.add(key)
                            break
    
    # 未配对的近况条目（可能info中没有对应的人，或格式不匹配）
    if dowager_status_map:
        unmatched = {k: v for k, v in dowager_status_map.items() if k not in matched_status_keys}
        for key, val in unmatched.items():
            royal_lines.append(f"  └─ {key}近况：{val}")
    elif dowager_status_raw.strip() and not matched_status_keys:
        # 旧格式fallback：无法按人拆分的近况，整体显示
        if dynasty.dowager_info:  # 有太后才显示（避免无太后时显示孤立近况）
            royal_lines.append(f"  └─ 近况：{dowager_status_raw.strip()}")
    
    # ② 皇后：姓氏 (年龄) | 性格 | 能力:XX | 健康:XX | 出身:XXX
    if dynasty.empress_name:
        empress_parts = [f"皇后：{dynasty.empress_name} ({dynasty.empress_age}岁)"]
        if dynasty.empress_personality:
            empress_parts.append(dynasty.empress_personality)
        empress_parts.append(f"能力:{dynasty.empress_ability}")
        empress_parts.append(f"健康:{dynasty.empress_health}")
        if dynasty.empress_family:
            empress_parts.append(f"出身:{dynasty.empress_family}")
        royal_lines.append(" | ".join(empress_parts))
    
    # fix#5: 皇后近况
    empress_status = getattr(dynasty, 'empress_status', '') or ''
    if empress_status.strip():
        royal_lines.append(f"  └─ 近况：{empress_status.strip()}")
    
    # ③ 皇嗣
    # R8-fix#2: 按人拆分皇嗣，近况紧跟属性行
    heirs_status_raw = getattr(dynasty, 'heirs_status', '') or ''
    heirs_status_map = _parse_per_person_status(heirs_status_raw.strip())
    matched_heir_keys = set()
    
    if dynasty.heirs_info:
        heirs_text = _fix_consort_terms(dynasty.heirs_info)
        # 按分号拆分为单个皇嗣条目
        heir_parts = [p.strip() for p in re.split(r'[；;]', heirs_text) if p.strip()]
        
        if len(heir_parts) <= 1:
            # 单条或无法拆分 → 整行显示 + 近况
            royal_lines.append(f"皇嗣：{heirs_text}")
            if heirs_status_map:
                for key, val in heirs_status_map.items():
                    royal_lines.append(f"  └─ {key}：{val}")
                    matched_heir_keys.add(key)
            elif heirs_status_raw.strip():
                royal_lines.append(f"  └─ 近况：{heirs_status_raw.strip()}")
                matched_heir_keys.add("__all__")
        else:
            # 多个皇嗣 → 逐个显示，每人配近况
            royal_lines.append("皇嗣：")
            for hp in heir_parts:
                royal_lines.append(f"  ├─ {hp}")
                # 提取称号前缀匹配近况（大皇子、二皇子、大皇男等）
                if heirs_status_map:
                    title_m = re.match(r'((?:大|二|三|四|五|六|七|八|九|十|长|次|幼)皇[子男])', hp)
                    if title_m:
                        heir_title = title_m.group(1)
                        for key, val in heirs_status_map.items():
                            if key not in matched_heir_keys and heir_title in key:
                                royal_lines.append(f"  │  └─ {val}")
                                matched_heir_keys.add(key)
                                break
    
    # 未配对的皇嗣近况
    if heirs_status_map:
        unmatched = {k: v for k, v in heirs_status_map.items() if k not in matched_heir_keys}
        for key, val in unmatched.items():
            royal_lines.append(f"  └─ {key}：{val}")
    elif heirs_status_raw.strip() and not matched_heir_keys:
        if dynasty.heirs_info:
            royal_lines.append(f"  └─ 近况：{heirs_status_raw.strip()}")
    
    if royal_lines:
        table.add_row("皇室概况", "\n".join(royal_lines))
    
    console.print(table)


def render_protagonist(db, turn_result=None):
    """渲染主角面板，属性变化用颜色高亮"""
    p = db.get_protagonist()
    changes = turn_result.stat_changes if turn_result else {}
    
    table = Table(
        title="👑 主角面板",
        show_header=False,
        box=box.ROUNDED,
        border_style="yellow",
        min_width=60
    )
    table.add_column("项目", style="cyan", width=12)
    table.add_column("数值", style="white")
    
    table.add_row("姓名/世代", f"{p.name}（第{p.generation}代家主）")
    
    # P4-2: 仕途变动高亮
    career_change = getattr(turn_result, 'career_change', {}) if turn_result else {}
    if career_change and career_change.get("new_rank"):
        old_r = career_change.get("old_rank", "")
        new_r = career_change.get("new_rank", "")
        reason = career_change.get("reason", "")
        career_str = (
            f"{p.origin} | {p.career_path}（[green bold]{p.career_rank}[/green bold]）"
            f"\n    [green]🏛️ {old_r} → {new_r}[/green]"
        )
        if reason:
            career_str += f" [dim]({reason})[/dim]"
        table.add_row("出身/路线", career_str)
    else:
        table.add_row("出身/路线", f"{p.origin} | {p.career_path}（{p.career_rank}）")
    
    # P4-1.1: 获取属性变化原因（提前到健康行之前，fix#14需要）
    change_reasons = getattr(turn_result, 'attr_change_reasons', {}) if turn_result else {}

    # P4-4: 健康显示带颜色警告 + fix#14: 显示变化值和原因
    health_color = "red" if p.health < 30 else "yellow" if p.health < 50 else "white"
    health_delta = changes.get("health", 0)
    health_reason = change_reasons.get("health", "") if turn_result else ""
    health_delta_str = ""
    if health_delta > 0:
        health_delta_str = f" [green](+{health_delta})[/green]"
    elif health_delta < 0:
        health_delta_str = f" [red]({health_delta})[/red]"
    if health_reason:
        health_delta_str += f" [dim]({health_reason})[/dim]"
    table.add_row("年龄/健康", f"{p.age}岁 | ❤️ [{health_color}]{p.health}[/{health_color}]{health_delta_str}")
    
    # 属性行（带变化高亮和描述）
    stat_config = [
        ("外貌", "appearance", "🎭"),
        ("智慧", "intelligence", "🧠"),
        ("统率", "leadership", "⚔️"),
        ("武力", "martial", "💪"),
        ("世故", "worldliness", "🤝"),
    ]
    # P4-4: 获取武力-健康联动效果
    martial_health_effect = getattr(turn_result, 'martial_health_effect', {}) if turn_result else {}
    
    for name, key, emoji in stat_config:
        value = getattr(p, key, 0)
        delta = changes.get(key, 0)
        desc = getattr(p, f"{key}_desc", "")
        reason = change_reasons.get(key, "")
        
        # 构建显示格式：emoji 数值 (+变化) (变化原因) - 属性描述
        # 例如：📚 73 (+5) (闭门苦读) - 心思敏捷  或  🎭 75 - 清秀端庄
        if delta > 0:
            delta_str = f" [green](+{delta})[/green]"
            if reason:
                delta_str += f" [dim]({reason})[/dim]"
        elif delta < 0:
            delta_str = f" [red]({delta})[/red]"
            if reason:
                delta_str += f" [dim]({reason})[/dim]"
        else:
            delta_str = ""
        
        # P4-4: 武力特殊显示 — 健康低迷时标注惩罚
        penalty_str = ""
        if key == "martial":
            # 动态联动效果（本回合变化）
            if martial_health_effect:
                mhe_status = martial_health_effect.get("status", "")
                mhe_penalty = martial_health_effect.get("penalty", 0)
                mhe_base = martial_health_effect.get("martial_base", value)
                if mhe_status == "penalized" and mhe_penalty > 0:
                    penalty_str = f" [red bold]↓健康低迷 基准{mhe_base}(-{mhe_penalty})[/red bold]"
                elif mhe_status == "recovered":
                    recovered_from = martial_health_effect.get("recovered_from", 0)
                    penalty_str = f" [green bold]↑健康恢复 武力+{recovered_from}[/green bold]"
            elif not martial_health_effect:
                # 无本回合效果时，检查持久状态（如查看状态命令）
                mb = getattr(p, 'martial_base', -1)
                if mb >= 0 and mb > value:
                    persistent_penalty = mb - value
                    penalty_str = f" [red dim]⚠ 基准{mb}(-{persistent_penalty}，健康不足)[/red dim]"
        
        # P4-A fix8: 变化原因与属性描述去重
        # 如果 reason 和 desc 相同或高度相似（互相包含），用默认分档描述替换 desc，
        # 保持格式一致：始终显示 (变化原因) - 属性描述，但内容不重复
        if reason and desc and (reason == desc or reason in desc or desc in reason):
            desc = _get_default_attr_desc(key, value)
        desc_str = f" - {desc}" if desc else ""
        display = f"{emoji} {value}{delta_str}{penalty_str}{desc_str}"
        table.add_row(name, display)
    
    table.add_row("秉性", f"{p.trait_1} & {p.trait_2}")
    
    # 名声高亮（带描述）— 60+正面绿色，0-39负面红色，40-59中性白色
    rep_color = "green" if p.reputation >= 60 else "red" if p.reputation < 40 else "white"
    rep_delta = turn_result.reputation_change if turn_result else 0
    rep_reason = change_reasons.get("reputation", "") if turn_result else ""
    rep_desc = getattr(p, 'reputation_desc', '')
    rep_str = f"📢 [{rep_color}]{p.reputation}[/{rep_color}]"
    if rep_delta:
        rep_str += f" [{'green' if rep_delta > 0 else 'red'}]({'+'if rep_delta>0 else ''}{rep_delta})[/{'green' if rep_delta > 0 else 'red'}]"
        if rep_reason:
            rep_str += f" [dim]({rep_reason})[/dim]"
    # P4-A fix8: 名声 reason/desc 去重
    if rep_reason and rep_desc and (rep_reason == rep_desc or rep_reason in rep_desc or rep_desc in rep_reason):
        rep_desc = _get_default_attr_desc("reputation", p.reputation)
    if rep_desc:
        rep_str += f" - {rep_desc}"
    table.add_row("名声", rep_str)
    
    # 权势（带描述）
    pow_delta = turn_result.power_change if turn_result else 0
    pow_reason = change_reasons.get("power", "") if turn_result else ""
    pow_desc = getattr(p, 'power_desc', '')
    pow_str = f"💎 {p.power}"
    if pow_delta:
        pow_str += f" [{'green' if pow_delta > 0 else 'red'}]({'+'if pow_delta>0 else ''}{pow_delta})[/{'green' if pow_delta > 0 else 'red'}]"
        if pow_reason:
            pow_str += f" [dim]({pow_reason})[/dim]"
    # P4-A fix8: 权势 reason/desc 去重
    if pow_reason and pow_desc and (pow_reason == pow_desc or pow_reason in pow_desc or pow_desc in pow_reason):
        pow_desc = _get_default_attr_desc("power", p.power)
    if pow_desc:
        pow_str += f" - {pow_desc}"
    table.add_row("权势", pow_str)
    
    # 银两（R2-03: 支持负数显示）
    silver_delta = turn_result.silver_change if turn_result else 0
    if p.silver < 0:
        silver_str = f"💰 [bold red]{p.silver:.0f}两 (负债)[/bold red]"
    elif p.silver == 0:
        silver_str = f"💰 [red]0两[/red]"
    else:
        silver_str = f"💰 {p.silver:.0f}两"
    if silver_delta:
        silver_str += f" [{'green' if silver_delta > 0 else 'red'}]({'+'if silver_delta>0 else ''}{silver_delta:.0f})[/{'green' if silver_delta > 0 else 'red'}]"
    table.add_row("银两", silver_str)
    # P5-A fix4+fix7b: 月度收支显示盈亏 + 来源明细
    from engine.turn_processor import get_salary
    
    # 重建收入明细
    income_parts = []
    salary = get_salary(p.career_rank)
    if salary > 0:
        income_parts.append(f"俸禄{salary:.0f}")
    for prop in db.get_properties():
        if prop.monthly_income > 0:
            income_parts.append(f"{prop.name}{prop.monthly_income:.0f}")
    income_desc = "、".join(income_parts) if income_parts else "无固定收入"
    
    # v2.1: 从expense_items表读取支出明细
    expense_parts = []
    try:
        expense_items = db.get_expense_items()
        for item in expense_items:
            if item.amount > 0:
                # P4A-fix7: 有小数时显示1位，整数时不显示小数点
                amt_str = f"{item.amount:.0f}" if item.amount == int(item.amount) else f"{item.amount:.1f}"
                expense_parts.append(f"{item.label}{amt_str}")
    except Exception:
        # 兼容旧存档：fallback到旧逻辑
        from engine.turn_processor import get_living_cost, get_spouse_allowance, get_child_allowance
        base_cost = get_living_cost(p.career_rank)
        if p.career_rank in ("待定", "无功名", "") and p.origin:
            origin_cost = get_living_cost(p.origin)
            base_cost = max(base_cost, origin_cost)
        expense_parts.append(f"家用{base_cost:.0f}")
        servant_total = sum(s.monthly_cost for s in db.get_servants(alive=True))
        if servant_total > 0:
            expense_parts.append(f"奴仆{servant_total:.0f}")
        for spouse in db.get_spouses(alive=True):
            allowance = get_spouse_allowance(spouse.rank)
            expense_parts.append(f"{spouse.name}{allowance:.0f}")
        for child in db.get_children(alive=True):
            child_m = get_child_allowance(child.sex, child.is_legitimate)
            if child_m > 0:
                expense_parts.append(f"{child.name}{child_m:.0f}")
    expense_desc = "、".join(expense_parts) if expense_parts else "无"
    
    net_monthly = p.monthly_income - p.monthly_expense
    # P4A-fix7: 有小数时保留1位
    def _fmt_silver(v):
        return f"{v:.0f}" if v == int(v) else f"{v:.1f}"
    
    if net_monthly >= 0:
        net_str = f"[green]盈余{_fmt_silver(net_monthly)}两[/green]"
    else:
        net_str = f"[red]亏损{_fmt_silver(abs(net_monthly))}两[/red]"
    table.add_row("月度收支", 
        f"入账{_fmt_silver(p.monthly_income)}两 [dim]({income_desc})[/dim] | "
        f"消耗{_fmt_silver(p.monthly_expense)}两 [dim]({expense_desc})[/dim] | {net_str}"
    )
    
    # P4A-fix7 + R8-fix#13: 季度收支明细（仅在回合结算时显示）
    qb = getattr(turn_result, 'quarterly_breakdown', {}) if turn_result else {}
    if qb and qb.get("totals"):
        t = qb["totals"]
        q_income = t["quarterly_income"]
        q_expense = t["quarterly_total_expense"]
        q_regular = t["quarterly_regular_expense"]
        q_onetime = t["quarterly_one_time"]
        q_net = t["net_change"]
        q_prop_adj = t.get("other_adjustment", 0) or t.get("property_adjustment", 0)  # R10-fix#4: 兼容旧key
        
        # 构建季度支出明细
        q_parts = []
        for name, amt in qb.get("expense_items", []):
            if amt > 0:
                q_parts.append(f"{name}{amt}")
        q_expense_desc = "、".join(q_parts) if q_parts else ""
        
        # 一次性费用
        onetime_parts = []
        for label, amt, reason in qb.get("one_time_expenses", []):
            onetime_parts.append(f"{label}{round(amt)}")
        
        # 构建显示行（R8-fix#13: 两×季→两/季）
        quarterly_str = f"入账{q_income}两/季 | 支出{q_regular}两/季"
        if q_onetime > 0:
            quarterly_str += f" + 一次性{q_onetime}两"
            if onetime_parts:
                quarterly_str += f" [dim]({'、'.join(onetime_parts)})[/dim]"
        
        # R10-fix#4: 其它调整（原"产业变动"，重命名以准确反映用途）
        if q_prop_adj != 0:
            adj_sign = "+" if q_prop_adj > 0 else ""
            quarterly_str += f" | 其它调整{adj_sign}{q_prop_adj}两"
        
        if q_net >= 0:
            q_net_str = f"[green]+{q_net}两[/green]"
        else:
            q_net_str = f"[red]{q_net}两[/red]"
        quarterly_str += f" | 本季{q_net_str}"
        
        # 如果支出明细较多，换行显示
        if q_expense_desc:
            quarterly_str += f"\n[dim]     支出明细：{q_expense_desc}[/dim]"
        
        table.add_row("上季结算", quarterly_str)
        
        # R8-fix#13: 费率变化时追加下季预估行
        qf = getattr(turn_result, 'quarterly_forecast', {}) if turn_result else {}
        if qf:
            f_income = qf["quarterly_income"]
            f_expense = qf["quarterly_expense"]
            f_net = qf["quarterly_net"]
            if f_net >= 0:
                f_net_str = f"[green]+{f_net}两[/green]"
            else:
                f_net_str = f"[red]{f_net}两[/red]"
            # 收入来源明细
            f_income_parts = [f"{n}{a}" for n, a in qf.get("income_items", []) if a > 0]
            f_income_desc = f" [dim]({', '.join(f_income_parts)})[/dim]" if f_income_parts else ""
            forecast_str = f"入账{f_income}两/季{f_income_desc} | 支出{f_expense}两/季 | 预估{f_net_str}"
            table.add_row("[dim]下季预估[/dim]", forecast_str)
    
    console.print(table)


def render_family(db):
    """渲染家族状态"""
    p = db.get_protagonist()
    household = db.get_household()
    servants = db.get_servants(alive=True)
    properties = db.get_properties()
    
    table = Table(
        title="🏡 家族状态",
        show_header=False,
        box=box.ROUNDED,
        border_style="green",
        min_width=60
    )
    table.add_column("项目", style="cyan", width=12)
    table.add_column("内容", style="white")
    
    # P5-A fix7a: 家族总体评价（AI 生成）
    if household.family_summary:
        table.add_row("总体评价", f"[italic]{household.family_summary}[/italic]")
    
    # 后宅稳定度色彩
    stab = household.stability
    stab_color = "green" if stab >= 80 else "yellow" if stab >= 60 else "red"
    table.add_row("后宅稳定度", f"[{stab_color}]{stab}[/{stab_color}]")
    table.add_row("继承人", household.heir_status)
    
    # 奴仆
    if servants:
        servant_lines = []
        for s in servants:
            # 忠诚度颜色
            loy_color = "green" if s.loyalty >= 80 else "yellow" if s.loyalty >= 60 else "red"
            # 慎密颜色
            disc_color = "green" if s.discretion >= 70 else "yellow" if s.discretion >= 45 else "red"
            # P4-A fix4: 防空处理 master_name
            master_tag = f"[dim]\\[{s.master_name}][/dim] " if s.master_name else ""
            line = (
                f"{master_tag}[{s.role}]{s.name} - "
                f"{s.age}岁，{s.personality}，"
                f"忠诚[{loy_color}]{s.loyalty}[/{loy_color}]，"
                f"慎密[{disc_color}]{s.discretion}[/{disc_color}]"
            )
            servant_lines.append(line)
        table.add_row("奴仆", "\n".join(servant_lines))
    
    # P5-A fix7c: 产业始终显示（无产业时显示"无"）
    if properties:
        prop_lines = []
        for prop in properties:
            status_tag = f" [dim]({prop.status})[/dim]" if prop.status and prop.status != "正常" else ""
            prop_lines.append(f"{prop.name}（月入{prop.monthly_income:.0f}两）{status_tag}")
        table.add_row("核心产业", " | ".join(prop_lines))
    else:
        table.add_row("核心产业", "[dim]无[/dim]")
    
    # 字辈
    if household.generation_chars:
        table.add_row("字辈", household.generation_chars)
    
    console.print(table)


def render_family_tree(db):
    """P5-A fix7d: 渲染家族谱系（树形结构）"""
    p = db.get_protagonist()
    all_spouses = db.get_spouses(alive=False)  # 含已故
    all_children = db.get_children(alive=False)  # 含已故
    
    lines = []
    
    # ── 历代家主（从 family_tree 表获取，跨代显示）──
    past_protagonists = db.get_family_tree_protagonists()
    past_gens = [m for m in past_protagonists if m.protagonist_gen > 0 and m.protagonist_gen < p.generation]
    
    if past_gens:
        for pm in past_gens:
            alive_tag = "" if pm.death_year else " [green]在世[/green]"
            career_tag = f"，{pm.career_peak}" if pm.career_peak else ""
            death_tag = f"，{pm.cause_of_death}" if pm.cause_of_death else ""
            lines.append(
                f"  [dim]\\[第{pm.protagonist_gen}代][/dim] {pm.name}{career_tag}{death_tag}{alive_tag}"
            )
            # 历代家主的配偶（从 family_tree 获取）
            import json
            try:
                spouse_ids = json.loads(pm.spouse_tree_ids) if pm.spouse_tree_ids else []
            except (json.JSONDecodeError, TypeError):
                spouse_ids = []
            for sid in spouse_ids:
                sp_member = db.get_family_tree_member(sid)
                if sp_member:
                    lines.append(f"      └── {sp_member.origin or '夫'}：{sp_member.name}")
    
    # ── 当代家主 ──
    gen_tag = f"第{p.generation}代家主"
    lines.append(f"  [bold]{p.name}[/bold] ({gen_tag}，{p.age}岁)")
    
    if not all_spouses and not all_children:
        # 无夫侍无子女，只显示家主
        pass
    else:
        # 按 rank_level 排序的配偶列表
        # 将子女按 father_id 分组
        children_by_father = {}
        orphan_children = []
        for c in all_children:
            if c.father_id and c.father_id > 0:
                children_by_father.setdefault(c.father_id, []).append(c)
            else:
                orphan_children.append(c)
        
        for si, spouse in enumerate(all_spouses):
            is_last_spouse = (si == len(all_spouses) - 1) and not orphan_children
            branch = "└──" if is_last_spouse else "├──"
            cont = "     " if is_last_spouse else "│    "
            
            # 配偶状态标注
            status_tags = []
            if not spouse.is_alive:
                status_tags.append("[red]已故[/red]")
            if spouse.is_pregnant:
                status_tags.append("[yellow]孕中[/yellow]")
            status_str = f" ({', '.join(status_tags)})" if status_tags else ""
            
            lines.append(f"    {branch} {spouse.rank}：{spouse.name} ({spouse.age}岁){status_str}")
            
            # 该配偶的子女
            spouse_children = children_by_father.get(spouse.id, [])
            for ci, child in enumerate(spouse_children):
                is_last_child = (ci == len(spouse_children) - 1)
                c_branch = "└──" if is_last_child else "├──"
                
                # 子女称谓
                legit = "嫡" if child.is_legitimate else "庶"
                sex_str = "女" if child.sex == "女" else "男"
                
                # 排行（按同父子女中的顺序）
                same_sex = [c for c in spouse_children if c.sex == child.sex]
                rank_idx = same_sex.index(child) + 1
                rank_names = ["长", "次", "三", "四", "五", "六", "七", "八"]
                rank_name = rank_names[rank_idx - 1] if rank_idx <= len(rank_names) else f"第{rank_idx}"
                
                # 状态标注
                c_tags = []
                if child.is_heir:
                    c_tags.append("[yellow]继承人[/yellow]")
                if not child.is_alive:
                    c_tags.append("[red]已故[/red]")
                if child.current_status and child.is_alive:
                    c_tags.append(child.current_status)
                c_status = f" ({', '.join(c_tags)})" if c_tags else ""
                
                child_name = child.name or "未命名"
                lines.append(f"    {cont} {c_branch} {legit}{rank_name}{sex_str}：{child_name} ({child.age}岁){c_status}")
        
        # 无父归属的子女（罕见情况）
        for ci, child in enumerate(orphan_children):
            is_last = (ci == len(orphan_children) - 1)
            branch = "└──" if is_last else "├──"
            sex_str = "女" if child.sex == "女" else "男"
            child_name = child.name or "未命名"
            lines.append(f"    {branch} {sex_str}：{child_name} ({child.age}岁)")
    
    tree_text = "\n".join(lines)
    console.print(Panel(tree_text, title="📜 家族谱系", border_style="cyan", padding=(0, 1)))


def render_household(db):
    """渲染后宅详情"""
    spouses = db.get_spouses(alive=True)
    
    if not spouses:
        console.print(Panel("[dim]💒 后宅：暂无夫侍[/dim]", border_style="magenta"))
        return
    
    table = Table(
        title="💒 后宅详情",
        box=box.ROUNDED,
        border_style="magenta",
        min_width=60
    )
    table.add_column("等级", style="cyan", width=6)
    table.add_column("姓名", style="white", width=8)
    table.add_column("年龄", justify="center", width=4)
    table.add_column("好感", justify="center", width=6)
    table.add_column("健康", justify="center", width=6)
    table.add_column("黑化", justify="center", width=6)
    table.add_column("恩宠", justify="center", width=6)
    table.add_column("状态", style="dim", width=12)
    
    for s in spouses:
        # 好感度颜色
        aff_color = "green" if s.affection >= 80 else "yellow" if s.affection >= 50 else "red"
        # 黑化值颜色
        blk_color = "red" if s.blackening >= 50 else "yellow" if s.blackening >= 30 else "green"
        # P5-6: 恩宠状态颜色
        favor = getattr(s, 'favor_status', '平常')
        favor_color = "green" if favor == "受宠" else "red" if favor == "冷落" else "white"
        
        status = "🤰怀孕中" if s.is_pregnant else ""
        
        table.add_row(
            s.rank,
            s.name,
            str(s.age),
            f"[{aff_color}]{s.affection}[/{aff_color}]",
            str(s.health),
            f"[{blk_color}]{s.blackening}[/{blk_color}]",
            f"[{favor_color}]{favor}[/{favor_color}]",
            status
        )
    
    console.print(table)


def render_children(db):
    """渲染子嗣列表"""
    children = db.get_children(alive=True)
    
    if not children:
        console.print(Panel("[dim]🌸 子嗣：暂无[/dim]", border_style="white"))
        return
    
    table = Table(
        title=f"🌸 子嗣（共{len(children)}人）",
        box=box.ROUNDED,
        border_style="white",
        min_width=60
    )
    table.add_column("姓名", style="white", width=10)
    table.add_column("性别", justify="center", width=4)
    table.add_column("年龄", justify="center", width=4)
    table.add_column("出身", style="dim", width=6)
    table.add_column("生父", style="cyan", width=8)
    table.add_column("继承", justify="center", width=6)
    table.add_column("状态", style="dim", width=12)
    
    for c in children:
        legit = "嫡出" if c.is_legitimate else "庶出"
        heir = f"[bold yellow]第{c.heir_rank}位[/bold yellow]" if c.heir_rank > 0 else "-"
        
        table.add_row(
            c.name,
            c.sex,
            str(c.age),
            legit,
            c.father_name,
            heir,
            c.current_status or ""
        )
    
    console.print(table)


def _affinity_label(affinity: int) -> tuple[str, str]:
    """将好感度数值转换为文字描述和颜色。
    
    Returns:
        (label, color) — 如 ("亲密", "green")
    """
    if affinity >= 90:
        return "莫逆", "bold green"
    elif affinity >= 75:
        return "亲密", "green"
    elif affinity >= 60:
        return "友善", "cyan"
    elif affinity >= 40:
        return "一般", "white"
    elif affinity >= 25:
        return "冷淡", "yellow"
    else:
        return "敌对", "red"


def render_relationships(db):
    """渲染关系图谱 — 树状结构展示主角的社交网络
    
    数据来源：
    - protagonist: 主角姓名、父亲信息
    - spouses: 夫侍（含母家信息）
    - children: 子嗣（含继承顺位）
    - npcs: 外部人脉
    - relationships: 好感度数据
    """
    p = db.get_protagonist()
    spouses = db.get_spouses(alive=True)
    children = db.get_children(alive=True)
    npcs = db.get_npcs(alive=True)
    
    # ═══ 构建树 ═══
    tree = Tree(f"[bold]🏠 {p.name}[/bold] [dim](你)[/dim]")
    
    # ── ① 夫侍 ──
    for s in spouses:
        tree.add(f"💞 [bold]{s.rank}[/bold]：{s.name}")
    
    # ── ② 子嗣 ──
    # 按继承顺位优先，再按年龄降序
    sorted_children = sorted(
        children,
        key=lambda c: (0 if c.heir_rank > 0 else 1, c.heir_rank if c.heir_rank > 0 else 999, -c.age)
    )
    for c in sorted_children:
        # 构建标签：继承人/长女、次女、长男 等
        parts = []
        if c.heir_rank == 1:
            parts.append("继承人")
        
        # 性别称谓
        # 统计同性别的排行
        same_sex = [x for x in children if x.sex == c.sex]
        same_sex.sort(key=lambda x: x.birth_turn if x.birth_turn else x.id)
        rank_idx = next((i for i, x in enumerate(same_sex) if x.id == c.id), 0)
        
        _RANK_NAMES = ["长", "次", "三", "四", "五", "六", "七", "八"]
        rank_prefix = _RANK_NAMES[rank_idx] if rank_idx < len(_RANK_NAMES) else f"第{rank_idx + 1}"
        sex_suffix = "女" if c.sex == "女" else "男"
        parts.append(f"{rank_prefix}{sex_suffix}")
        
        label = "/".join(parts)
        tree.add(f"👶 {label}：{c.name}")
    
    # ── ③ 母家/父家 ──
    # 第一代主角：双亲已故或不存在
    if p.generation == 1:
        tree.add("👨‍👩‍👧 母家：已无直系长辈")
        if p.father_alive:
            health_str = f"，健康{p.father_health}" if p.father_health else ""
            tree.add(f"👨‍👩‍👧 父家：{p.father_name}（{p.father_age}岁{health_str}）")
        else:
            father_text = f"父亲{p.father_name}已故" if p.father_name else "父亲已故"
            tree.add(f"👨‍👩‍👧 父家：{father_text}")
    else:
        # 后代：根据实际数据决定
        tree.add("👨‍👩‍👧 母家：[dim]见上代记录[/dim]")
        if p.father_alive:
            tree.add(f"👨‍👩‍👧 父家：{p.father_name}（{p.father_age}岁）")
        elif p.father_name:
            tree.add(f"👨‍👩‍👧 父家：父亲{p.father_name}已故")
    
    # ── ④ 岳家（夫侍母家） ──
    for s in spouses:
        family_desc = s.family_info or s.origin or ""
        if not family_desc:
            continue
        # 从 relationships 表查找岳家好感
        # 用夫侍姓氏 + "家" 作为关键词
        surname = s.name[0] if s.name else ""
        family_name = f"{surname}家" if surname else "岳家"
        
        # 查找好感度：优先从 relationships 表获取
        affinity = 50  # 默认
        rels = db.get_relationships(p.name)
        for r in rels:
            other = r["person_b"] if r["person_a"] == p.name else r["person_a"]
            # 精确匹配：对方名字包含该家族姓氏
            if family_name and family_name in other:
                affinity = r["affinity"]
                break
        
        aff_label, aff_color = _affinity_label(affinity)
        family_brief = f"{family_name}（{family_desc}）" if family_desc != family_name else family_name
        tree.add(f"👩‍❤️‍👨 岳家：{family_brief}，关系[{aff_color}]{aff_label}[/{aff_color}]")
    
    # ── ⑤ 外部人脉（NPC） ──
    # 只显示与主角有直接关系的重要 NPC（好感度不在 40-60 的平庸区间，或有明确关系描述）
    protagonist_rels = {
        (r["person_b"] if r["person_a"] == p.name else r["person_a"]): r
        for r in db.get_relationships(p.name)
    }
    
    shown_npcs = []
    for npc in npcs:
        # 跳过已经通过岳家展示的 NPC
        if not npc.relation_to_protagonist:
            continue
        
        # 确定好感度
        rel_data = protagonist_rels.get(npc.name)
        affinity = rel_data["affinity"] if rel_data else npc.affinity
        
        # 只展示有意义的关系（非平庸区间或有明确角色描述）
        is_notable = affinity >= 65 or affinity <= 35 or npc.relation_to_protagonist
        if not is_notable:
            continue
        
        shown_npcs.append((npc, affinity))
    
    # 按好感度排序（高好感优先）
    shown_npcs.sort(key=lambda x: -x[1])
    
    # 选取 NPC 的展示 emoji
    _NPC_ROLE_EMOJI = {
        "同年": "👩‍🎓", "同僚": "👩‍💼", "上官": "👩‍💼", "前上官": "👩‍💼",
        "同窗": "👩‍🎓", "师长": "📚", "下属": "🏢", "幕僚": "📋",
        "故交": "🤝", "政敌": "⚔️", "盟友": "🤝", "门生": "👩‍🎓",
        "恩师": "📚", "商伙": "💰", "债主": "💰",
    }
    
    for npc, affinity in shown_npcs[:6]:  # 最多展示 6 位外部 NPC
        # 匹配 emoji
        emoji = "🏢"
        rel_desc = npc.relation_to_protagonist
        for keyword, em in _NPC_ROLE_EMOJI.items():
            if keyword in rel_desc:
                emoji = em
                break
        
        aff_label, aff_color = _affinity_label(affinity)
        npc_brief = f"{npc.name}"
        # P4-A fix7: 过滤无意义的 position 值
        _valid_position = npc.position and npc.position.strip() not in ("无", "暂无", "无职", "—", "")
        if _valid_position:
            npc_brief += f"（{npc.position}）"
        tree.add(f"{emoji} {rel_desc}：{npc_brief}，关系[{aff_color}]{aff_label}[/{aff_color}]")
    
    # ═══ 渲染到终端 ═══
    console.print(Panel(
        tree,
        title="🔗 关系图谱",
        border_style="bright_blue",
        box=box.ROUNDED,
    ))


def render_initial_state(db, init_data: dict = None):
    """渲染游戏初始状态（第一回合）— 与后续回合使用相同的叙事格式"""
    meta = db.get_game_meta()
    
    console.print()
    console.print(Panel(
        "🏯 架空古代家族模拟器｜女尊男卑·世代经营",
        style="bold cyan",
        box=box.DOUBLE_EDGE
    ))
    console.print()
    
    title = (
        f"🏯 {meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}·{meta.current_season} "
        f"（第{meta.current_turn}回合）"
    )
    console.print(Panel(title, style="bold cyan", box=box.DOUBLE))
    
    render_dynasty(db)
    render_protagonist(db)
    render_family(db)
    render_family_tree(db)
    render_household(db)
    render_children(db)
    render_relationships(db)
    
    # ═══ AI 叙事部分（与 render_turn 统一格式）═══
    console.print()
    
    if init_data:
        # 全国大事件
        national = init_data.get("national_events", [])
        if national:
            console.print(Rule("🌍 全国大事件", style="yellow"))
            for evt in national:
                console.print(f"  📜 [bold]{evt.get('title', '')}[/bold]")
                console.print(f"     {evt.get('description', '')}")
            console.print()
        
        # 家族小事件
        family = init_data.get("family_events", [])
        if family:
            console.print(Rule("🏘️ 家族小事件", style="green"))
            for i, evt in enumerate(family, 1):
                console.print(f"  {i}. [bold]{evt.get('title', '')}[/bold]")
                console.print(f"     {evt.get('description', '')}")
                if evt.get("consequences"):
                    console.print(f"     [dim]→ {evt['consequences']}[/dim]")
            console.print()
        
        # NPC 动态
        npc_updates = init_data.get("npc_updates", [])
        if npc_updates:
            console.print(Rule("👥 NPC 动态", style="magenta"))
            for npc in npc_updates:
                console.print(f"  • [bold]{npc.get('name', '')}[/bold]：{npc.get('event', '')}")
            console.print()
        
        # 兼容旧格式：如果只有 initial_narrative 没有新格式字段
        if not national and not family and init_data.get("initial_narrative"):
            console.print(Rule("🏘️ 家族小事件", style="green"))
            console.print(f"  1. [bold]开局叙事[/bold]")
            console.print(f"     {init_data['initial_narrative']}")
            console.print()
    
    # 显示初始选项（与 render_turn 统一标题）
    options = db.get_turn_options(1)
    if options:
        console.print(Rule("🎯 本回合事件与选项", style="red"))
        # P5-A fix8: 选项引导语（优先从 init_data，回退到 DB）
        options_ctx = ""
        if init_data:
            options_ctx = init_data.get("options_context", "")
        if not options_ctx:
            meta = db.get_game_meta()
            options_ctx = meta.options_context
        if options_ctx:
            console.print(f"  [italic]{options_ctx}[/italic]")
            console.print()
        for opt in options:
            label = opt.get("label", "?")
            title = opt.get("title", "")
            desc = opt.get("description", "")
            risk = opt.get("risk", "")
            reward = opt.get("reward", "")
            
            # 子选项额外缩进
            is_sub = opt.get("is_sub_option", False) or "-" in str(label)
            indent = "     " if is_sub else "  "
            
            console.print(f"{indent}[bold red]{label}[/bold red]. [bold]{title}[/bold]")
            if is_sub:
                # P5-A fix6a + fix#3: 子选项显示丰富的候选人信息卡片
                if desc:
                    _render_candidate_desc(console, desc, indent)
            else:
                console.print(f"{indent}   {desc}")
                if risk:
                    console.print(f"{indent}   [yellow]⚠ {risk}[/yellow] | [green]✦ {reward}[/green]")
            console.print()


# ═══════════════════════════════════════════
# Phase 3: 传承叙事渲染
# ═══════════════════════════════════════════

def render_succession(db, succession_summary: dict, narrative: dict,
                      show_cost: bool = False, api_client=None):
    """
    渲染完整的传承场景：旧主角告别 → 新主角继位 → 新选项。
    """
    cause = succession_summary.get("cause", "death")
    old_p = succession_summary.get("old_protagonist", {})
    new_p = succession_summary.get("new_protagonist", {})
    inherit = succession_summary.get("inheritance", {})
    household = succession_summary.get("household_migration", {})
    
    meta = db.get_game_meta()
    
    # ── 传承大标题 ──
    if cause == "death":
        title_text = f"⚰️ 第{old_p.get('generation', '?')}代家主 {old_p.get('name', '?')} 驾鹤西去"
        border = "red"
    else:
        title_text = f"👑 第{old_p.get('generation', '?')}代家主 {old_p.get('name', '?')} 禅让退位"
        border = "gold1"
    
    console.print()
    console.print(Rule(title_text, style=border))
    console.print()
    
    # ── 传承叙事 ──
    succession_narrative = narrative.get("succession_narrative", "")
    if succession_narrative:
        console.print(Panel(
            succession_narrative,
            title="📜 传承纪事",
            border_style=border,
            padding=(1, 2),
        ))
    
    # ── 财产继承摘要 ──
    if inherit:
        inherit_text = (
            f"家族总银两：{inherit.get('total_silver', 0):.1f}两\n"
            f"{inherit.get('ceremony_name', '丧葬费')}：-{inherit.get('ceremony_cost', 0):.1f}两\n"
            f"分家费（{inherit.get('other_children_count', 0)}名子女）：-{inherit.get('split_cost', 0):.1f}两\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"[bold]新家主继承：{inherit.get('heir_silver', 0):.1f}两[/bold]\n"
            f"产业{inherit.get('property_count', 0)}项（月入{inherit.get('monthly_from_properties', 0):.1f}两）"
        )
        console.print(Panel(inherit_text, title="💰 财产继承", border_style="yellow"))
    
    # ── 家务变动摘要 ──
    changes = []
    for sp in household.get("retired_spouses", []):
        tag = " 👨‍👧 继承人生父" if sp.get("is_heir_father") else ""
        changes.append(f"  {sp['name']}：{sp['old_rank']} → {sp['new_role']}{tag}")
    for c in household.get("departed_children", []):
        changes.append(f"  {c['name']}（{c['sex']}，{c['age']}岁）：{c['reason']}")
    for c in household.get("remaining_children", []):
        changes.append(f"  {c['name']}（{c['sex']}，{c['age']}岁）：{c['status']}·留在家中")
    departed_sv = household.get("departed_servants", [])
    remaining_sv = household.get("remaining_servants", [])
    if departed_sv:
        changes.append(f"  奴仆离散：{len(departed_sv)}人")
    if remaining_sv:
        changes.append(f"  奴仆留任：{len(remaining_sv)}人")
    
    if changes:
        console.print(Panel("\n".join(changes), title="🏠 家务变动", border_style="cyan"))
    
    # ── 新时代开篇 ──
    console.print()
    new_gen = new_p.get("generation", "?")
    console.print(Rule(
        f"🌅 第{new_gen}代家主 {new_p.get('name', '?')} 继位",
        style="bold green"
    ))
    console.print()
    
    new_era_narrative = narrative.get("new_era_narrative", "")
    if new_era_narrative:
        console.print(Panel(
            new_era_narrative,
            title=f"📖 {meta.era_name}{_format_year(meta.current_year)}·新篇",
            border_style="green",
            padding=(1, 2),
        ))
    
    # ── 新主角面板 ──
    render_protagonist(db)
    
    # ── 新选项 ──
    options = narrative.get("options", [])
    if options:
        # 保存到数据库
        next_turn = db.get_current_turn()
        db.save_turn_options(next_turn, options)
        
        console.print()
        console.print(Rule("🎯 新家主的第一个抉择", style="red"))
        for opt in options:
            label = opt.get("label", "?")
            title = opt.get("title", "")
            desc = opt.get("description", "")
            risk = opt.get("risk", "")
            reward = opt.get("reward", "")
            is_sub = opt.get("is_sub_option", False) or "-" in str(label)
            indent = "     " if is_sub else "  "
            console.print(f"{indent}[bold red]{label}[/bold red]. [bold]{title}[/bold]")
            if not is_sub:
                if desc:
                    console.print(f"{indent}   {desc}")
                if risk or reward:
                    console.print(f"{indent}   [yellow]⚠ {risk}[/yellow] | [green]✦ {reward}[/green]")
            console.print()
    
    # ── API 费用 ──
    if show_cost and api_client:
        cost = api_client.get_session_cost()
        console.print(f"[dim]💲 本次传承费用：${cost.get('session_total', 0):.4f}[/dim]")


def render_game_over(db, reason: str):
    """渲染 Game Over 画面"""
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    
    console.print()
    console.print(Rule("💀 家族覆灭", style="bold red"))
    console.print()
    
    # 统计各代信息
    archives = db.conn.execute(
        "SELECT * FROM generation_archive ORDER BY generation ASC"
    ).fetchall()
    
    total_turns = meta.current_turn
    total_years = meta.current_year - (archives[0]["reign_start_year"] if archives else meta.current_year)
    
    text = f"[bold red]{reason}[/bold red]\n\n"
    text += f"家族延续了 {len(archives) + 1} 代，历经 {total_years} 年（{total_turns} 回合）。\n\n"
    
    if archives:
        text += "[bold]家族历代家主：[/bold]\n"
        for arch in archives:
            text += (
                f"  第{arch['generation']}代 {arch['protagonist_name']}："
                f"{arch['reign_start_year']}~{arch['reign_end_year']}年"
                f"（官至{arch['career_peak'] or '无功名'}）\n"
            )
    
    if protagonist:
        text += (
            f"  第{protagonist.generation}代 {protagonist.name}："
            f"（末代家主，{protagonist.career_rank or '无功名'}）\n"
        )
    
    text += "\n[dim]感谢游玩。输入 new 开始新游戏，或 quit 退出。[/dim]"
    
    console.print(Panel(text, title="🏯 家族终章", border_style="red", padding=(1, 2)))


# ═══════════════════════════════════════════
# Phase 3 Week 3: 夺权冲突渲染
# ═══════════════════════════════════════════

def render_succession_conflict(conflict: dict):
    """
    渲染夺权冲突事件的初始场景和选项。
    
    Args:
        conflict: succession.generate_succession_conflict 的返回值
    """
    challenger = conflict["challenger"]
    designated = conflict["designated"]
    
    console.print()
    console.print(Rule("⚔️ 传承冲突", style="bold red"))
    console.print()
    
    # 冲突描述
    conflict_text = (
        f"[bold red]{conflict['conflict_title']}[/bold red]\n\n"
        f"{conflict['conflict_description']}\n\n"
        f"[bold]指定继承人：[/bold]{designated['name']}"
        f"（{designated['age']}岁，"
        f"{'嫡出' if designated['is_legitimate'] else '庶出'}，"
        f"权势{designated['power']}·名声{designated['reputation']}·"
        f"秉性：{designated['trait'] or '未显'}）\n\n"
        f"[bold red]挑战者：[/bold red]{challenger['name']}"
        f"（{challenger['age']}岁，"
        f"{'嫡出' if challenger['is_legitimate'] else '庶出'}，"
        f"权势{challenger['power']}·名声{challenger['reputation']}·"
        f"秉性：{challenger['trait'] or '未显'}）\n\n"
        f"[dim]冲突难度：{conflict['difficulty']}[/dim]"
    )
    
    console.print(Panel(conflict_text, title="⚔️ 夺权危机", border_style="red", padding=(1, 2)))
    
    # 选项
    console.print()
    console.print(Rule("🎯 如何应对？", style="yellow"))
    for opt in conflict["options"]:
        label = opt["label"]
        title = opt["title"]
        desc = opt["description"]
        difficulty = opt.get("difficulty", 50)
        
        # 难度颜色
        if difficulty < 40:
            diff_color = "green"
        elif difficulty < 60:
            diff_color = "yellow"
        else:
            diff_color = "red"
        
        console.print(f"  [bold red]{label}[/bold red]. [bold]{title}[/bold]")
        console.print(f"     {desc}")
        console.print(f"     [{diff_color}]难度：{difficulty}[/{diff_color}]")
        console.print()


def render_conflict_result(resolution: dict, conflict_narrative: dict = None):
    """
    渲染夺权冲突的解决结果。
    
    Args:
        resolution: succession.resolve_succession_conflict 的返回值
        conflict_narrative: AI 生成的冲突叙事（可选）
    """
    console.print()
    
    if resolution["success"]:
        result_style = "green"
        result_icon = "✅"
    else:
        result_style = "red"
        result_icon = "❌"
    
    # 结果面板
    result_text = (
        f"{result_icon} [bold {result_style}]策略：{resolution['strategy_name']}[/bold {result_style}]\n\n"
        f"{resolution['result_text']}\n\n"
        f"挑战者结局：{resolution['challenger_fate']}\n"
    )
    
    if resolution.get("stat_changes"):
        changes_text = "  ".join(
            f"{k}{'+'if v > 0 else ''}{v}" for k, v in resolution["stat_changes"].items()
        )
        result_text += f"属性变化：{changes_text}"
    
    console.print(Panel(result_text, title="⚔️ 冲突结果", border_style=result_style))
    
    # 如果有 AI 叙事
    if conflict_narrative:
        cn = conflict_narrative.get("conflict_narrative", "")
        if cn:
            console.print(Panel(cn, title="📜 冲突纪事", border_style="yellow", padding=(1, 2)))
        
        rn = conflict_narrative.get("resolution_narrative", "")
        if rn:
            console.print(Panel(rn, title="📜 化解经过", border_style="cyan", padding=(1, 2)))
        
        an = conflict_narrative.get("aftermath_narrative", "")
        if an:
            console.print(Panel(an, title="📜 冲突余波", border_style="dim", padding=(1, 2)))


# ═══════════════════════════════════════════
# Phase 3 Week 3: 历代回顾渲染
# ═══════════════════════════════════════════

def render_generation_history(db):
    """
    渲染历代家主回顾（供 history 命令使用）。
    使用 Rich 组件渲染详细的历代信息。
    """
    from engine.succession import build_generation_review
    
    review_text = build_generation_review(db)
    
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    family_name = protagonist.name[0] if protagonist and protagonist.name else "?"
    
    # 统计总代数
    archives = db.conn.execute(
        "SELECT COUNT(*) as cnt FROM generation_archive"
    ).fetchone()
    total_gens = (archives["cnt"] if archives else 0) + 1
    
    title = f"🏯 {family_name}氏家族史 · 传{total_gens}代"
    
    console.print()
    console.print(Panel(
        review_text,
        title=title,
        border_style="yellow",
        padding=(1, 2),
    ))


def render_regency_notice(regency_info: dict):
    """渲染幼年继位摄政通知"""
    console.print()
    console.print(Panel(
        f"[yellow]{regency_info['regent_info']}[/yellow]\n\n"
        f"[dim]摄政期间（{regency_info['years_until_adult']}年），"
        f"部分决策需经摄政者同意，家族发展可能受限。[/dim]",
        title="👶 幼主摄政",
        border_style="yellow",
    ))


# ═══════════════════════════════════════════
# Phase 3-B: NPC 自主行为渲染
# ═══════════════════════════════════════════

# 情绪标签 → 显示图标
_MOOD_ICONS = {
    "content": "😊",
    "worried": "😟",
    "angry": "😠",
    "scheming": "🤔",
    "grieving": "😢",
    "hopeful": "🌟",
    "determined": "💪",
    "neutral": "😐",
}


def _render_npc_self_actions(npc_action_narrative: dict):
    """
    渲染 NPC 自主行为（第二次 API 调用结果）。
    
    与主叙事中的 NPC 动态不同，这是 NPC 独立于主角行动的故事线。
    """
    actions = npc_action_narrative.get("npc_actions", [])
    if not actions:
        return
    
    console.print(Rule("🎭 NPC 自主行为", style="magenta"))
    
    for action in actions:
        if not isinstance(action, dict):
            continue
        
        name = action.get("npc_name", "未知")
        summary = action.get("action_summary", "")
        narrative_text = action.get("action_narrative", "")
        mood = action.get("mood", "neutral")
        impact = action.get("impact_on_protagonist", "")
        
        mood_icon = _MOOD_ICONS.get(mood, "😐")
        
        # 标题行
        console.print(f"  {mood_icon} [bold magenta]{name}[/bold magenta]：{summary}")
        
        # 叙事（如果有，比摘要更详细）
        if narrative_text and narrative_text != summary:
            console.print(f"     [dim]{narrative_text}[/dim]")
        
        # 对主角的影响
        if impact:
            console.print(f"     [yellow]→ {impact}[/yellow]")
        
        # 属性变化
        attr_changes = action.get("attribute_changes", {})
        if attr_changes and isinstance(attr_changes, dict):
            change_parts = []
            aff = attr_changes.get("affinity", 0)
            if aff:
                color = "green" if aff > 0 else "red"
                change_parts.append(f"[{color}]好感{'+' if aff > 0 else ''}{aff}[/{color}]")
            hp = attr_changes.get("health", 0)
            if hp:
                color = "green" if hp > 0 else "red"
                change_parts.append(f"[{color}]健康{'+' if hp > 0 else ''}{hp}[/{color}]")
            if change_parts:
                console.print(f"     {'  '.join(change_parts)}")
        
        console.print()


def _render_reasoning_results(reasoning_results: list):
    """
    渲染剧情线变动和复杂推演结果。
    
    P4-A fix7: 合并显示剧情线同步消息和推演结果，包含描述信息。
    """
    if not reasoning_results:
        return
    
    lines = []
    for msg in reasoning_results:
        # 处理多行消息（含 └─ 描述行）
        for sub_line in msg.split("\n"):
            sub_line = sub_line.rstrip()
            if not sub_line:
                continue
            if "📖" in sub_line:
                lines.append(f"[cyan]{sub_line}[/cyan]")
            elif "🔮" in sub_line:
                lines.append(f"[magenta]{sub_line}[/magenta]")
            elif "🏛️" in sub_line:
                lines.append(f"[blue]{sub_line}[/blue]")
            elif "💀" in sub_line:
                lines.append(f"[red]{sub_line}[/red]")
            elif sub_line.strip().startswith("└─"):
                # 描述行：用较暗的颜色
                lines.append(f"[dim]{sub_line}[/dim]")
            else:
                lines.append(sub_line)
    
    if lines:
        console.print(Panel(
            "\n".join(lines),
            title="🔮 局势推演",
            border_style="magenta",
            padding=(0, 1),
        ))


# ═══════════════════════════════════════════
# Phase 3-B Week 5: 成本仪表盘
# ═══════════════════════════════════════════

# 调用类型的中文标签
_CALL_TYPE_LABELS = {
    "narrative": "主叙事",
    "correction": "叙事修正",
    "npc_action": "NPC行为",
    "npc_gen": "NPC生成",
    "reasoning": "复杂推演",
    "reasoning_fallback": "推演(降级)",
    "init": "初始化",
    "succession": "传承叙事",
}


def render_cost_dashboard(api_client):
    """
    渲染详细成本仪表盘（供 cost/费用 命令使用）。
    
    包含：
    - 总体概览
    - 按调用类型分解
    - 按回合成本趋势
    - 缓存效率分析
    """
    summary = api_client.get_detailed_cost_summary()
    
    console.print()
    
    # ── 总体概览 ──
    overview = Table(
        title="💰 API 成本总览",
        show_header=False,
        box=box.ROUNDED,
        border_style="yellow",
        min_width=50,
    )
    overview.add_column("指标", style="cyan", width=16)
    overview.add_column("数值", style="white")
    
    overview.add_row("总费用", f"¥{summary['total_cost']:.4f}")
    overview.add_row("总调用次数", str(summary['total_calls']))
    overview.add_row("已统计回合", str(summary.get('num_turns', 0)))
    overview.add_row("平均每回合", f"¥{summary['avg_cost_per_turn']:.4f}")
    overview.add_row("总输入tokens", f"{summary['total_input_tokens']:,}")
    overview.add_row("总输出tokens", f"{summary['total_output_tokens']:,}")
    overview.add_row("缓存命中率", summary['cache_hit_rate'])
    
    console.print(overview)
    
    # ── 按类型分解 ──
    by_type = summary.get("by_type", {})
    if by_type:
        type_table = Table(
            title="📊 按调用类型分解",
            box=box.SIMPLE,
            border_style="blue",
        )
        type_table.add_column("类型", style="cyan", width=14)
        type_table.add_column("调用次数", justify="right", width=10)
        type_table.add_column("费用", justify="right", width=12)
        type_table.add_column("tokens", justify="right", width=12)
        type_table.add_column("占比", justify="right", width=8)
        
        total_cost = summary['total_cost']
        for call_type, data in sorted(by_type.items(), key=lambda x: x[1]["cost"], reverse=True):
            label = _CALL_TYPE_LABELS.get(call_type, call_type)
            pct = (data['cost'] / total_cost * 100) if total_cost > 0 else 0
            type_table.add_row(
                label,
                str(data['calls']),
                f"¥{data['cost']:.4f}",
                f"{data['tokens']:,}",
                f"{pct:.0f}%",
            )
        
        console.print()
        console.print(type_table)
    
    # ── 回合成本趋势 ──
    turn_trend = summary.get("turn_trend", [])
    if turn_trend:
        console.print()
        console.print(Rule("📈 近期回合成本", style="green"))
        
        max_cost = max(c for _, c in turn_trend) if turn_trend else 0.01
        bar_width = 30
        
        for turn, cost in turn_trend:
            bar_len = int(cost / max(max_cost, 0.001) * bar_width)
            bar = "█" * bar_len + "░" * (bar_width - bar_len)
            cost_label = f"¥{cost:.4f}"
            
            # 颜色：< ¥0.02 绿色，< ¥0.06 黄色，>= ¥0.06 红色
            if cost < 0.02:
                color = "green"
            elif cost < 0.06:
                color = "yellow"
            else:
                color = "red"
            
            console.print(
                f"  第{turn:>3}回合 [{color}]{bar}[/{color}] {cost_label}"
            )
    
    console.print()


# ═══════════════════════════════════════════
# P3-C: 王朝事件渲染
# ═══════════════════════════════════════════

_DYNASTY_EVENT_ICONS = {
    "emperor_death": "⚰️", "emperor_succession": "👑", "emperor_ill": "🤒",
    "war": "⚔️", "disaster": "🌊", "reform": "📜",
    "faction": "🏛️", "economy": "💰",
}

_SEVERITY_COLORS = {
    "minor": "dim", "moderate": "yellow", "major": "red", "catastrophic": "bold red",
}


def _render_dynasty_events(dynasty_events: list):
    """渲染本回合的王朝大事（在回合输出中）"""
    if not dynasty_events:
        return

    console.print(Rule("👑 王朝大事", style="bold red"))
    for evt in dynasty_events:
        event_type = getattr(evt, 'event_type', '') if hasattr(evt, 'event_type') else evt.get('event_type', '')
        title = getattr(evt, 'title', '') if hasattr(evt, 'title') else evt.get('title', '')
        description = getattr(evt, 'description', '') if hasattr(evt, 'description') else evt.get('description', '')
        severity = getattr(evt, 'severity', 'moderate') if hasattr(evt, 'severity') else evt.get('severity', 'moderate')
        protag_impact = getattr(evt, 'protagonist_impact', '') if hasattr(evt, 'protagonist_impact') else evt.get('protagonist_impact', '')

        icon = _DYNASTY_EVENT_ICONS.get(event_type, "📢")
        color = _SEVERITY_COLORS.get(severity, "yellow")

        # 特殊处理：皇帝驾崩+继位用 Panel
        if event_type in ("emperor_death", "emperor_succession"):
            border = "red" if event_type == "emperor_death" else "gold1"
            console.print(Panel(
                f"[{color}]{description}[/{color}]"
                + (f"\n\n[dim]→ {protag_impact}[/dim]" if protag_impact else ""),
                title=f"{icon} {title}",
                border_style=border,
            ))
        else:
            console.print(f"  {icon} [{color}]{title}[/{color}]")
            console.print(f"     {description}")
            if protag_impact:
                console.print(f"     [dim]→ {protag_impact}[/dim]")

    console.print()


def render_dynasty_event_history(db):
    """渲染王朝事件历史（dynasty/朝局 命令）"""
    try:
        events = db.get_dynasty_events(limit=30)
    except Exception:
        events = []

    if not events:
        console.print("[dim]尚无王朝大事记录。[/dim]")
        return

    dynasty = db.get_dynasty()
    meta = db.get_game_meta()

    # 标题
    console.print(Panel(
        f"[bold]{meta.dynasty_name}·{meta.era_name}年间 王朝大事记[/bold]",
        style="bold blue",
        box=box.DOUBLE,
    ))

    # 皇帝概要
    emperor_table = Table(
        show_header=False, box=box.SIMPLE, border_style="cyan",
        min_width=50, width=min(_terminal_width - 2, 120),
    )
    emperor_table.add_column("项", style="cyan", width=10)
    emperor_table.add_column("值", style="white")
    emperor_table.add_row("在位皇帝", f"{dynasty.emperor_name}，{dynasty.emperor_age}岁，健康{dynasty.emperor_health}")
    emperor_table.add_row("朝堂", dynasty.court_status)
    emperor_table.add_row("经济", dynasty.economy_status)
    emperor_table.add_row("军情", dynasty.military_status)
    console.print(emperor_table)
    console.print()

    # 事件时间线
    console.print(Rule("📜 大事年表", style="yellow"))

    # 按年份分组
    from collections import defaultdict
    by_year = defaultdict(list)
    for evt in reversed(events):  # 按时间正序
        by_year[evt.get("year", 0)].append(evt)

    for year in sorted(by_year.keys()):
        year_events = by_year[year]
        year_str = _format_year(year) if year > 0 else "?"
        console.print(f"\n  [bold cyan]【{year_str}】[/bold cyan]")
        for evt in year_events:
            event_type = evt.get("event_type", "")
            icon = _DYNASTY_EVENT_ICONS.get(event_type, "📢")
            severity = evt.get("severity", "moderate")
            color = _SEVERITY_COLORS.get(severity, "yellow")
            season = evt.get("season", "")
            title = evt.get("title", "")
            desc = evt.get("description", "")

            console.print(f"    {icon} {season} [{color}]{title}[/{color}]")
            if desc:
                if len(desc) > 80:
                    desc = desc[:78] + "…"
                console.print(f"       [dim]{desc}[/dim]")

    # 统计
    console.print()
    event_count = len(events)
    emperor_changes = sum(1 for e in events if e.get("event_type") == "emperor_succession")
    wars = sum(1 for e in events if e.get("event_type") == "war")
    disasters = sum(1 for e in events if e.get("event_type") == "disaster")

    stats = f"共 {event_count} 件大事"
    if emperor_changes:
        stats += f"，{emperor_changes} 次帝位更替"
    if wars:
        stats += f"，{wars} 次战事"
    if disasters:
        stats += f"，{disasters} 次天灾"
    console.print(f"  [dim]{stats}[/dim]")
    console.print()
