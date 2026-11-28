"""
子嗣取名系统 (Child Naming System)

设计要点：
1. AI 在叙事中通过 child_naming 字段生成 3 个候选名（方案 B）
2. 程序化偏旁字库兜底（如 AI 未返回或格式不对）
3. 命名选项注入到回合选项中（复用子选项模式）
4. 玩家可通过选项或自由输入取名
5. 满周岁（birth_turn + 4）自动取第一候选名
6. child_birth 结构化字段处理叙事子嗣注册
"""

import json
import logging
import random
import re

_log = logging.getLogger(__name__)

# ═══════════════════════════════════════════
# 偏旁字库（复用 turn_executor 中已有的 _RADICAL_GROUPS）
# ═══════════════════════════════════════════

_RADICAL_GROUPS = {
    "王（玉）旁": "玥瑾瑶琪璃珏琳瑜琛珺瑄璟玲珑瑗琦琥璧玳珂瑁璎珞",
    "女旁": "婉妍姝媛娴婷娜妤婧娉姗嫣",
    "艹头": "萱茗蕊芷荷芮蓉菡莹莲苑萌蕙菲",
    "木旁": "桐梓柔桃槿楠枫樱橙柏栩杉榆檀",
    "水（氵）旁": "溪涵淑清澜渝洛湘沐泠浔汐澈泽潇",
    "日旁": "晴曦晗暖昭晏映旭昕暄晨旻昱",
    "月旁": "朗朦朝望胧膺",
    "火旁": "烟煦焕炎灵烨熙",
    "金（钅）旁": "锦铭钰鑫钧铃銮锋钟镜钗",
    "土旁": "坤培城堃墨垣",
    "禾旁": "秀秋稳穗稚程",
    "竹头": "筠箫笙篱筝簪笛",
    "言旁": "诗语谦诺谣谨识",
    "纟旁": "绮纾绫缨绣纯练绾",
    "心（忄）旁": "慧慈恬悠忆怡惠恒悦愉惜恩",
    "雨头": "霖霜霁雪雯霏露",
    "山旁": "岚峥嵘崇岩峻",
}

# 适合作为名字第三字的精选字（每组挑选寓意好的）
_NAMING_CHARS = {
    "王（玉）旁": "玥瑾瑶琪琳瑜珺瑄璟琦璎珞",
    "女旁": "婉妍姝媛娴婷妤婧",
    "艹头": "萱茗蕊芷荷芮蓉菡莹蕙菲",
    "木旁": "桐梓槿楠枫樱柏栩檀",
    "水（氵）旁": "溪涵淑清澜洛湘沐浔汐潇",
    "日旁": "晴曦晗昭晏映旭昕暄晨昱",
    "火旁": "煦焕灵烨熙",
    "金（钅）旁": "锦铭钰钧銮镜",
    "竹头": "筠箫笙筝",
    "言旁": "诗语谦诺谨",
    "纟旁": "绮纾绫绣绾",
    "心（忄）旁": "慧慈恬悠怡恒悦愉惜恩",
    "雨头": "霖霁雪雯霏露",
}

# 字→寓意映射（用于选项描述）
_CHAR_MEANINGS = {
    "玥": "神珠，光明珍贵", "瑾": "美玉，温润端方", "瑶": "美玉，高洁出尘",
    "琪": "美玉，珍异瑰丽", "琳": "美玉，卓尔不群", "瑜": "美玉，德才兼备",
    "珺": "美玉，坚贞不屈", "璟": "玉光，光彩熠熠", "琦": "珍奇，不同凡响",
    "萱": "忘忧草，快乐坚韧", "茗": "茶芽，清雅脱俗", "蕊": "花蕊，含苞待放",
    "芷": "白芷，高洁清芬", "荷": "荷花，出淤泥不染", "蓉": "芙蓉，清丽脱俗",
    "菡": "荷花苞，纯净美好", "莹": "晶莹，明澈通透", "蕙": "兰蕙，温婉贤淑",
    "溪": "山溪，清澈灵动", "涵": "涵养，包容有度", "淑": "淑女，温良恭俭",
    "清": "清明，正直高洁", "澜": "波澜，气度不凡", "洛": "洛水，灵秀飘逸",
    "湘": "湘水，温柔多情", "沐": "沐浴，恩泽润物", "潇": "潇洒，飘逸自如",
    "晴": "晴天，明朗开阔", "曦": "晨曦，光明希望", "晗": "天将明，前途光明",
    "昭": "昭示，光明正大", "映": "映照，光华照人", "旭": "旭日，蒸蒸日上",
    "桐": "梧桐，高洁挺拔", "梓": "梓木，栋梁之材", "槿": "木槿，坚韧不拔",
    "楠": "楠木，坚实可靠", "枫": "枫叶，傲霜独立", "檀": "檀木，沉稳厚重",
    "婉": "温婉，柔顺可人", "妍": "美丽，姿容秀雅", "姝": "美好，端庄秀丽",
    "媛": "美人，名门闺秀", "婷": "亭亭，秀美挺立", "妤": "美好，聪慧贤能",
    "慧": "聪慧，明敏睿智", "恬": "恬静，安然自若", "悠": "悠远，从容大度",
    "怡": "怡然，欢乐愉悦", "悦": "喜悦，赏心悦目", "恩": "恩泽，宽厚仁德",
    "诗": "诗意，文采斐然", "语": "妙语，才思敏捷", "谦": "谦逊，虚怀若谷",
    "锦": "锦绣，前程似锦", "铭": "铭记，志存高远", "钰": "珍宝，坚贞不渝",
    "筠": "竹节，高洁坚韧", "箫": "洞箫，清幽雅致", "霖": "甘霖，润泽万物",
    "霁": "雨霁，拨云见日", "雪": "白雪，纯净无瑕", "雯": "彩云，文采出众",
    "绮": "华丽，绚烂多彩", "纾": "舒展，从容自在", "绾": "缠绵，温柔细腻",
    "煦": "温煦，和暖可亲", "烨": "光华，灿烂辉煌", "熙": "光明，兴盛繁荣",
    "露": "朝露，清新灵动", "霏": "细雨，温柔细腻", "菲": "芳菲，芬芳馥郁",
    "樱": "樱花，灿若云霞", "柏": "松柏，坚贞不渝", "栩": "栩栩，生动灵巧",
    "汐": "潮汐，温柔有力", "浔": "水边，恬淡宁静", "晨": "清晨，朝气蓬勃",
    "昕": "天明，充满希望", "暄": "温暖，和煦宜人", "昱": "光明，日光灿烂",
    "芮": "初生，生机勃勃", "萌": "萌芽，新生之力",
}


def _get_char_radical_group(char: str) -> str:
    """查找汉字所属的偏旁分组"""
    for group_name, chars in _RADICAL_GROUPS.items():
        if char in chars:
            return group_name
    return ""


def _get_char_meaning(char: str) -> str:
    """获取字的寓意，无则返回空"""
    return _CHAR_MEANINGS.get(char, "")


# ═══════════════════════════════════════════
# 自动命名事件 Flavor Text
# ═══════════════════════════════════════════

_AUTO_NAMING_FLAVORS = [
    # 通用（所有情况可用）
    '相熟的长辈闻喜登门，代为取名\u201c{name}\u201d',
    '周岁宴上，宾客共议，定名\u201c{name}\u201d',
    '请测字先生推演八字，定名\u201c{name}\u201d',
    # 含 {giver}（根据亲属关系动态填充）
    '生父{father_name}为其取名\u201c{name}\u201d',
    '周岁宴上，{giver}为其取名\u201c{name}\u201d',
    '{giver}翻遍诗经，为其取名\u201c{name}\u201d',
    '{giver}寄望甚深，为其取名\u201c{name}\u201d',
]

# 条件扩展池
_FLAVOR_RAISER = '养父{raiser_name}为其取名\u201c{name}\u201d'
_FLAVOR_ELDER = '由族中长辈代为取名\u201c{name}\u201d'         # generation > 1
_FLAVOR_GRANDFATHER = '祖父{grandfather_name}为其取名\u201c{name}\u201d'  # 主角之父在世


# ═══════════════════════════════════════════
# 序齿（Birth Order）
# ═══════════════════════════════════════════

def get_birth_order_label(db, child_id: int, child_sex: str) -> str:
    """
    计算子嗣序齿（包含已故子嗣）。
    女 → 长子/次子/三子...
    男 → 长男/次男/三男...
    """
    ordinals = ["长", "次", "三", "四", "五", "六", "七", "八", "九", "十"]
    # 包含已故！序齿不因夭折而改变
    all_children = db.get_children(alive=False)
    # 按出生回合排序（更精确）
    all_children.sort(key=lambda c: (c.birth_turn, c.id))

    same_sex_before = 0
    for c in all_children:
        if c.id == child_id:
            break
        if c.sex == child_sex:
            same_sex_before += 1

    suffix = "子" if child_sex == "女" else "男"
    idx = same_sex_before
    prefix = ordinals[idx] if idx < len(ordinals) else str(idx + 1)
    return f"{prefix}{suffix}"


# ═══════════════════════════════════════════
# 字辈解析
# ═══════════════════════════════════════════

def parse_current_gen_char(generation_chars: str, generation: int) -> str:
    """
    从 generation_chars 字符串中解析当前代的字辈字。
    
    格式示例：
    - "第一代为'继'字辈，下一代为'承'字辈"
    - "第一代为'继'字辈，下一代女性为'承'字辈、男性为'婉'字辈"
    """
    if not generation_chars:
        return ""

    # 确定要查找的代次描述
    # generation=1 → "第一代", generation=2 → "下一代" 或 "第二代"
    if generation == 1:
        # 第一代字辈不应用于主角本人（设计规则），但子嗣是"下一代"
        # 所以第一代主角的子嗣用"下一代"的字辈
        target_pattern = r"下一代[^']*'(\w)'"
    else:
        # 第N代主角的子嗣仍然用"下一代"的字辈
        target_pattern = r"下一代[^']*'(\w)'"

    m = re.search(target_pattern, generation_chars)
    if m:
        return m.group(1)

    # 尝试更简单的匹配
    # "第一代为'X'字辈，下一代为'Y'字辈" → 如果是第1代主角，子嗣用Y
    chars = re.findall(r"'(\w)'", generation_chars)
    if len(chars) >= 2:
        # 第一个是当代，第二个是下一代
        return chars[1] if generation == 1 else chars[0]
    if chars:
        return chars[0]

    return ""


def parse_gen_char_by_sex(generation_chars: str, generation: int, child_sex: str) -> str:
    """
    解析字辈字，支持男女不同字辈的情况。
    如 "下一代女性为'承'字辈、男性为'婉'字辈"
    """
    if not generation_chars:
        return ""

    # 尝试分性别匹配（格式如 "下一代女性为'承'字辈、男性为'婉'字辈"）
    if child_sex == "女":
        m = re.search(r"女性为'(\w)'", generation_chars)
        if m:
            return m.group(1)
    elif child_sex == "男":
        m = re.search(r"男性为'(\w)'", generation_chars)
        if m:
            return m.group(1)

    # 回退到通用解析
    return parse_current_gen_char(generation_chars, generation)


# ═══════════════════════════════════════════
# 候选名生成（程序化兜底）
# ═══════════════════════════════════════════

def _collect_existing_names(db) -> set:
    """收集所有已有人物名字，用于去重"""
    names = set()
    for c in db.get_children(alive=False):
        if c.name and c.name != "待取名" and not c.name.startswith("待取名_"):
            names.add(c.name)
    for s in db.get_spouses(alive=False):
        names.add(s.name)
    for n in db.get_npcs(alive=False):
        names.add(n.name)
    protagonist = db.get_protagonist()
    if protagonist:
        names.add(protagonist.name)
    return names


def _find_sibling_radical_constraint(db, father_id: int) -> tuple[str, str]:
    """
    查找同父已命名子女的偏旁约束。
    返回 (radical_group_name, radical_group_chars) 或 ("", "")
    """
    all_children = db.get_children(alive=False)
    for child in all_children:
        if child.father_id == father_id and child.name and len(child.name) >= 3:
            if child.name == "待取名" or child.name.startswith("待取名_"):
                continue
            third_char = child.name[2]
            group = _get_char_radical_group(third_char)
            if group and group in _NAMING_CHARS:
                return group, _NAMING_CHARS[group]
    return "", ""


def generate_naming_candidates(db, surname: str, gen_char: str,
                                father_id: int, count: int = 3) -> list[dict]:
    """
    程序化生成候选名。
    
    返回: [{"name": "陆承玥", "meaning": "玥：神珠，光明珍贵"}, ...]
    """
    if not surname or not gen_char:
        return []

    existing_names = _collect_existing_names(db)

    # 确定偏旁组
    constraint_group, constraint_chars = _find_sibling_radical_constraint(db, father_id)

    if constraint_group and constraint_chars:
        # 有同父兄弟姐妹 → 必须用同偏旁
        char_pool = constraint_chars
    else:
        # 无约束 → 随机选一个偏旁组
        available_groups = list(_NAMING_CHARS.keys())
        random.shuffle(available_groups)
        # 优先选字多的组（更多候选）
        char_pool = ""
        for g in available_groups:
            chars = _NAMING_CHARS[g]
            if len(chars) >= count:
                char_pool = chars
                break
        if not char_pool:
            char_pool = _NAMING_CHARS.get("王（玉）旁", "玥瑾瑶琪琳")

    # 从字池中随机选择不重复的字
    pool_list = list(char_pool)
    random.shuffle(pool_list)

    candidates = []
    for char in pool_list:
        name = f"{surname}{gen_char}{char}"
        if name not in existing_names:
            meaning = _get_char_meaning(char)
            desc = f"{char}：{meaning}" if meaning else char
            candidates.append({"name": name, "meaning": desc})
            existing_names.add(name)  # 防止候选名之间重复
        if len(candidates) >= count:
            break

    # 如果同一偏旁组不够，从其他组补充
    if len(candidates) < count:
        for g, chars in _NAMING_CHARS.items():
            if g == constraint_group:
                continue
            for char in chars:
                name = f"{surname}{gen_char}{char}"
                if name not in existing_names:
                    meaning = _get_char_meaning(char)
                    desc = f"{char}：{meaning}" if meaning else char
                    candidates.append({"name": name, "meaning": desc})
                    existing_names.add(name)
                if len(candidates) >= count:
                    break
            if len(candidates) >= count:
                break

    return candidates[:count]


def validate_ai_candidates(ai_candidates: list, surname: str, gen_char: str,
                            db=None) -> list[dict]:
    """
    校验 AI 返回的候选名：格式正确、去重。
    返回合格的候选名列表。
    """
    if not ai_candidates or not isinstance(ai_candidates, list):
        return []

    existing_names = _collect_existing_names(db) if db else set()
    valid = []

    for item in ai_candidates:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "").strip()
        if not name or len(name) < 2:
            continue
        # 检查姓氏
        if name[0] != surname:
            continue
        # 去重
        if name in existing_names:
            continue
        meaning = item.get("meaning", "")
        valid.append({"name": name, "meaning": meaning})
        existing_names.add(name)

    return valid


# ═══════════════════════════════════════════
# 选项注入
# ═══════════════════════════════════════════

def inject_naming_options(db, flat_options: list, options_context: str) -> tuple[list, str]:
    """
    检测是否有待取名子嗣，若有则注入命名选项到 flat_options 中。
    
    返回: (updated_flat_options, updated_options_context)
    """
    unnamed_children = _get_unnamed_children(db)
    if not unnamed_children:
        return flat_options, options_context

    protagonist = db.get_protagonist()
    if not protagonist:
        return flat_options, options_context
    surname = protagonist.name[0] if protagonist.name else ""
    household = db.get_household()
    gen_chars_str = household.generation_chars if household else ""
    current_turn = db.get_current_turn()

    for child in unnamed_children:
        gen_char = parse_gen_char_by_sex(gen_chars_str, protagonist.generation, child.sex)
        order_label = get_birth_order_label(db, child.id, child.sex)

        # 读取已存储的候选名
        candidates = _load_naming_candidates(child)
        candidates_created_turn = _load_naming_created_turn(child)

        if not candidates:
            # 还没有候选名（首次发现 / 旧存档迁移），现在生成
            candidates = generate_naming_candidates(
                db, surname, gen_char, child.father_id, count=3
            )
            _save_naming_candidates(db, child.id, candidates)
            candidates_created_turn = current_turn

        if not candidates:
            continue  # 无法生成候选名（极端情况）

        # 已满周岁且候选名非本回合刚创建 → auto_name_overdue 会处理，不注入选项
        turns_since_birth = current_turn - child.birth_turn
        if turns_since_birth >= 4 and candidates_created_turn < current_turn:
            continue

        # 确定下一个选项字母
        existing_labels = {opt.get("label", "")[0] for opt in flat_options if opt.get("label")}
        next_label = "A"
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            if letter not in existing_labels:
                next_label = letter
                # 但我们想追加在最后，所以找最大的字母+1
                pass
        # 找到已有选项中最大的主选项字母
        max_label_ord = ord("A") - 1
        for opt in flat_options:
            label = opt.get("label", "")
            if label and len(label) == 1 and label.isalpha():
                max_label_ord = max(max_label_ord, ord(label))
        next_label = chr(max_label_ord + 1) if max_label_ord >= ord("A") else "A"
        # 确保不超过Z
        if ord(next_label) > ord("Z"):
            next_label = "Z"

        # 构建动态自取名示例（第三字符合偏旁）
        used_chars = {n["name"][2] for n in candidates if len(n["name"]) >= 3}
        constraint_group, constraint_chars = _find_sibling_radical_constraint(db, child.father_id)
        # 如果有偏旁约束，从约束组里取；否则从候选名同组取
        if constraint_chars:
            example_pool = constraint_chars
        elif candidates and len(candidates[0]["name"]) >= 3:
            first_char = candidates[0]["name"][2]
            group = _get_char_radical_group(first_char)
            example_pool = _NAMING_CHARS.get(group, "")
        else:
            example_pool = ""

        example_char = ""
        for ch in example_pool:
            if ch not in used_chars:
                example_char = ch
                break
        if not example_char and example_pool:
            example_char = example_pool[0]

        # 计算距自动命名的回合数（turns_since_birth 已在上方计算）
        auto_naming_warning = ""
        if turns_since_birth >= 4:
            # 旧存档：孩子已超过周岁，下回合即自动命名
            auto_naming_warning = f'。若本回合不选，下回合将自动定名为"{candidates[0]["name"]}"'
        elif turns_since_birth >= 3:
            auto_naming_warning = f'。若本回合仍未取名，将于周岁时自动定名为"{candidates[0]["name"]}"'

        # 母选项
        self_name_hint = ""
        if example_char and surname and gen_char:
            self_name_hint = f'，也可在输入框自取名（如"取名{surname}{gen_char}{example_char}"）'

        risk_text = "不选则下回合自动定名" if turns_since_birth >= 4 else "不选则周岁时由长辈代为取名"
        parent_opt = {
            "label": next_label,
            "title": f'为{order_label}取名（按"{gen_char}"字辈）',
            "description": f"可从候选中选择{self_name_hint}",
            "risk": f"{risk_text}{auto_naming_warning}",
            "reward": "赐名于子嗣，寄予家族期望",
            "category": "照顾家庭",
            "_naming_child_id": child.id,  # 内部标记，用于解析时识别
        }
        flat_options.append(parent_opt)

        # 子选项（3个候选名）
        for i, cand in enumerate(candidates[:3]):
            name = cand["name"]
            meaning = cand.get("meaning", "")
            third_char = name[2] if len(name) >= 3 else ""
            desc = f"{third_char}：{meaning}" if meaning else name
            sub_opt = {
                "label": f"{next_label}-{i + 1}",
                "title": name,
                "description": desc,
                "risk": "",
                "reward": "",
                "category": "照顾家庭",
                "is_sub_option": True,
                "parent_label": next_label,
                "_naming_child_id": child.id,
                "_naming_name": name,
            }
            flat_options.append(sub_opt)

        # 更新 options_context（turns_since_birth 已在上方计算）
        if turns_since_birth == 0:
            ctx_addition = f"{order_label}降生，请为其取名{self_name_hint.lstrip('，')}。"
        elif turns_since_birth >= 4:
            # 旧存档迁移 / 已超过周岁：直接提醒取名，下回合自动命名
            first_cand_name = candidates[0]["name"]
            ctx_addition = (
                f"{order_label}尚未取名，"
                f"若本回合不选，下回合将自动定名为\u201c{first_cand_name}\u201d。"
            )
        elif turns_since_birth >= 3:
            first_cand_name = candidates[0]["name"]
            ctx_addition = (
                f"{order_label}仍未取名，周岁将至。"
                f"若本回合仍未命名，将于周岁时自动定名为\u201c{first_cand_name}\u201d。"
            )
        else:
            ctx_addition = f"{order_label}尚未取名，请尽快命名。"

        if options_context:
            options_context = options_context.rstrip() + " " + ctx_addition
        else:
            options_context = ctx_addition

    return flat_options, options_context


def _get_unnamed_children(db) -> list:
    """获取所有待取名子嗣"""
    all_children = db.get_children(alive=True)
    return [c for c in all_children if c.name == "待取名" or c.name.startswith("待取名_")]


def _load_naming_candidates(child) -> list[dict]:
    """从子嗣记录加载候选名"""
    raw = getattr(child, 'naming_candidates', '') or ''
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and "candidates" in data:
            # 新格式：{"candidates": [...], "created_turn": N}
            return data["candidates"]
        if isinstance(data, list):
            # 旧格式兼容：直接是列表
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return []


def _load_naming_created_turn(child) -> int:
    """获取候选名的创建回合号（0 表示未知/旧格式）"""
    raw = getattr(child, 'naming_candidates', '') or ''
    if not raw:
        return 0
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and "created_turn" in data:
            return data["created_turn"]
    except (json.JSONDecodeError, TypeError):
        pass
    return 0


def _save_naming_candidates(db, child_id: int, candidates: list[dict]):
    """保存候选名到子嗣记录（含创建回合号）"""
    payload = {
        "candidates": candidates,
        "created_turn": db.get_current_turn(),
    }
    json_str = json.dumps(payload, ensure_ascii=False)
    db.update_child(child_id, naming_candidates=json_str)


# ═══════════════════════════════════════════
# 玩家输入解析
# ═══════════════════════════════════════════

def extract_naming_from_input(player_input: str, db) -> tuple[str, int | None, str | None]:
    """
    从玩家输入中提取取名指令。
    
    返回: (cleaned_input, child_id_or_None, child_name_or_None)
    
    处理两条路径：
    1. 选项路径：玩家选了某个命名子选项（title 就是候选名）
    2. 自由文本路径：玩家写了"取名陆承琦"等
    """
    child_id = None
    child_name = None

    unnamed = _get_unnamed_children(db)
    if not unnamed:
        return player_input, None, None

    # 构建候选名 → child_id 映射
    candidate_to_child = {}
    for child in unnamed:
        candidates = _load_naming_candidates(child)
        for cand in candidates:
            candidate_to_child[cand["name"]] = child.id

    # ── 路径1：检测选项中的命名选择 ──
    current_turn = db.get_current_turn()
    turn_options = db.get_turn_options(current_turn)

    # 从 player_input 中提取选项标签（如 "A+D-2" → ["A", "D-2"]）
    labels_in_input = re.findall(r'\b([A-Z](?:-\d+)?)\b', player_input.upper())

    for label in labels_in_input:
        for opt in turn_options:
            if opt.get("label", "").upper() == label:
                title = opt.get("title", "").strip()
                # 子选项的 title 就是候选名
                if title in candidate_to_child:
                    child_id = candidate_to_child[title]
                    child_name = title
                    break
        if child_id:
            break

    # ── 路径2：自由文本提取 ──
    text_name = None
    match_obj = None
    text_patterns = [
        r'(?:取名|命名|定名|赐名)\s*[为]?\s*[「""\'《]?(\w{2,4})[」""\'》]?',
        r'(?:名字?叫)\s*[「""\'《]?(\w{2,4})[」""\'》]?',
        r'为\w{1,2}[子男]取名\s*[「""\'《]?(\w{2,4})[」""\'》]?',
    ]
    for pat in text_patterns:
        m = re.search(pat, player_input)
        if m:
            text_name = m.group(1)
            match_obj = m
            break

    # 自由文本优先于选项（更明确的意图）
    if text_name:
        child_name = text_name
        # 如果自由文本的名字和候选名匹配，定位到对应 child
        if text_name in candidate_to_child:
            child_id = candidate_to_child[text_name]
        elif not child_id:
            # 否则取第一个待取名子嗣
            child_id = unnamed[0].id

        # 从输入中移除取名部分，剩余交给 classify_choice
        if match_obj:
            cleaned = player_input[:match_obj.start()] + player_input[match_obj.end():]
            cleaned = re.sub(r'[，,]\s*[，,]', '，', cleaned).strip('，, ')
            player_input = cleaned if cleaned else player_input

    return player_input, child_id, child_name


def validate_custom_name(name: str, protagonist_surname: str, gen_char: str,
                          db=None) -> tuple[bool, str]:
    """
    校验玩家自取名。
    - 姓氏必须匹配（硬拒）
    - 字辈软提醒
    - 不能与已有人物重名
    
    返回: (is_valid, message)
    """
    if not name or len(name) < 2:
        return False, "名字至少两个字"
    if name[0] != protagonist_surname:
        return False, f"姓氏应为\u201c{protagonist_surname}\u201d"
    # 重名检查
    if db:
        existing_names = _collect_existing_names(db)
        if name in existing_names:
            return False, "与已有人物重名，请另取"
    # 字辈：软提醒，不拒绝
    warning = ""
    if len(name) >= 2 and gen_char and name[1] != gen_char:
        warning = f"（提醒：当前字辈为\u201c{gen_char}\u201d字辈，已采用自定义名字）"
    return True, warning


def apply_naming(db, child_id: int, new_name: str):
    """
    将新名字写入 DB，并更新关系表中的占位名。
    """
    child = None
    for c in db.get_children(alive=False):
        if c.id == child_id:
            child = c
            break
    if not child:
        _log.warning(f"  ⚠️ 取名失败：找不到子嗣 ID={child_id}")
        return

    old_name = child.name
    old_placeholder = f"待取名_{child_id}"

    # 更新子嗣记录
    db.update_child(child_id, name=new_name)

    # 更新关系表中的占位名
    try:
        db.conn.execute(
            "UPDATE family_relationships SET entity_a=? WHERE entity_a=? OR entity_a=?",
            (new_name, old_name, old_placeholder)
        )
        db.conn.execute(
            "UPDATE family_relationships SET entity_b=? WHERE entity_b=? OR entity_b=?",
            (new_name, old_name, old_placeholder)
        )
        db.conn.commit()
    except Exception as e:
        _log.warning(f"  ⚠️ 关系表名字更新异常：{e}")

    _log.info(f"  ✏️ 子嗣取名：{old_name} → {new_name}")


# ═══════════════════════════════════════════
# 满周岁自动命名
# ═══════════════════════════════════════════

def auto_name_overdue_children(db) -> list[str]:
    """
    检查是否有超过4回合仍未命名的子嗣，自动取第一候选名。
    
    返回: 事件消息列表
    """
    unnamed = _get_unnamed_children(db)
    if not unnamed:
        return []

    current_turn = db.get_current_turn()
    protagonist = db.get_protagonist()
    generation = protagonist.generation if protagonist else 1
    messages = []

    for child in unnamed:
        turns_since = current_turn - child.birth_turn
        if turns_since < 4:
            continue  # 还没满周岁

        # 取第一候选名
        candidates = _load_naming_candidates(child)
        candidates_created_turn = _load_naming_created_turn(child)

        if not candidates:
            # 无候选名 = 首次发现（旧存档迁移）
            # 生成候选名但不自动命名，给玩家至少一回合选择机会
            surname = protagonist.name[0] if protagonist and protagonist.name else "陈"
            household = db.get_household()
            gen_char = parse_gen_char_by_sex(
                household.generation_chars if household else "",
                generation, child.sex
            )
            new_cands = generate_naming_candidates(db, surname, gen_char or "承",
                                                    child.father_id, count=3)
            if new_cands:
                _save_naming_candidates(db, child.id, new_cands)
                order_label = get_birth_order_label(db, child.id, child.sex)
                _log.info(f"  ℹ️ {order_label}首次生成候选名，等待玩家选择")
            continue  # 不自动命名

        if candidates_created_turn >= current_turn:
            # 候选名是本回合刚创建的（由 inject_naming_options 生成）
            # 玩家还没机会看到选项，跳过
            continue

        auto_name = candidates[0]["name"]

        # 应用名字
        apply_naming(db, child.id, auto_name)

        # 生成 flavor text
        order_label = get_birth_order_label(db, child.id, child.sex)
        is_legacy = child.age > 1 or turns_since > 8
        flavor = _pick_auto_naming_flavor(child, db, auto_name, generation,
                                           is_legacy=is_legacy)
        event_text = f"{order_label}{flavor}"

        db.insert_event("family", f"{order_label}取名",
                         event_text, consequences="")
        messages.append(f"✏️ {event_text}")

    return messages


def _pick_auto_naming_flavor(child, db, name: str, generation: int,
                              is_legacy: bool = False) -> str:
    """选取自动命名的 flavor text。is_legacy=True 时过滤掉"周岁宴"等不合时宜的文本。"""
    protagonist = db.get_protagonist()

    # 构建 giver 信息
    giver = ""
    if child.raised_by_type == "grandfather":
        gf_name = getattr(protagonist, 'father_name', '') if protagonist else ''
        giver = f"祖父{gf_name}" if gf_name else "祖父"
    elif child.raised_by_type == "spouse" and child.raised_by_id:
        try:
            spouses = db.get_spouses(alive=False)
            raiser = next((s for s in spouses if s.id == child.raised_by_id), None)
            giver = f"养父{raiser.name}" if raiser else "养父"
        except Exception:
            giver = "养父"
    else:
        giver = f"生父{child.father_name}" if child.father_name else "生父"

    # 构建 flavor 池
    pool = list(_AUTO_NAMING_FLAVORS)

    # 有养父时加入
    if child.raised_by_type == "spouse" and child.raised_by_id:
        try:
            spouses = db.get_spouses(alive=False)
            raiser = next((s for s in spouses if s.id == child.raised_by_id), None)
            if raiser:
                pool.append(_FLAVOR_RAISER.format(raiser_name=raiser.name, name=name))
        except Exception:
            pass

    # generation > 1 时加入族中长辈
    if generation > 1:
        pool.append(_FLAVOR_ELDER.format(name=name))

    # 祖父在世时加入
    if protagonist and getattr(protagonist, 'father_alive', False):
        gf_name = getattr(protagonist, 'father_name', '') or ''
        pool.append(_FLAVOR_GRANDFATHER.format(grandfather_name=gf_name, name=name))

    # 旧存档迁移时过滤掉"周岁宴"等不合时宜的文本
    if is_legacy:
        pool = [f for f in pool if "周岁宴" not in f]
        if not pool:
            pool = ["{giver}为其取名\u201c{name}\u201d"]

    # 随机选一条
    flavor = random.choice(pool)

    # 格式化
    flavor = flavor.format(
        name=name,
        father_name=child.father_name or "生父",
        giver=giver,
        raiser_name="",
        grandfather_name="",
    )

    return flavor


# ═══════════════════════════════════════════
# child_birth 结构化字段处理
# ═══════════════════════════════════════════

def handle_child_birth_field(db, narrative: dict, api=None):
    """
    处理 AI 叙事中的 child_birth 字段，注册叙事子嗣。
    
    与机械出生流程互补：
    - 如果已通过 pregnancy → birth_event 路径创建了子嗣，跳过
    - 如果是叙事描述的新生儿（未经机械流程），兜底注册
    """
    child_birth = narrative.get("child_birth")
    if not child_birth or not isinstance(child_birth, dict):
        return

    father_name = child_birth.get("father_name", "").strip()
    if not father_name:
        return

    child_sex = child_birth.get("child_sex", "").strip()
    if child_sex not in ("男", "女"):
        child_sex = random.choice(["女", "女", "女", "男", "男"])

    # 检查是否已通过机械流程创建（同回合、同父亲）
    current_turn = db.get_current_turn()
    recent_children = db.get_children(alive=True)
    for c in recent_children:
        if c.birth_turn == current_turn and c.father_name == father_name:
            _log.info(f"  ℹ️ child_birth: {father_name}的孩子已通过机械流程注册，跳过")
            return

    # 查找父亲
    spouse = db.find_spouse_by_name(father_name)
    if not spouse:
        _log.warning(f"  ⚠️ child_birth: 未找到夫侍「{father_name}」，跳过")
        return

    is_legitimate = spouse.rank in ("正夫", "平夫")

    # 构建 birth_event 并调用 _handle_birth
    birth_event = {
        "father_name": father_name,
        "father_id": spouse.id,
        "is_legitimate": is_legitimate,
    }

    # 导入并调用（避免循环导入）
    from engine.turn_executor import _handle_birth
    _handle_birth(db, api, birth_event, narrative)
    _log.info(f"  👶 child_birth: 通过叙事字段注册了{father_name}的孩子")


# ═══════════════════════════════════════════
# 出生后存储候选名（集成到 _handle_birth 流程）
# ═══════════════════════════════════════════

def store_naming_candidates_after_birth(db, child_id: int, father_id: int,
                                         narrative: dict):
    """
    在 _handle_birth 之后调用，存储候选名。
    优先使用 AI 的 child_naming 字段，否则程序兜底生成。
    """
    protagonist = db.get_protagonist()
    if not protagonist or not protagonist.name:
        return
    surname = protagonist.name[0]

    household = db.get_household()
    gen_chars_str = household.generation_chars if household else ""

    # 获取新生儿性别
    child = None
    for c in db.get_children(alive=False):
        if c.id == child_id:
            child = c
            break
    if not child:
        return

    gen_char = parse_gen_char_by_sex(gen_chars_str, protagonist.generation, child.sex)

    if not gen_char:
        _log.warning(f"  ⚠️ 无法解析字辈字，跳过候选名生成")
        return

    # 尝试从 AI 输出获取
    ai_candidates = narrative.get("child_naming", [])
    valid_ai = validate_ai_candidates(ai_candidates, surname, gen_char, db)

    if len(valid_ai) >= 3:
        candidates = valid_ai[:3]
        _log.info(f"  ✅ 使用 AI 生成的候选名：{[c['name'] for c in candidates]}")
    else:
        # AI 不够，程序兜底
        needed = 3 - len(valid_ai)
        programmatic = generate_naming_candidates(db, surname, gen_char, father_id, count=needed + 2)
        # 去除和 AI 候选重复的
        ai_names = {c["name"] for c in valid_ai}
        programmatic = [c for c in programmatic if c["name"] not in ai_names]
        candidates = valid_ai + programmatic[:needed]
        if valid_ai:
            _log.info(f"  ✅ AI 候选{len(valid_ai)}个 + 程序兜底{len(programmatic[:needed])}个")
        else:
            _log.info(f"  ✅ 程序兜底生成候选名：{[c['name'] for c in candidates]}")

    if candidates:
        _save_naming_candidates(db, child_id, candidates)
