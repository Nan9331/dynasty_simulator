"""
回合执行器 — 协调一个完整回合的所有步骤

流程：数值计算 → [NPC生成] → 叙事生成 → 后处理校验 → 写入日志
"""

import json
import re
import time
from dataclasses import dataclass
from engine.database import GameDB
from engine.turn_processor import process_turn_mechanical, classify_choice, TurnResult, validate_stat_changes, apply_ai_stat_changes, validate_property_updates, apply_property_updates
from engine.context_builder import (
    build_narrative_prompt, build_npc_prompt, build_batch_npc_prompt, build_init_prompt,
    NPC_TRIGGER_MAP, STARTER_NPC_CONTEXT,
    SYSTEM_PROMPT_INIT
)
from api.deepseek_client import DeepSeekClient
from rules.output_validator import validate_narrative_json, validate_narrative_json_classified, build_correction_prompt, scan_violations, scan_violations_classified
from rules.gender_rules import validate_all_npc, validate_servant_role, auto_correct_npc_gender, RuleViolation
from engine.child_naming import (
    extract_naming_from_input, validate_custom_name, apply_naming,
    store_naming_candidates_after_birth, inject_naming_options,
    auto_name_overdue_children, handle_child_birth_field,
    parse_gen_char_by_sex, get_birth_order_label,
)
import logging


_log = logging.getLogger(__name__)


# ═══════════════════════════════════════════
# 通用称谓修正函数（AI 输出后处理）
# ═══════════════════════════════════════════

def fix_common_terminology(text: str, male_names: set[str] | None = None, 
                          spouse_names: set[str] | None = None) -> str:
    """
    修正 AI 输出中常见的性别翻转用语错误。
    适用于所有叙事文本。
    
    Args:
        text: 需要修正的文本
        male_names: 已知的男性角色名集合（夫郎、男性NPC等），用于上下文敏感替换
        spouse_names: 已知的夫侍名集合，用于检测"男儿"误用为丈夫
    """
    if not text:
        return text
    
    # 冗余"女"字前缀（官员/将军/帝默认女性）
    text = text.replace("女帝", "皇帝")
    text = text.replace("女将军", "将军")
    text = re.sub(r'女将(?!军)', '将军', text)  # "女将"但不匹配"女将军"（已处理）
    text = text.replace("女官", "官员")
    # R10-fix#3: 商人/掌柜/农人默认女性，不需要加"女"字
    text = text.replace("女商贾", "商贾")
    text = text.replace("女商人", "商人")
    text = re.sub(r'女商(?![人贾])', '商人', text)  # "女商"但不匹配"女商人/女商贾"（已处理）
    text = text.replace("女掌柜", "掌柜")
    text = text.replace("女农人", "农人")
    text = re.sub(r'女农(?!人)', '农人', text)  # "女农"但不匹配"女农人"（已处理）
    # P4-B fix#9: 士兵/护卫默认女性，不需要加"女"字（暂不处理"女仆"）
    text = text.replace("女兵", "士兵")
    text = text.replace("女卒", "兵卒")
    text = text.replace("女护卫", "护卫")
    text = text.replace("女侍卫", "侍卫")
    text = text.replace("女镖师", "镖师")
    
    # 女子X → X（默认女子参加/主导）
    text = re.sub(r'女子(诗社|书院|学堂|学馆|私塾)', r'\1', text)
    text = text.replace("女子当家", "当家")
    
    # 才女 → 才子
    text = text.replace("才女", "才子")
    
    # R8-fix#7: 子弟 → 子妹（女尊世界，女性后辈为核心）
    # "子弟"安全替换——不匹配"弟子"（学生）
    text = text.replace("子弟", "子妹")
    
    # 女红 → 男红
    text = text.replace("女红", "男红")
    
    # 夫妻 → 妻夫
    text = text.replace("夫妻", "妻夫")
    
    # 主母 → 主父（内宅男性主人）
    text = text.replace("主母", "主父")
    
    # 并列语序修正（女性在前）
    text = text.replace("男大当嫁、女大当婚", "女大当婚、男大当嫁")
    text = text.replace("男大当嫁，女大当婚", "女大当婚，男大当嫁")
    # "父母" → "母父"（母在前）
    text = text.replace("父母", "母父")
    # "男女" → "女男"（女在前，但需避免破坏"男子"等词）
    text = re.sub(r'(?<![少])男女', '女男', text)  # 避免匹配到"少男女"等极端情况
    
    # 之女 → 之子（女性后代在本世界用"之子"）
    text = re.sub(r'之女', '之子', text)
    
    # X家独女/小女/长女/次女 → X家独子/幼子/长子/次子
    text = re.sub(r'(\w家)小女', r'\1幼子', text)
    text = re.sub(r'(\w家)独女', r'\1独子', text)
    text = re.sub(r'(\w家)长女', r'\1长子', text)
    text = re.sub(r'(\w家)次女', r'\1次子', text)
    
    # 及笄用于女性 → 弱冠（仅在明确女性上下文中替换，全局替换需谨慎）
    # 这里只做"及笄之年"→"弱冠之年"的安全替换
    # 更精确的上下文替换在 validator 中处理
    
    # 后宫位份不用带女字旁的字：妃→仪，嫔→使
    text = text.replace("妃嫔", "仪使")
    text = re.sub(r'([贵贤德淑丽惠庄敬端太])妃', r'\1仪', text)
    text = text.replace("妃", "仪")
    text = text.replace("嫔", "使")
    
    # ═══ P4-A fix7: 爵位体系翻转 ═══
    # 五等爵"公侯伯子男"→"公侯伯子女"
    text = text.replace("男爵", "女爵")
    text = text.replace("县男", "县女")
    
    # ═══ R2-20: 夫侍自称 "妾身"→"侍身" ═══
    # 本世界不存在女性"妾"，所有"妾"相关称谓转为"侍"系
    text = text.replace("妾身", "侍身")
    text = text.replace("妾室", "侍室")
    text = text.replace("小妾", "侍夫")
    text = text.replace("纳妾", "纳侍")
    text = text.replace("宠妾", "宠侍")
    text = text.replace("爱妾", "爱侍")
    text = text.replace("庶妾", "庶侍")
    text = text.replace("侧妾", "侧侍")
    
    # ═══ R2-21: "X母父"→"X家母父" ═══
    # 仅通过 prompt 规则引导 AI 使用正确格式，不做正则替换
    # 原因：正则 (?<![家祖的其])母父 → 家母父 会误伤大量正常用法
    # （如"拜见母父""孝敬母父""父母之命"等均被错误添加"家"）
    
    # ═══ P4-A fix6: 男性后代/亲属称谓修正 ═══
    
    # (1) 怀孕上下文：只有男性能怀孕，所以"儿子/女儿"+怀孕词=必然指男性→"男儿"
    text = re.sub(r'儿子(有孕|怀孕|临盆|临产|坐胎|怀了|有了身孕|害喜|孕吐)', r'男儿\1', text)
    text = re.sub(r'女儿(有孕|怀孕|临盆|临产|坐胎|怀了|有了身孕|害喜|孕吐)', r'男儿\1', text)
    
    # (2) 母/父亲探望已嫁男性后代：需要前文有明确的母/父亲上下文
    # "陈母以探子之名来访" → "陈母以探男之名来访"
    # 但不误改军事语境的"探子"（间谍/斥候）
    text = re.sub(
        r'((?:母|父亲|爹|婆婆|岳).{0,10})探子(之名|来访|之由|之便|之机|一番)',
        r'\1探男\2', text
    )
    
    # (3) "得知/听闻...儿子/女儿" + 怀孕上下文（较宽松匹配）
    text = re.sub(r'(得知|听闻|闻说|闻讯|知悉)(.{0,6})(儿子|女儿)(.{0,6})(有孕|怀孕|临盆|身孕)', 
                  lambda m: m.group(1) + m.group(2) + '男儿' + m.group(4) + m.group(5), text)
    
    # (4) DB-aware: 如果提供了已知男性角色名，修正"女儿（男名）"→"男儿（男名）"
    if male_names:
        for name in male_names:
            # "女儿（陈惠心）" → "男儿（陈惠心）"
            text = text.replace(f'女儿（{name}）', f'男儿（{name}）')
            text = text.replace(f'女儿({name})', f'男儿({name})')
            # "女儿陈惠心" → "男儿陈惠心"
            text = text.replace(f'女儿{name}', f'男儿{name}')
            # "儿子（陈惠心）" → "男儿（陈惠心）" （在本世界，儿子=女性，用于男性应改为男儿）
            text = text.replace(f'儿子（{name}）', f'男儿（{name}）')
            text = text.replace(f'儿子({name})', f'男儿({name})')
            text = text.replace(f'儿子{name}', f'男儿{name}')
    
    # ═══ fix#9: "男儿"误用于丈夫/夫侍 ═══
    # "男儿"仅指男性后代，不可用于称呼丈夫
    if spouse_names and '男儿' in text:
        # 模式1：句子中同时出现夫侍名字和"男儿" → 替换为"夫郎"
        for sname in spouse_names:
            for sent in re.split(r'[。！？；\n]', text):
                if sname in sent and '男儿' in sent:
                    text = text.replace(sent, sent.replace('男儿', '夫郎'))
        # 模式2：典型妻夫互动动词 + "男儿"（如"见男儿忧惧""令男儿垂泪"）
        _SPOUSE_CTX = r'(见|令|对|问|唤|叫|携|与|和|陪|安慰|安抚|哄|劝|拥|揽|怜|宠|冷落|疏远)'
        text = re.sub(rf'{_SPOUSE_CTX}男儿', rf'\1夫郎', text)
    
    # ═══ R8-fix#10: 夫郎误称妻子"我儿" ═══
    # "我儿"仅限长辈→晚辈，夫郎对妻子应称"妻君/妻主"
    # 安全性：只在夫侍是说话人（名字+动词紧邻）时替换，避免误伤"某人对夫侍说：我儿…"
    if spouse_names and '我儿' in text:
        _ELDER_WORDS = re.compile(r'母|父|婆|翁|公公|太太|长辈|老太|岳|娘亲|爹')
        _LISTENER_PREPS = re.compile(r'(?:对|向|与|跟|朝|问|告诉|嘱咐|叮嘱)')
        _DIALOG_VERBS = r'(?:道|说|言|曰|叹|想|念|思|盼|望|祈|默默|喃喃|低声|心中|暗想|暗道)'
        for sname in spouse_names:
            for sent in re.split(r'(?<=[。！？\n])', text):
                if sname not in sent or '我儿' not in sent:
                    continue
                if _ELDER_WORDS.search(sent):
                    continue
                # 夫侍名前有"对/向/跟" → 是听话人，不替换
                if _LISTENER_PREPS.search(sent.split(sname)[0][-6:] if sname in sent else ''):
                    continue
                # 夫侍名后紧跟对话/心理动词 → 是说话人，安全替换
                if re.search(rf'{re.escape(sname)}.{{0,8}}{_DIALOG_VERBS}', sent):
                    text = text.replace(sent, sent.replace('我儿', '妻君'))
    
    # ═══ P2-fix: 常见 AI 病句/搭配不当修正 ═══
    # "略嫌X" → "略显X"（"略嫌"含贬义批评，用于描述人物性格/外貌不当）
    text = re.sub(r'略嫌(清冷|孤高|稚嫩|青涩|浮躁|粗犷|单薄|寡淡|冷淡|沉闷|木讷|内向|拘谨|腼腆|瘦弱|文弱|柔弱)', r'略显\1', text)
    
    return text


def _fix_parent_addressing(text: str) -> str:
    """修正母父对女儿错误使用'妻君'的情况"""
    if not text:
        return text
    # 母父/母亲/父亲 + 对话动词 + ... + 妻君 → 我儿
    text = re.sub(
        r'((?:母父|母亲|父亲).{0,30}(?:道|说|言|曰|叮嘱|催促|劝).{0,60}?)妻君',
        lambda m: m.group(0).replace('妻君', '我儿'), text
    )
    return text


def _fix_all_strings(obj, fix_func):
    """
    P4A-fix#10: 递归遍历 JSON 对象，对所有字符串值应用修正函数。
    
    覆盖 fix_narrative_json 之前遗漏的字段（dynasty_update.*_status、
    sub_options、plotline_updates 等），确保 scan_violations 扫描时
    不会在未处理字段中发现残留的称谓违规。
    
    跳过的键名（不修正）：label, category, key, type, sex, event_type,
    new_career_path, new_career_rank — 这些是程序逻辑用的标识符。
    """
    # 不应修正的键名集合（程序标识符，非叙事文本）
    SKIP_KEYS = frozenset({
        "label", "category", "key", "type", "sex", "event_type",
        "new_career_path", "new_career_rank", "spouse_name", "rank",
        "action", "status", "direction", "stat_key",
    })
    
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in SKIP_KEYS:
                continue
            if isinstance(v, str) and v.strip():
                obj[k] = fix_func(v)
            elif isinstance(v, (dict, list)):
                _fix_all_strings(v, fix_func)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            if isinstance(item, str) and item.strip():
                obj[i] = fix_func(item)
            elif isinstance(item, (dict, list)):
                _fix_all_strings(item, fix_func)



# ═══ R8-fix#6/9: 银两数字编造检测与修正 ═══

_CN_DIGITS = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
              '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
_CN_UNITS = {'十': 10, '百': 100, '千': 1000, '万': 10000}

def _parse_chinese_number(s: str) -> int | None:
    """
    解析简单中文数字（0~99999），如"二十""三百六十""一千二百"。
    不匹配则返回 None。纯阿拉伯数字直接转换。
    """
    if not s:
        return None
    # 纯阿拉伯数字
    if s.isdigit():
        return int(s)
    # 负数前缀
    neg = False
    if s.startswith('负'):
        neg = True
        s = s[1:]
    if not s:
        return None
    
    result = 0
    current = 0
    for ch in s:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if current == 0 and unit == 10:
                current = 1  # "十两" = 10
            result += current * unit
            current = 0
        else:
            return None  # 无法解析的字符
    result += current  # 尾数（如"二十三"的"三"）
    return -result if neg else result


def _int_to_chinese(n: int) -> str:
    """将整数转为简单中文数字（0~9999），用于替换。"""
    if n < 0:
        return f"负{_int_to_chinese(-n)}"
    if n == 0:
        return "零"
    digits = '零一二三四五六七八九'
    if n < 10:
        return digits[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        r = ('' if tens == 1 else digits[tens]) + '十'
        if ones:
            r += digits[ones]
        return r
    if n < 1000:
        h, rest = divmod(n, 100)
        r = digits[h] + '百'
        if rest >= 10:
            r += _int_to_chinese(rest)
        elif rest > 0:
            r += '零' + digits[rest]
        return r
    if n < 10000:
        th, rest = divmod(n, 1000)
        r = digits[th] + '千'
        if rest >= 100:
            r += _int_to_chinese(rest)
        elif rest > 0:
            r += '零' + _int_to_chinese(rest)
        return r
    return str(n)  # 万以上直接用阿拉伯


def _fix_silver_fabrication(text: str, actual_silver: float) -> str:
    """
    R8-fix#6/9: 检测叙事文本中编造的主角银两余额数字，替换为正确值。
    
    极保守策略：
    1. 只匹配"明确陈述主角余额"的短语（仅余/存银/积蓄/银两不足...）
    2. 跳过引号内对话（可能是他人说话）
    3. 只在误差 >30% 且绝对差 >15两 时才替换
    4. 保持原文数字格式（中文→中文，阿拉伯→阿拉伯）
    """
    if not text:
        return text
    actual = round(actual_silver)
    
    # ── 余额陈述模式（高置信度） ──
    # 数字部分：中文数字或阿拉伯数字
    _NUM = r'([\d]+|[零一二三四五六七八九十百千万负]+)'
    
    # 模式列表：(regex, 数字在第几个捕获组, use_abs_for_replacement)
    patterns = [
        # "仅余/仅剩/只余/只剩/还剩/剩余/尚余 + (约/不过/不足)? + 数字 + (余)?两"
        (re.compile(rf'((?:仅余|仅剩|只余|只剩|还剩|剩余|尚余|所余)(?:约|不过|不足|不到)?){_NUM}(余?两)'), 1, False),
        # "手头/家中/府中 + (仅/只/尚/还)有? + 数字 + 两"
        (re.compile(rf'((?:手头|家中|府中|府上)(?:仅|只|尚|还)?有?){_NUM}(余?两)'), 1, False),
        # "存银/积蓄 + (仅/只/不过/不足/尚)?(有)? + 数字 + 两"
        (re.compile(rf'((?:存银|积蓄|家底)(?:仅|只|不过|不足|尚)?有?){_NUM}(余?两)'), 1, False),
        # "银两/银钱/银子 + 复合修饰语 + 数字 + 两"
        # 支持"已不足""仅剩""只剩"等复合修饰
        (re.compile(rf'((?:银两|银钱|银子)(?:已(?:不足|不到|不过)?|仅(?:余|剩)?|只(?:余|剩)?|不足|不到|不过|尚有|还有)){_NUM}(余?两)'), 1, False),
        # "负债/亏欠/倒欠/亏空 + (了)? + 数字 + (余)?两" → 用 abs(actual)
        (re.compile(rf'((?:负债|亏欠|倒欠|亏空)了?){_NUM}(余?两)'), 1, True),
    ]
    
    # ── 提取引号区间（跳过对话） ──
    quote_ranges = []
    _QUOTE_PAT = re.compile(
        '[\u300c\u300e\u201c\u2018].*?[\u300d\u300f\u201d\u2019]'  # 「」『』""''
    )
    for m in _QUOTE_PAT.finditer(text):
        quote_ranges.append((m.start(), m.end()))
    
    def _in_quotes(pos):
        return any(s <= pos < e for s, e in quote_ranges)
    
    for pat, num_group, use_abs in patterns:
        for m in pat.finditer(text):
            if _in_quotes(m.start()):
                continue  # 在对话引号内，跳过
            
            num_str = m.group(num_group + 1)  # +1 because group(0) is full match
            mentioned = _parse_chinese_number(num_str)
            if mentioned is None:
                continue
            
            # 用于替换的目标值：负债模式用绝对值
            target = abs(actual) if use_abs else actual
            
            # 误差检查：>30% 且绝对差 >15
            if target == 0:
                threshold_met = abs(mentioned) > 15
            else:
                threshold_met = (abs(mentioned - target) > abs(target) * 0.3 
                                and abs(mentioned - target) > 15)
            if not threshold_met:
                continue
            
            # 替换：保持格式
            if num_str.isdigit():
                replacement = str(target)
            else:
                replacement = _int_to_chinese(target)
            
            old_span = m.group(0)
            new_span = m.group(1) + replacement + m.group(num_group + 2)
            text = text.replace(old_span, new_span, 1)
            _log.info(f"  🔧 R8-fix#6/9: 银两数字修正 '{old_span}' → '{new_span}'（实际{actual}两）")
    
    return text


def fix_narrative_json(narrative: dict, db=None) -> dict:
    """
    对叙事 JSON 中所有文本字段进行称谓修正。
    
    P4A-fix#10 重写：使用递归遍历替代逐字段枚举，确保不遗漏任何文本字段。
    之前遗漏的字段包括：dynasty_update 的 emperor_status/dowager_status/
    empress_status/heirs_status/culture_change、options 的 sub_options、
    plotline_updates 的各文本字段等。
    
    Args:
        narrative: AI 返回的叙事 JSON
        db: GameDB 实例（可选）。提供时会收集已知男性角色名，用于上下文敏感替换。
    """
    # P4-A fix6: 收集已知男性角色名（夫郎全是男性 + 男性NPC）
    male_names = None
    spouse_names = None  # fix#9: 单独收集夫侍名，检测"男儿"误用
    if db:
        try:
            male_names = set()
            spouse_names = set()
            for spouse in db.get_spouses(alive=False):  # 包括已故的
                if spouse.name:
                    male_names.add(spouse.name)
                    spouse_names.add(spouse.name)
            for npc in db.get_npcs(alive=False):  # 包括已故的
                if npc.sex == "男" and npc.name:
                    male_names.add(npc.name)
            # 也包括男性奴仆（丫鬟等）
            for servant in db.get_servants(alive=False):
                if servant.sex == "男" and servant.name:
                    male_names.add(servant.name)
        except Exception:
            male_names = None  # DB 异常时降级为无名字模式
            spouse_names = None
    
    # fix#9: 创建便捷包装，自动传入 spouse_names
    # P2-fix: 同时链入 Prompt 泄露清理
    def _fix(text):
        text = fix_common_terminology(text, male_names, spouse_names)
        text = _strip_prompt_leaks(text)
        return text
    
    # P4A-fix#10: 递归修正所有字符串字段（替代逐字段枚举）
    _fix_all_strings(narrative, _fix)
    
    # P4B-fix: 在遍历列表前，过滤非dict项（防止 str.get() 崩溃）
    _sanitize_narrative_lists(narrative)
    
    # 修正母父对女儿的错误称呼（需要跨字段上下文，单独处理）
    import json as _json
    full_text = _json.dumps(narrative, ensure_ascii=False)
    if "妻君" in full_text:
        for evt in narrative.get("family_events", []):
            if "description" in evt:
                evt["description"] = _fix_parent_addressing(evt["description"])
        for npc in narrative.get("npc_updates", []):
            if "event" in npc:
                npc["event"] = _fix_parent_addressing(npc["event"])

    # ═══ R8-fix#6/9: 银两数字编造修正 ═══
    # 只修正叙事描述字段，不动标签/结构字段
    if db:
        try:
            protagonist = db.get_protagonist()
            actual_silver = protagonist.silver
            # 只对叙事文本字段做修正
            for evt in narrative.get("family_events", []):
                if "description" in evt and isinstance(evt["description"], str):
                    evt["description"] = _fix_silver_fabrication(evt["description"], actual_silver)
            for evt in narrative.get("national_events", []):
                if "description" in evt and isinstance(evt["description"], str):
                    evt["description"] = _fix_silver_fabrication(evt["description"], actual_silver)
            # options_context（选项引导语）
            if "options_context" in narrative and isinstance(narrative["options_context"], str):
                narrative["options_context"] = _fix_silver_fabrication(narrative["options_context"], actual_silver)
        except Exception as e:
            _log.info(f"  ℹ️ 银两修正跳过：{e}")

    return narrative


# ═══ P2-fix: Prompt / 字段名泄露清理 ═══

# AI 偶尔将内部 JSON 字段名或 Prompt 指令泄露到玩家可见文本中
# 例如：选项标题出现"（通过expense_changes调整）""参考property_updates"
_LEAKED_FIELD_NAMES = [
    "expense_changes", "property_updates", "npc_updates", "stat_changes",
    "career_update", "dynasty_update", "plotline_updates", "new_npcs",
    "options_context", "family_events", "national_events", "marriage_event",
    "pregnancy_announcement", "attr_desc_updates", "affinity_hint",
    "sub_options", "narrative_summary", "family_summary", "heirs_update",
    "heirs_status", "emperor_health", "emperor_status", "empress_health",
    "empress_status", "dowager_update", "dowager_status",
    "emperor_ability_score", "new_career_path", "new_career_rank",
    "monthly_income",
]

def _strip_prompt_leaks(text: str) -> str:
    """移除文本中泄露的 JSON 字段名和 Prompt 指令片段。"""
    if not text or not isinstance(text, str):
        return text
    # 移除括号包裹的字段名：（通过expense_changes调整）、(参考property_updates)
    for fn in _LEAKED_FIELD_NAMES:
        text = re.sub(rf'[（(][^）)]*{re.escape(fn)}[^）)]*[）)]', '', text)
        # 也处理无括号的直接引用："通过expense_changes" "使用property_updates"
        text = re.sub(rf'(?:通过|使用|参考|填写|输出|在)\s*{re.escape(fn)}\s*(?:来|进行|调整|更新|处理)?', '', text)
        # 裸字段名
        text = text.replace(fn, '')
    # 清理多余空格和标点
    text = re.sub(r'\s{2,}', ' ', text)
    text = re.sub(r'——\s*[）)]', '', text)  # 破折号后跟右括号
    text = re.sub(r'[（(]\s*[）)]', '', text)  # 空括号
    return text.strip()


def _sanitize_narrative_lists(narrative: dict):
    """
    P4B-fix: 清理叙事JSON中所有列表字段，过滤非dict项。
    
    AI 偶尔在应返回 [{"name": "...", "event": "..."}] 的列表中
    混入纯字符串（如 "张勇继续巡逻"），导致下游 .get() 崩溃。
    此函数在 fix_narrative_json 之后、所有业务处理之前执行，
    确保所有列表字段只包含 dict 元素。
    """
    _LIST_KEYS = [
        "national_events", "family_events", "npc_updates", "new_npcs",
        "options", "initial_options", "expense_changes", "property_updates",
    ]
    for key in _LIST_KEYS:
        items = narrative.get(key)
        if not isinstance(items, list):
            continue
        cleaned = []
        for item in items:
            if isinstance(item, dict):
                cleaned.append(item)
            elif isinstance(item, str) and item.strip():
                # 尝试将纯字符串转为 dict（常见于 npc_updates / family_events）
                if key == "npc_updates":
                    # "张勇：继续巡逻" → {"name": "张勇", "event": "继续巡逻"}
                    parts = item.split("：", 1) if "：" in item else item.split(":", 1)
                    if len(parts) == 2:
                        cleaned.append({"name": parts[0].strip(), "event": parts[1].strip()})
                    else:
                        cleaned.append({"name": item.strip(), "event": ""})
                elif key in ("national_events", "family_events"):
                    cleaned.append({"title": item.strip(), "description": ""})
                # 其他类型的字符串直接丢弃
        narrative[key] = cleaned


# ═══════════════════════════════════════════
# 夫郎入库逻辑（候选人 → 正式夫侍）
# ═══════════════════════════════════════════

# 位份/出身/子女月银等数据统一由 engine.game_data 加载（唯一事实源）。
# 数据文件缺失或契约不满足时在启动期硬失败（见 engine/data_contracts.py），
# 不再保留代码内的硬编码副本——那正是"数据与代码不一致"的温床。
from engine.game_data import (
    SPOUSE_RANK_LEVEL,
    SPOUSE_CAN_RAISE,
    ORIGIN_LEVEL,
    ORIGIN_LEVEL_ALIASES,
    ORIGIN_MATCH_RULES,
    CHILD_ALLOWANCE,
    WEDDING_COSTS_FILE,
    get_with_warn,
)

# 婚姻关键词（用于检测选项是否为婚姻类选择）
# ── 婚姻意向词：进入议亲流程，但不触发配偶入库 ──
_MARRIAGE_INTENT_KEYWORDS = ["议亲", "相亲", "看亲", "说亲", "提亲", "下聘"]
# ── 婚姻行动词：具体迎娶，触发配偶入库 ──
_MARRIAGE_ACTION_KEYWORDS = ["迎娶", "娶", "纳为", "纳", "成亲", "迎亲", "完婚", "大婚", "拜堂", "过门", "行大礼"]
# ── 合并（兼容旧代码中的 _MARRIAGE_KEYWORDS 引用）──
_MARRIAGE_KEYWORDS = _MARRIAGE_ACTION_KEYWORDS + _MARRIAGE_INTENT_KEYWORDS
_RANK_NAMES = list(SPOUSE_RANK_LEVEL.keys())  # ["正夫", "平夫", "侧夫", ...]


# ═══════════════════════════════════════════
# fix#8: 皇室年龄修正（防止AI擅自+1）
# ═══════════════════════════════════════════

def _fix_ages_in_text(ai_text: str, db_text: str) -> str:
    """
    将AI输出文本中的年龄替换为数据库当前值中的正确年龄。
    
    原理：从db_text中提取"称号→年龄"映射，然后在ai_text中
    找到相同称号的年龄并替换为正确值。
    
    支持格式：
    - "大皇子28岁" / "大皇子赵承明28岁" （heirs_info）
    - "陈氏 (82岁)" （dowager_info）
    """
    if not db_text or not ai_text:
        return ai_text
    
    import re
    
    age_map = {}  # {称号: 正确年龄字符串}
    
    # 模式1: 皇嗣 — "大皇子[可选名字]XX岁"
    # 称号如：大皇子、二皇子、三皇男、四皇子等
    for m in re.finditer(r'([大二三四五六七八九十]+皇[子男])[\u4e00-\u9fff]{0,6}?(\d+)岁', db_text):
        age_map[m.group(1)] = m.group(2)
    
    # 模式2: 太后 — "X氏 (XX岁)"
    for m in re.finditer(r'([\u4e00-\u9fff]氏)\s*\((\d+)岁\)', db_text):
        age_map[m.group(1)] = m.group(2)
    
    if not age_map:
        return ai_text
    
    # 在AI文本中替换错误年龄
    result = ai_text
    for identifier, correct_age in age_map.items():
        # 模式1: "大皇子[可选名字]XX岁" → 替换XX为正确值
        result = re.sub(
            rf'({re.escape(identifier)}[\u4e00-\u9fff]{{0,6}}?)(\d+)(岁)',
            rf'\g<1>{correct_age}\3',
            result
        )
        # 模式2: "X氏 (XX岁)" → 替换XX为正确值
        result = re.sub(
            rf'({re.escape(identifier)}\s*\()(\d+)(岁\))',
            rf'\g<1>{correct_age}\3',
            result
        )
    
    if result != ai_text:
        _log.info(f"  🔧 fix#8: 已修正皇室年龄（AI擅自修改→回退为系统值）")
    
    return result


# ═══════════════════════════════════════════
# R9-fix#5+#9: 皇嗣称号/性别一致性校验
# ═══════════════════════════════════════════

def _extract_heirs_from_info(heirs_info: str) -> list[dict]:
    """
    从 heirs_info 中提取皇嗣的称号、年龄信息。
    
    heirs_info 格式示例：
      "大皇子11岁（皇后所出）、二皇子8岁（德仪所出）、大皇男7岁（皇后所出）"
      "大皇子赵承明28岁；二皇男15岁"
    
    返回: [{"title": "大皇子", "age": 11, "sex": "女"}, ...]
    """
    import re
    heirs = []
    if not heirs_info or heirs_info in ("尚无皇嗣", "无", ""):
        return heirs
    
    for m in re.finditer(r'([大二三四五六七八九十]+皇[子男])[\u4e00-\u9fff]{0,6}?(\d+)岁', heirs_info):
        title = m.group(1)
        age = int(m.group(2))
        sex = "女" if "皇子" in title else "男"  # 皇子=女, 皇男=男
        heirs.append({"title": title, "age": age, "sex": sex})
    
    return heirs


def _validate_heirs_status(heirs_status: str, heirs_info: str) -> str:
    """
    R9-fix#5+#9: 校验并修正 heirs_status 中的称号/性别/年龄错误。
    
    1. 称号篡改修正：AI 将"二皇子"改写为"二皇男" → 恢复为正确称号
    2. 年龄修正：使用中文数字("十二岁")或阿拉伯数字("12岁") → 修正为正确值
    3. 未成年怀孕过滤：14岁以下皇嗣不可能有孕 → 删除相关描述
    """
    import re
    if not heirs_status or not heirs_info:
        return heirs_status
    
    heirs = _extract_heirs_from_info(heirs_info)
    if not heirs:
        return heirs_status
    
    result = heirs_status
    fixes_applied = []
    
    # ── 步骤1: 称号篡改修正 ──
    # 构建"错误称号→正确称号"映射
    # 例如 heirs_info 有 "二皇子" (女), AI 在 status 中写成 "二皇男" (男) → 修正回来
    correct_titles = {h["title"] for h in heirs}
    ordinals = ["大", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
    
    for h in heirs:
        title = h["title"]
        # 提取序齿前缀 (如"二") 和性别后缀 (如"皇子")
        for ordinal in ordinals:
            if title.startswith(ordinal):
                prefix = ordinal
                suffix = title[len(ordinal):]  # "皇子" 或 "皇男"
                # 构造错误称号（性别反转）
                wrong_suffix = "皇男" if suffix == "皇子" else "皇子"
                wrong_title = prefix + wrong_suffix
                # 如果错误称号不在正确列表中（避免误伤——比如同时存在"二皇子"和"二皇男"）
                if wrong_title not in correct_titles:
                    if wrong_title in result:
                        result = result.replace(wrong_title, title)
                        fixes_applied.append(f"称号修正：{wrong_title}→{title}")
                break
    
    # ── 步骤2: 年龄修正（阿拉伯数字） ──
    # heirs_status 中可能出现 "大皇子：12岁..." → 修正为正确年龄
    for h in heirs:
        title_escaped = re.escape(h["title"])
        correct_age = h["age"]
        # 匹配 "称号：...XX岁" 或 "称号...XX岁" 格式中的阿拉伯数字年龄
        def _fix_arabic_age(m):
            found_age = int(m.group(2))
            if found_age != correct_age:
                fixes_applied.append(f"{h['title']}年龄：{found_age}→{correct_age}")
                return f"{m.group(1)}{correct_age}{m.group(3)}"
            return m.group(0)
        result = re.sub(
            rf'({title_escaped}.{{0,15}}?)(\d+)(岁)',
            _fix_arabic_age, result
        )
    
    # ── 步骤3: 年龄修正（中文数字） ──
    cn_num_map = {
        "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
        "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
        "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
        "二十一": 21, "二十二": 22, "二十三": 23, "二十四": 24, "二十五": 25,
        "二十六": 26, "二十七": 27, "二十八": 28, "二十九": 29, "三十": 30,
    }
    reverse_cn = {v: k for k, v in cn_num_map.items()}
    
    for h in heirs:
        title_escaped = re.escape(h["title"])
        correct_age = h["age"]
        # 匹配 "称号：...中文数字岁" 格式
        cn_num_pattern = "|".join(sorted(cn_num_map.keys(), key=len, reverse=True))
        def _fix_cn_age(m, _h=h, _correct=correct_age):
            cn_str = m.group(2)
            found_age = cn_num_map.get(cn_str, -1)
            if found_age > 0 and found_age != _correct:
                correct_cn = reverse_cn.get(_correct, str(_correct))
                fixes_applied.append(f"{_h['title']}中文年龄：{cn_str}→{correct_cn}")
                return f"{m.group(1)}{correct_cn}{m.group(3)}"
            return m.group(0)
        result = re.sub(
            rf'({title_escaped}.{{0,15}}?)({cn_num_pattern})(岁)',
            _fix_cn_age, result
        )
    
    # ── 步骤4: R9-fix#4 未成年怀孕过滤 ──
    pregnancy_keywords = ["有孕", "怀孕", "怀胎", "身孕", "有了身孕", "临盆", "待产", "临产"]
    for h in heirs:
        if h["age"] < 14:
            title_escaped = re.escape(h["title"])
            # heirs_status 格式: "大皇男：描述内容；二皇子：描述内容"
            # 找到该皇嗣的描述片段（从"称号："到下一个"称号："或结尾）
            segment_match = re.search(
                rf'{title_escaped}[：:].+?(?=[大二三四五六七八九十]+皇[子男][：:]|$)',
                result
            )
            if not segment_match:
                continue
            segment = segment_match.group(0)
            has_pregnancy = any(kw in segment for kw in pregnancy_keywords)
            if not has_pregnancy:
                continue
            
            # 逐个移除包含怀孕关键词的分句
            cleaned = segment
            for kw in pregnancy_keywords:
                if kw in cleaned:
                    # 删除包含该关键词的逗号分隔的分句
                    cleaned = re.sub(rf'[，,]?[^，,；;：:]*{re.escape(kw)}[^，,；;]*', '', cleaned)
            # 清理残余标点
            cleaned = re.sub(r'[：:][，,]', '：', cleaned)  # "称号：，剩余" → "称号：剩余"
            cleaned = re.sub(r'[，,]{2,}', '，', cleaned)
            cleaned = cleaned.rstrip("，,")
            if cleaned != segment:
                result = result.replace(segment, cleaned)
                fixes_applied.append(f"移除{h['title']}({h['age']}岁)不合理怀孕描述")
    
    if fixes_applied:
        for fix in fixes_applied:
            _log.info(f"  🔧 R9-fix#5/9/4: {fix}")
    
    return result


def _remove_underage_pregnancy_from_empress_status(empress_status: str, heirs_info: str) -> str:
    """
    R9-fix#4: 检查 empress_status 中是否提及未成年皇嗣有孕，并移除相关句段。
    例如："悉心照料有孕的大皇男" → 如大皇男仅7岁，移除该分句。
    
    精确匹配策略：只处理"怀孕关键词"和"皇嗣称号"直接关联的情况，
    避免误伤同一句中提到的其他皇嗣。
    """
    import re
    if not empress_status or not heirs_info:
        return empress_status
    
    heirs = _extract_heirs_from_info(heirs_info)
    if not heirs:
        return empress_status
    
    # 构建未成年皇嗣称号集合
    underage_titles = {h["title"] for h in heirs if h["age"] < 14}
    if not underage_titles:
        return empress_status
    
    pregnancy_keywords = ["有孕", "怀孕", "怀胎", "身孕", "临盆", "待产", "临产"]
    result = empress_status
    
    for title in underage_titles:
        age = next(h["age"] for h in heirs if h["title"] == title)
        title_esc = re.escape(title)
        for kw in pregnancy_keywords:
            kw_esc = re.escape(kw)
            # 模式1: "有孕的大皇男" — 关键词在前，称号紧跟
            # 匹配包含此模式的整个逗号分句
            p1 = rf'[^，,。；;]*{kw_esc}.{{0,5}}{title_esc}[^，,。；;]*'
            m1 = re.search(p1, result)
            if m1:
                result = result.replace(m1.group(0), "").strip()
                _log.info(f"  🔧 R9-fix#4: 从empress_status中移除{title}({age}岁)不合理怀孕描述")
            
            # 模式2: "大皇男有孕/怀孕" — 称号在前，关键词紧跟
            p2 = rf'[^，,。；;]*{title_esc}.{{0,5}}{kw_esc}[^，,。；;]*'
            m2 = re.search(p2, result)
            if m2:
                result = result.replace(m2.group(0), "").strip()
                _log.info(f"  🔧 R9-fix#4: 从empress_status中移除{title}({age}岁)不合理怀孕描述")
    
    # 清理残余标点
    result = re.sub(r'[，,]{2,}', '，', result)
    result = result.strip("，, ")
    
    return result


# ═══════════════════════════════════════════
# P2-1.1: 出身等级解析
# ═══════════════════════════════════════════

def resolve_origin_level(origin_text: str) -> int:
    """
    从出身文本中解析出身等级数值。
    
    优先精确匹配 ORIGIN_LEVEL，然后尝试 ORIGIN_LEVEL_ALIASES 中的关键词。
    
    示例：
      "寒门" → 2
      "书香门第" → 4
      "商户之男" → 3
      "江南望族" → 5（含"望族"→官宦）
    """
    if not origin_text:
        return 0
    
    # 精确匹配
    if origin_text in ORIGIN_LEVEL:
        return ORIGIN_LEVEL[origin_text]
    
    # 别名匹配（长关键词优先）
    sorted_aliases = sorted(ORIGIN_LEVEL_ALIASES.items(), key=lambda x: len(x[0]), reverse=True)
    for alias, level in sorted_aliases:
        if alias in origin_text:
            return level
    
    # 兜底关键词推断
    _FALLBACK = [
        ("勋", 6), ("侯", 6), ("爵", 6),
        ("官", 5), ("宦", 5), ("仕", 5), ("望族", 5),
        ("书香", 4), ("读书", 4), ("教", 4),
        ("商", 3), ("铺", 3), ("贾", 3),
        ("寒", 2),
        ("农", 1), ("庄", 1), ("田", 1),
    ]
    for kw, level in _FALLBACK:
        if kw in origin_text:
            return level
    
    return 0  # 无法解析


def validate_origin_match(protagonist_origin_level: int, spouse_origin_level: int,
                          rank: str, is_remarriage: bool = False,
                          is_promotion: bool = False) -> tuple[bool, str]:
    """
    P2-1.2~1.4: 校验出身匹配规则
    
    Returns:
        (is_valid, warning_message)
    """
    if protagonist_origin_level == 0 or spouse_origin_level == 0:
        return True, ""  # 无法判断，放行
    
    diff = spouse_origin_level - protagonist_origin_level
    
    if is_promotion:
        # P2-1.4: 侧室扶正，出身可以很低
        if diff < -4:
            return False, f"出身差距过大（主角{protagonist_origin_level}级，夫郎{spouse_origin_level}级）"
        return True, ""
    
    if rank == "正夫":
        if is_remarriage:
            # P2-1.3: 续弦，允许低2级
            if diff < -2:
                return False, f"续弦正夫出身过低（主角{protagonist_origin_level}级，夫郎{spouse_origin_level}级，续弦容差2级）"
            elif diff > 1:
                return False, f"续弦正夫出身过高（主角{protagonist_origin_level}级，夫郎{spouse_origin_level}级）"
        else:
            # P2-1.2: 正夫，±1范围
            if abs(diff) > 1:
                return False, f"正夫出身不匹配（主角{protagonist_origin_level}级，夫郎{spouse_origin_level}级，允许±1）"
        return True, ""
    
    # 非正夫（侧夫及以下）：出身限制更宽松
    return True, ""


def _generate_ability_desc(candidate) -> str:
    """
    P2-2.1: 根据候选人属性生成能力评价文字
    
    综合 ability 分数 + personality + origin 生成简短评价
    """
    ability = getattr(candidate, 'ability', 50)
    personality = getattr(candidate, 'personality', '')
    
    # 能力等级描述
    if ability >= 85:
        level_desc = "出类拔萃"
    elif ability >= 70:
        level_desc = "才能出众"
    elif ability >= 55:
        level_desc = "中规中矩"
    elif ability >= 40:
        level_desc = "略显平庸"
    else:
        level_desc = "资质一般"
    
    # 根据性格推断技能方向
    skill_hints = []
    if personality:
        skill_map = {
            "温文": "持家", "贤淑": "持家", "勤劳": "持家", "朴实": "持家",
            "精明": "理财", "伶俐": "理财", "聪慧": "理财",
            "温柔": "男红", "柔": "男红", "细腻": "男红",
            "刚烈": "治家", "果断": "治家", "严": "治家",
        }
        for kw, skill in skill_map.items():
            if kw in personality:
                skill_hints.append(skill)
                break
    
    if skill_hints:
        return f"{level_desc}，擅{skill_hints[0]}（{ability}分）"
    return f"{level_desc}（{ability}分）"


# ═══════════════════════════════════════════
# P4-1.1: 属性描述文字系统
# ═══════════════════════════════════════════

# 属性分档标准及默认描述模板
_ATTR_TIER_DESCS = {
    "appearance": {
        (95, 100): "倾国之姿，世所罕见",
        (80, 94): "容貌出众，气质不凡",
        (60, 79): "清秀端庄，眉目有致",
        (40, 59): "容貌平平，胜在端正",
        (20, 39): "相貌普通，不甚出众",
        (0, 19): "面容丑陋",
    },
    "intelligence": {
        (95, 100): "经天纬地之才",
        (80, 94): "才思敏捷，学富五车",
        (60, 79): "心思敏捷，颇有悟性",
        (40, 59): "资质中等，尚可培养",
        (20, 39): "学业迟钝，不善读书",
        (0, 19): "愚钝不堪",
    },
    "leadership": {
        (95, 100): "雄才伟略，号令天下",
        (80, 94): "统御有方，众人敬服",
        (60, 79): "初具领导风范",
        (40, 59): "统率一般，有待磨练",
        (20, 39): "尚未展露领导才能",
        (0, 19): "毫无统率之能",
    },
    "martial": {
        (95, 100): "万人敌，武艺超群",
        (80, 94): "武艺精湛，勇冠三军",
        (60, 79): "身体强健，可习武防身",
        (40, 59): "体格尚可，略通武艺",
        (20, 39): "体格纤弱，不善武艺",
        (0, 19): "体弱多病，手无缚鸡之力",
    },
    "worldliness": {
        (95, 100): "洞察秋毫，左右逢源",
        (80, 94): "老成持重，精通世故",
        (60, 79): "通晓人情，处事得体",
        (40, 59): "尚知进退，略谙世事",
        (20, 39): "涉世未深，略显青涩",
        (0, 19): "懵懂无知",
    },
    "reputation": {
        (95, 100): "名满天下，威震四方",
        (80, 94): "声名远播，人尽皆知",
        (60, 79): "小有名气，渐为人知",
        (40, 59): "籍籍无名",
        (20, 39): "名声不佳，颇有微词",
        (0, 19): "声名狼藉，人人唾弃",
    },
    "power": {
        (95, 100): "权倾朝野",
        (80, 94): "位高权重",
        (60, 79): "渐有势力",
        (40, 59): "小有根基",
        (20, 39): "人微言轻",
        (0, 19): "微末之身",
    },
}


def _generate_default_attr_desc(attr_name: str, value: int) -> str:
    """根据属性名和数值生成默认描述（当 AI 未提供时的兜底）"""
    tiers = _ATTR_TIER_DESCS.get(attr_name, {})
    for (lo, hi), desc in tiers.items():
        if lo <= value <= hi:
            return desc
    return ""


def _ensure_attr_descs(protag_data: dict):
    """
    P4-1.1: 确保主角数据中所有属性描述字段都有值。
    如果 AI 未生成描述，则根据数值自动生成默认描述。
    """
    desc_fields = {
        "appearance_desc": "appearance",
        "intelligence_desc": "intelligence",
        "leadership_desc": "leadership",
        "martial_desc": "martial",
        "worldliness_desc": "worldliness",
        "reputation_desc": "reputation",
        "power_desc": "power",
    }
    for desc_field, value_field in desc_fields.items():
        if not protag_data.get(desc_field):
            value = protag_data.get(value_field, 50)
            try:
                value = int(float(str(value)))
            except (ValueError, TypeError):
                value = 50
            protag_data[desc_field] = _generate_default_attr_desc(value_field, value)


def get_attr_tier(value: int) -> int:
    """返回属性所在的档次（0-5），用于判断是否跨档"""
    if value >= 95: return 5
    if value >= 80: return 4
    if value >= 60: return 3
    if value >= 40: return 2
    if value >= 20: return 1
    return 0


# 婚姻标题里常见的动作/落款后缀：提取人名时需要剥离（如"石安柔过门"）
_MARRIAGE_TITLE_SUFFIXES = (
    "过门", "进门", "入府", "进府", "迎亲", "成亲", "完婚", "大婚",
    "拜堂", "行大礼", "成婚", "结亲", "为夫", "为妻",
) + tuple(_RANK_NAMES)


def _strip_title_junk(name: str) -> str:
    """剥离标题中提取到的动作/语气/位份后缀，返回候选人名。"""
    name = (name or "").strip(" 　，。；：、！？,.;:!?\"'")
    changed = True
    while changed and name:
        changed = False
        for suffix in _MARRIAGE_TITLE_SUFFIXES:
            if name.endswith(suffix) and len(name) - len(suffix) >= 2:
                name = name[:-len(suffix)].strip(" 　，。；：、！？,.;:!?\"'")
                changed = True
                break
        if name and name[-1] in "了吧呢啊呀哦嘛":
            name = name[:-1].strip(" 　，。；：、！？,.;:!?")
            changed = True
    return name


def _extract_spouse_info_from_title(title: str) -> tuple[str, str]:
    """
    从选项标题中提取夫郎名字和位份。

    例如：
      "迎娶李淑文为正夫" → ("李淑文", "正夫")
      "纳王柔秋为侧夫" → ("王柔秋", "侧夫")
      "迎娶张惠兰" → ("张惠兰", "")
      "择日迎娶石安柔过门" → ("石安柔", "")   # Gate 3 冒烟修复：剥离"过门"后缀

    Returns:
        (name, rank) — rank 为空表示标题中未指明位份
    """
    if not title:
        return "", ""

    # 先尝试提取位份
    rank = ""
    for r in _RANK_NAMES:
        if r in title:
            rank = r
            break

    # 提取名字：在婚姻动作词之后、"为XXX"之前
    name = ""
    for keyword in _MARRIAGE_KEYWORDS:
        if keyword in title:
            after_keyword = title.split(keyword, 1)[1]
            name = after_keyword.split("为", 1)[0] if "为" in after_keyword else after_keyword
            break

    name = _strip_title_junk(name)
    # 兜底：剥离后仍不像人名时，取其中第一个合法的 2-4 字片段
    if name and not _looks_like_person_name(name):
        for match in re.finditer(r"[\u4e00-\u9fa5]{2,4}", name):
            candidate = _strip_title_junk(match.group(0))
            if _looks_like_person_name(candidate):
                name = candidate
                break
    return name, rank


# ═══════════════════════════════════════════
# P3-2.5: 好感度初始值动态计算
# ═══════════════════════════════════════════

def _calculate_initial_affection(rank: str, p_origin_level: int, s_origin_level: int,
                                  is_remarriage: bool = False, is_promotion: bool = False) -> int:
    """
    根据婚姻类型、位份、出身匹配度动态计算新娶夫郎的初始好感。

    基准：
    - 正夫初婚：75（明媒正娶，地位尊崇）
    - 平夫/侧夫：65（非正室，心理落差）
    - 贵侍/良侍等：60
    - 偏房/陪房/通房/外室：55（地位低微）

    调整因子：
    - 出身匹配良好(±0级)：+5
    - 出身低于主角2级以上：-5（自卑/不甘）
    - 续弦：-5（对前任正夫的阴影）
    - 侧室扶正：-8（后宅旧怨积累）
    - 随机波动：±5
    """
    import random as _rand

    # 基准好感（按位份）
    rank_base = {
        "正夫": 75, "平夫": 65, "侧夫": 63,
        "贵侍": 60, "良侍": 58, "奉侍": 56,
        "侍夫": 55, "偏房": 53, "陪房": 50,
        "通房": 48, "外室": 45,
    }
    base = rank_base.get(rank, 65)

    # 出身匹配调整
    if p_origin_level > 0 and s_origin_level > 0:
        origin_diff = p_origin_level - s_origin_level  # 正数 = 主角出身更高
        if abs(origin_diff) <= 0:
            base += 5   # 门当户对，双方满意
        elif origin_diff >= 2:
            base -= 5   # 夫郎出身远低于主角，可能自卑/不甘

    # 续弦惩罚
    if is_remarriage:
        base -= 5

    # 侧室扶正惩罚（曾为低位份，与后宅其他人有旧怨）
    if is_promotion:
        base -= 8

    # 随机波动
    base += _rand.randint(-5, 5)

    return max(40, min(90, base))


# ═══════════════════════════════════════════
# R8-fix#4: 婚姻经济系统
# ═══════════════════════════════════════════

@dataclass
class MarriageCostInfo:
    """婚姻经济计算结果，传递给叙事生成和费用扣除。"""
    spouse_name: str
    final_rank: str
    bride_price: int
    wedding_cost: int
    total_cost: int
    wedding_tier: str        # "简办" / "正常" / "隆重"
    tier_source: str         # "关键词" / "财力自动"
    affection_delta: int
    reputation_delta: int
    narrative_hint: str      # 传给AI的描写提示


def _load_wedding_config() -> dict:
    """婚仪经济配置（由 engine.game_data 统一加载；缺失时启动期已硬失败）。"""
    return WEDDING_COSTS_FILE


def suggest_wedding_tier(silver: float, base_cost: float) -> str:
    """根据财力给出建议档次（用于选项预览）。"""
    if base_cost <= 0:
        return "正常"
    cfg = _load_wedding_config()
    thresholds = cfg.get("tier_auto_thresholds", {})
    force_simple = thresholds.get("force_simple_below", 1.5)
    suggest_grand = thresholds.get("suggest_grand_above", 5.0)
    ratio = silver / base_cost if base_cost > 0 else 999
    if ratio < force_simple:
        return "简办"
    elif ratio >= suggest_grand:
        return "隆重"
    return "正常"


def determine_wedding_tier(silver: float, base_wedding_cost: float,
                           choice_title: str) -> tuple:
    """
    确定婚宴档次。优先级：关键词覆盖 > 财力自动判定。
    返回 (tier_name, tier_multiplier, tier_source)。
    """
    cfg = _load_wedding_config()
    tier_mult_table = cfg.get("tier_multiplier", {"简办": 0.4, "正常": 1.0, "隆重": 2.0})
    keyword_map = cfg.get("tier_keywords", {})

    # 关键词覆盖
    for tier_name, keywords in keyword_map.items():
        for kw in keywords:
            if kw in choice_title:
                mult = tier_mult_table.get(tier_name, 1.0)
                return tier_name, mult, "关键词"

    # 财力自动判定
    tier_name = suggest_wedding_tier(silver, base_wedding_cost)
    mult = tier_mult_table.get(tier_name, 1.0)
    return tier_name, mult, "财力自动"


def _calculate_marriage_costs(db: GameDB, candidate_data: dict, final_rank: str,
                              choice_title: str, is_remarriage: bool = False) -> MarriageCostInfo:
    """
    计算婚姻全部经济支出。
    
    总支出 = 聘礼（固定）+ 婚宴（可变）
    婚宴 = 基准 × 位份系数 × 档次系数 × 续弦系数
    """
    cfg = _load_wedding_config()
    protagonist = db.get_protagonist()

    # 1. 聘礼
    bride_price = candidate_data.get("bride_price", 0)
    if not bride_price:
        spouse_origin_level = resolve_origin_level(candidate_data.get("origin", ""))
        bp_table = cfg.get("bride_price_estimate", {})
        if spouse_origin_level > 0:
            bride_price = get_with_warn(
                bp_table, str(spouse_origin_level), 10, "wedding.bride_price"
            )
        else:
            # 出身文本无法解析（常见于 NPC 兜底候选人）：按中位兜底，不视为数据缺键
            bride_price = 10
            _log.info("  ℹ️ 夫郎出身等级未知，聘礼按 10 两兜底")

    # 2. 婚宴基准（主角出身决定）
    p_origin_level = getattr(protagonist, 'origin_level', 0)
    if p_origin_level == 0:
        p_origin_level = resolve_origin_level(protagonist.origin)
    base_table = cfg.get("wedding_base_cost", {})
    if p_origin_level > 0:
        base_cost = get_with_warn(base_table, str(p_origin_level), 25, "wedding.base_cost")
    else:
        base_cost = 25
        _log.info("  ℹ️ 主角出身等级未知，婚宴基准按 25 两兜底")

    # 3. 位份系数
    rank_mult_table = cfg.get("rank_multiplier", {})
    rank_mult = get_with_warn(rank_mult_table, final_rank, 1.0, "wedding.rank_multiplier")
    base_wedding = base_cost * rank_mult

    # 4. 档次判定
    silver = getattr(protagonist, 'silver', 0) or 0
    available_for_wedding = max(0, silver - bride_price)
    tier_name, tier_mult, tier_source = determine_wedding_tier(
        available_for_wedding, base_wedding, choice_title
    )

    # 5. 续弦系数
    remarriage_mult = cfg.get("remarriage_multiplier", 0.7) if is_remarriage else 1.0

    # 6. 最终计算
    wedding_cost = max(1, round(base_wedding * tier_mult * remarriage_mult))
    total_cost = bride_price + wedding_cost

    # 7. 效果
    tier_effects = cfg.get("tier_effects", {}).get(tier_name, {})
    affection_delta = tier_effects.get("affection_delta", 0)
    reputation_delta = tier_effects.get("reputation_delta", 0)

    # 8. 叙事提示
    spouse_name = candidate_data.get("name", "夫郎")
    narrative_hints = {
        "简办": f"婚礼从简，仅摆薄酒数席。{spouse_name}虽未言语，面上难掩失落。街坊邻里私下议论。",
        "正常": f"婚礼按礼制操办，宾客盈门，{spouse_name}凤冠霞帔，场面体面周全。",
        "隆重": f"婚礼大操大办，十里红妆，鞭炮连天。{spouse_name}风光出嫁，全城瞩目，一时传为佳话。",
    }
    narrative_hint = narrative_hints.get(tier_name, "")
    if is_remarriage:
        narrative_hint += "（续弦婚礼，规制略减，但礼数不缺。）"

    _log.info(f"  💒 婚姻经济：聘礼{bride_price}两 + 婚宴({tier_name}){wedding_cost}两 = {total_cost}两")
    _log.info(f"     档次来源：{tier_source} | 好感{affection_delta:+d} | 名声{reputation_delta:+d}")

    return MarriageCostInfo(
        spouse_name=spouse_name,
        final_rank=final_rank,
        bride_price=bride_price,
        wedding_cost=wedding_cost,
        total_cost=total_cost,
        wedding_tier=tier_name,
        tier_source=tier_source,
        affection_delta=affection_delta,
        reputation_delta=reputation_delta,
        narrative_hint=narrative_hint,
    )


def _recalculate_quarterly_totals(result: TurnResult):
    """注入婚姻一次性费用后重新计算季度汇总。"""
    # 重新汇总 one_time_expenses（包含新增的婚姻费用）
    new_one_time_total = round(sum(amt for _, amt, _ in result.one_time_expenses))
    
    # 从 quarterly_breakdown 获取原始收支数据
    qb = result.quarterly_breakdown
    if not qb:
        return
    totals = qb.get("totals", {})
    quarterly_income = totals.get("quarterly_income", 0)
    quarterly_regular_expense = totals.get("quarterly_regular_expense", 0)
    
    # 重新计算
    total_expense = quarterly_regular_expense + new_one_time_total
    net_change = quarterly_income - total_expense
    
    result.silver_change = net_change
    totals["quarterly_one_time"] = new_one_time_total
    totals["quarterly_total_expense"] = total_expense
    totals["net_change"] = net_change
    qb["one_time_expenses"] = result.one_time_expenses


def _migrate_npc_narrative_to_spouse(db: GameDB, npc, spouse) -> bool:
    """
    把 NPC 的 notes/life_events 迁移进 spouse.notes（隐藏规则 #24）。

    返回是否发生了迁移；重复调用不会重复追加（幂等）。
    """
    parts = []
    npc_notes = (npc.notes or "").strip()
    if npc_notes:
        parts.append(f"入府前近况：{npc_notes}")
    life_events = (npc.life_events or "").strip()
    if life_events and life_events != "[]":
        parts.append(f"入府前经历：{life_events}")
    if not parts:
        return False

    existing_notes = (spouse.notes or "").strip()
    migrated_text = "；".join(parts)
    if migrated_text in existing_notes:  # 幂等：已迁移过则不重复追加
        return False
    new_notes = f"{existing_notes}｜{migrated_text}" if existing_notes else migrated_text
    db.update_spouse(spouse.id, notes=new_notes)
    return True


def _cleanup_stale_spouse_npcs(db: GameDB):
    """
    P0-B fix#2: 旧存档清理（每回合执行，幂等）。

    扫描 npcs 表中与 spouses 表重名且仍在世的记录：先迁移 notes/life_events
    到配偶 notes（隐藏规则 #24），再把 NPC 标记为 is_alive=False。

    只清理男性 NPC（本作夫侍均为男性），避免误伤同名的女性 NPC。
    """
    # alive=False → 返回全部配偶（含已故），用名字建索引
    spouses_by_name = {}
    for spouse in db.get_spouses(alive=False):
        spouses_by_name.setdefault(spouse.name, spouse)
    if not spouses_by_name:
        return

    cleaned = 0
    for npc in db.get_npcs(alive=True):
        spouse = spouses_by_name.get(npc.name)
        if not spouse:
            continue
        if npc.sex != "男":
            _log.warning(
                f"  ⚠️ 旧存档清理跳过：NPC「{npc.name}」(id={npc.id}, 性别={npc.sex})"
                f"与配偶重名但性别不符，未自动清理（如需清理请人工确认）"
            )
            continue
        if _migrate_npc_narrative_to_spouse(db, npc, spouse):
            _log.info(f"  🔄 旧存档清理：已迁移NPC「{npc.name}」的叙事信息到配偶notes")
        db.update_npc(
            npc.id,
            is_alive=False,
            notes=(npc.notes or "") + " [旧存档清理：已是配偶，从NPC表移除]",
        )
        _log.info(f"  🧹 旧存档清理：NPC「{npc.name}」(id={npc.id})已是配偶，标记为已故")
        cleaned += 1
    if cleaned:
        _log.info(f"  🧹 旧存档清理完成：共清理 {cleaned} 条重复NPC记录")


def _cleanup_npc_after_spouse_enrollment(db: GameDB, spouse_name: str, spouse_id: int):
    """
    P0-B fix#1: 配偶入库后，将 npcs 表中的同名记录标记为已故。
    
    迁移有价值的叙事信息（notes、life_events）到 spouses.notes，
    然后将 NPC 标记为 is_alive=False，使其自动从：
      - serialize_npcs（前端人物Tab）
      - select_npcs_for_update（叙事prompt人物一览）
      - select_active_npcs（NPC自主行为调度）
    中过滤掉。
    """
    npc = db.get_npc_by_name(spouse_name, alive=True)
    if not npc:
        return

    spouse = next((s for s in db.get_spouses(alive=False) if s.id == spouse_id), None)
    if spouse and _migrate_npc_narrative_to_spouse(db, npc, spouse):
        _log.info(f"  🔄 已迁移NPC「{spouse_name}」的叙事信息到配偶notes")

    # 标记 NPC 为已故（保留历史数据，不物理删除）
    db.update_npc(npc.id, is_alive=False,
                  notes=(npc.notes or "") + f" [已入府为配偶，spouse_id={spouse_id}]")
    _log.info(f"  🔄 已将NPC「{spouse_name}」(id={npc.id})标记为已故（已转为配偶）")


def _try_enroll_spouse(db: GameDB, choice_title: str, current_turn: int) -> tuple:
    """
    检测玩家选择是否为婚姻类选项。
    如果是，从 spouse_candidates 表中找到对应候选人，写入 spouses 表。
    
    此函数在 execute_turn 的早期阶段调用（在数值计算之前），
    确保新夫侍的月银等在当回合就能正确计入收支。
    
    多选支持：如果 choice_title 是 "议亲娶夫；游学访友" 格式，
    拆分后逐个子标题检测，只处理婚姻相关的子标题。
    
    意向 vs 行动：
    - "议亲""相亲""提亲"等是意向词，不触发配偶入库（只进入流程）
    - "迎娶XX为正夫""纳XX"等是行动词，触发配偶入库
    
    返回：(origin_mismatch_hint, marriage_cost) 元组。
      - origin_mismatch_hint: 出身不匹配时的叙事提示字符串，否则 None
      - marriage_cost: MarriageCostInfo 实例，非婚姻选择时为 None
    """
    # ── 拆分多选标题，逐个子标题检测 ──
    sub_titles = [t.strip() for t in choice_title.split("；")]
    
    marriage_sub = None   # 命中的婚姻子标题
    is_action = False     # 是否为具体迎娶行动
    
    for sub in sub_titles:
        # 先检查行动词（优先级高于意向词）
        if any(kw in sub for kw in _MARRIAGE_ACTION_KEYWORDS):
            marriage_sub = sub
            is_action = True
            break
        # 再检查意向词
        if any(kw in sub for kw in _MARRIAGE_INTENT_KEYWORDS):
            marriage_sub = sub
            is_action = False
            # 不 break，继续找可能的行动词
    
    if not marriage_sub:
        return None, None
    
    # ── 意向词（议亲/相亲/提亲）：不入库，仅记录日志 ──
    if not is_action:
        _log.info(f"  💍 检测到婚姻意向：{marriage_sub}（进入议亲流程，暂不入库配偶）")
        return None, None
    
    # ── 行动词（迎娶/纳/成亲）：提取配偶名字并入库 ──
    # 用单个子标题（而非整个多选字符串）提取配偶信息
    spouse_name, title_rank = _extract_spouse_info_from_title(marriage_sub)
    if not spouse_name:
        _log.warning(f"  ⚠️ 检测到婚姻选项但无法提取夫郎名字：{marriage_sub}")
        return None, None
    
    # 安全检查：提取出的"名字"是否为真实人名（至少2个字且非通用词）
    # 例如"议亲娶夫"中提取的"夫"、"娶夫郎"中的"夫郎"都不是真实人名
    _GENERIC_WORDS = {"夫", "夫郎", "夫人", "正夫", "侧夫", "平夫", "人", "亲"}
    if len(spouse_name) < 2 or spouse_name in _GENERIC_WORDS:
        _log.info(f"  💍 检测到通用婚姻表述：{marriage_sub}（非具体迎娶，暂不入库配偶）")
        return None, None
    if not spouse_name:
        _log.warning(f"  ⚠️ 检测到婚姻选项但无法提取夫郎名字：{marriage_sub}")
        return None, None
    
    # 从 spouse_candidates 表查找
    candidate = db.get_candidate_by_name(spouse_name)
    if not candidate:
        # ═══ R2-01 兜底：从 NPCs 表查找同名男性 NPC ═══
        npc = db.get_npc_by_name(spouse_name)
        if npc and npc.sex == "男":
            _log.info(f"  💍 候选人表未找到「{spouse_name}」，从NPC表兜底创建候选人")
            # 从 NPC 数据构建候选人并写入
            candidate_data = {
                "name": npc.name,
                "age": npc.age,
                "origin": npc.family_info or "",
                "ability": 50,
                "personality": npc.personality or "",
                "appearance": 50,
                "health": npc.health or 80,
                "family_brief": npc.family_info or "",
                "intended_rank": db.determine_intended_rank(),
                "candidate_type": "npc_promotion",
                "generated_turn": current_turn,
            }
            cid = db.add_spouse_candidate(candidate_data)
            candidate = db.get_candidate_by_name(spouse_name)
        if not candidate:
            _log.warning(f"  ⚠️ 在候选人表和NPC表中均未找到「{spouse_name}」")
            return None, None
    
    # 确定最终位份：优先用标题中的位份，否则用候选人的 intended_rank
    final_rank = title_rank or candidate.intended_rank or db.determine_intended_rank()
    rank_level = SPOUSE_RANK_LEVEL.get(final_rank, 1)
    
    # ═══ P2-1.1~1.4: 出身等级校验 ═══
    protagonist = db.get_protagonist()
    p_origin_level = getattr(protagonist, 'origin_level', 0)
    if p_origin_level == 0:
        # 主角尚无出身等级，尝试从 origin 文本解析
        p_origin_level = resolve_origin_level(protagonist.origin)
        if p_origin_level > 0:
            db.update_protagonist(origin_level=p_origin_level)
    
    spouse_origin_level = resolve_origin_level(candidate.origin)
    
    # 判断是否为续弦（当前正夫已亡或已休）
    existing_spouses = db.get_spouses(alive=True)
    has_zhengfu = any(s.rank == "正夫" for s in existing_spouses)
    had_zhengfu = any(s.rank == "正夫" for s in db.get_spouses(alive=False))
    is_remarriage = (final_rank == "正夫" and (had_zhengfu and not has_zhengfu))
    
    # 出身校验
    origin_mismatch_hint = None  # P4-A fix5: 记录出身不匹配提示
    valid, warning = validate_origin_match(
        p_origin_level, spouse_origin_level, final_rank, is_remarriage=is_remarriage
    )
    if not valid:
        _log.warning(f"  ⚠️ 出身匹配警告：{warning}（但仍允许继续，由AI叙事体现社会反应）")
        # 不阻止婚姻，但记录到事件中
        db.insert_event("family", "出身争议",
                        f"主角迎娶{candidate.name}为{final_rank}，但其出身({candidate.origin})与主角不甚匹配。{warning}",
                        involved_characters=json.dumps([candidate.name], ensure_ascii=False))
        # P4-A fix5 + R10-fix#2: 构建叙事提示，传递给AI
        origin_mismatch_hint = (
            f"⚠ 出身门第差异提示：主角出身「{protagonist.origin}」（等级{p_origin_level}），"
            f"夫郎{candidate.name}出身「{candidate.origin}」（等级{spouse_origin_level}）。"
            f"两者门第存在明显差距。\n"
            f"在叙事中**必须回答以下三个问题**（不可跳过）：\n"
            f"1. **为什么对方愿意？** {candidate.name}家为何愿意将{candidate.name}嫁入门第较低/较高的主角家？"
            f"（可能原因：{candidate.name}家急于嫁男、主角有其他吸引力如品貌/前途、"
            f"中间人促成、{candidate.name}家遭变故地位下降、两家有旧交情等。请选择或创造一个合理的理由。）\n"
            f"2. **婚事如何达成？** 请描写提亲/商议/说服的过程片段，不要直接跳到婚礼当日。"
            f"至少展现一个关键场景（如媒人往返、母父商议、某方犹豫后被说服等）。\n"
            f"3. **婚后社会压力**：街坊邻里的议论（高攀/低就）、{candidate.name}母家的态度（"
            f"不满/勉强/附条件/暗中施压）、主角如何应对这种门第差异带来的持续压力。\n"
            f"这三点应自然融入叙事，成为本回合的重要叙事张力，而非一笔带过。"
        )
    
    # ═══ P2-2.1: 生成能力评价文字 ═══
    ability_desc = _generate_ability_desc(candidate)
    
    # ═══ R10-fix#6: 未及笄（<15岁）婚姻叙事提示 ═══
    underage_hint = None
    if candidate.age and candidate.age < 15:
        underage_hint = (
            f"⚠ 未及笄婚姻提示：{candidate.name}年仅{candidate.age}岁，尚未及笄（男性成年礼15岁）。"
            f"在叙事中必须交代这一特殊情况——可选方案：\n"
            f"1. 先行定亲、待{candidate.name}及笄后再过门（叙事中写\"定亲\"而非\"成婚\"）\n"
            f"2. 因特殊原因提前迎娶（如{candidate.name}家遭变故急于嫁男、战乱年代从权等），"
            f"但须在叙事中明确说明原因，且邻里应有议论\n"
            f"不可完全忽略年龄问题直接描写正常婚礼。"
        )
        _log.warning(f"  ⚠️ R10-fix#6: {candidate.name}年仅{candidate.age}岁，未及笄，已生成叙事提示")
    
    # 将 underage_hint 合并到 origin_mismatch_hint（同为婚姻叙事提示）
    if underage_hint:
        if origin_mismatch_hint:
            origin_mismatch_hint += f"\n\n{underage_hint}"
        else:
            origin_mismatch_hint = underage_hint
    
    # ═══ P3-2.5: 好感度初始值动态化 ═══
    initial_affection = _calculate_initial_affection(
        final_rank, p_origin_level, spouse_origin_level, is_remarriage,
        is_promotion=False  # TODO: detect promotion from side spouse
    )
    
    # 写入 spouses 表
    spouse_data = {
        "name": candidate.name,
        "age": candidate.age,
        "rank": final_rank,
        "rank_level": rank_level,
        "origin": candidate.origin,
        "ability": candidate.ability,
        "ability_desc": ability_desc,                # P2-2.1: 能力评价文字
        "appearance": candidate.appearance,  # P0-3.2: 从候选人继承外貌值
        "personality": candidate.personality,
        "health": candidate.health,
        "affection": initial_affection,  # P3-2.5: 动态初始好感
        "blackening": 0,
        "family_info": candidate.family_brief,
        "family_career": "",   # P1-2.3: 由 AI 在后续叙事中补充，或从 family_brief 推断
        "family_wealth": "",   # P1-2.4: 同上
        "origin_level": spouse_origin_level,         # P2-1.1: 出身等级
        "is_alive": True,
        "is_pregnant": False,
        "pregnancy_months": 0,
        "joined_turn": current_turn,
        "notes": f"第{current_turn}回合迎娶，原候选类型：{candidate.candidate_type}",
    }
    
    # P1-2.3/2.4: 从 family_brief 中推断母家仕途和经济状况
    family_brief = candidate.family_brief or ""
    if family_brief:
        # 推断母家仕途（长关键词在前，避免短词误匹配）
        career_keywords = [
            ("教谕", "教谕"), ("县令", "县令"), ("知县", "知县"), ("知府", "知府"),
            ("掌柜", "掌柜"), ("老板", "老板"), ("经营", "商户老板"),
            ("里正", "里正"), ("教书", "教书先生"),
            ("官", "官员"), ("将", "将领"), ("军", "军职"),
            ("商", "商户"), ("农", "农户"), ("庄户", "庄户"),
        ]
        for kw, career in career_keywords:
            if kw in family_brief:
                spouse_data["family_career"] = f"母家主要营生：{career}"
                break
        # 推断母家经济状况（长关键词在前）
        wealth_keywords = [
            ("殷实", "殷实"), ("富", "殷实"), ("豪", "殷实"),
            ("经营", "小康"), ("商户", "小康"), ("掌柜", "小康"), ("老板", "小康"),
            ("教谕", "小康"), ("官", "小康"),
            ("寒", "拮据"), ("穷", "拮据"), ("贫", "拮据"), ("农", "拮据"),
        ]
        for kw, wealth in wealth_keywords:
            if kw in family_brief:
                spouse_data["family_wealth"] = wealth
                break
        if not spouse_data["family_wealth"]:
            spouse_data["family_wealth"] = "小康"  # 默认
    
    spouse_id = db.add_spouse(spouse_data)
    
    # ═══ P0-B fix#1: 配偶入库后，清理 npcs 表中的同名记录 ═══
    # 避免同一人物同时存在于 spouses 和 npcs 表，导致状态分裂
    # 该步为清理性操作，失败不应影响已完成的入府流程（否则会留下半提交状态）
    try:
        _cleanup_npc_after_spouse_enrollment(db, candidate.name, spouse_id)
    except Exception as e:
        _log.warning(f"  ⚠️ 配偶入府后NPC清理异常（不影响入府）：{e}")
    
    # Phase 3: 夫侍注册到族谱
    try:
        from engine.succession import register_spouse_to_tree
        register_spouse_to_tree(db, spouse_id)
    except Exception as e:
        _log.warning(f"  ⚠️ 族谱注册异常（不影响游戏）：{e}")
    
    # ═══ P1-4.1: 自动生成与现有夫侍的关系 ═══
    existing_spouses = db.get_spouses(alive=True)
    import random as _rand
    for existing in existing_spouses:
        if existing.id == spouse_id:
            continue  # 跳过自己
        # 不默认敌对：初始好感 35-65 的随机范围
        initial_affinity = _rand.randint(35, 65)
        # 位份差距越大，初始关系越复杂
        rank_diff = abs(rank_level - existing.rank_level)
        if rank_diff >= 3:
            initial_affinity -= _rand.randint(0, 10)  # 地位悬殊，略降
        initial_affinity = max(20, min(80, initial_affinity))
        db.add_relationship(
            candidate.name, existing.name,
            "后宅同侪", initial_affinity
        )
    
    # 更新候选人表的状态
    db.select_spouse_candidate(candidate.id, current_turn, spouse_id)
    
    # ═══ P1-2.2: 从 family_brief 推断并生成母家家族成员 ═══
    _populate_spouse_family_members(db, spouse_id, candidate)
    
    # 记录事件
    db.insert_event(
        "family",
        f"迎娶{final_rank}",
        f"主角迎娶{candidate.name}为{final_rank}。"
        f"{candidate.name}，{candidate.age}岁，{candidate.origin}出身，{candidate.personality}。"
        f"母家：{candidate.family_brief or '不详'}。",
        involved_characters=json.dumps([candidate.name], ensure_ascii=False),
        consequences=f"{candidate.name}入驻后宅，位列{final_rank}。"
    )
    
    _log.info(f"  💒 {candidate.name} 已入库 spouses 表（{final_rank}，rank_level={rank_level}，spouse_id={spouse_id}）")
    
    # R8-fix#4: 计算婚姻经济费用
    marriage_cost = None
    try:
        is_remarriage_for_cost = is_remarriage
        marriage_cost = _calculate_marriage_costs(
            db, vars(candidate),
            final_rank, choice_title, is_remarriage=is_remarriage_for_cost
        )
        # 将婚宴档次的好感效果叠加到配偶初始好感
        if marriage_cost and marriage_cost.affection_delta != 0:
            new_affection = max(30, min(95, initial_affection + marriage_cost.affection_delta))
            db.update_spouse(spouse_id, affection=new_affection)
            _log.info(f"     婚宴好感调整：{initial_affection} → {new_affection}（{marriage_cost.affection_delta:+d}）")
    except Exception as e:
        _log.warning(f"  ⚠️ 婚姻经济计算异常（不影响游戏）：{e}")
    
    return origin_mismatch_hint, marriage_cost  # P4-A fix5 + R8-fix#4


# ═══════════════════════════════════════════
# R2-01 Layer 2: AI 叙事后婚姻校验
# ═══════════════════════════════════════════

def _post_narrative_marriage_check(db: GameDB, narrative: dict, current_turn: int) -> bool:
    """
    Layer 2（叙事后）婚姻检测：读取 AI 输出的 marriage_event JSON 字段。
    
    当 Layer 1（关键词匹配）未触发入库，但 AI 在叙事中描述了婚礼，
    此函数通过 AI 的结构化输出来补录配偶。
    
    工作方式：构造一个合成标题（"迎娶XX为正夫"），调用 _try_enroll_spouse()
    复用全部入库逻辑（出身校验、好感计算、母家推断等）。
    
    Returns:
        True 如果成功入库配偶，False 如果无需操作或入库失败
    """
    marriage_event = narrative.get("marriage_event")
    if not marriage_event or not isinstance(marriage_event, dict):
        return False
    
    event_type = marriage_event.get("event_type", "")
    spouse_name = marriage_event.get("spouse_name", "").strip()
    rank = marriage_event.get("rank", "").strip()
    
    # 仅处理正式婚礼（intent 类型不入库）
    if event_type != "formal_wedding":
        if event_type == "intent" and spouse_name:
            _log.info(f"  💍 Layer2：AI报告婚姻意向「{spouse_name}」（尚未正式迎娶，暂不入库）")
        return False
    
    if not spouse_name or len(spouse_name) < 2:
        _log.warning(f"  ⚠️ Layer2：AI报告婚事但未提供有效配偶姓名")
        return False
    
    # 检查是否已经入库（Layer 1 可能已处理）
    existing_spouses = db.get_spouses(alive=True)
    for s in existing_spouses:
        if s.name == spouse_name:
            # Layer 1 已处理，无需重复
            return False
    # 也检查已故配偶（避免重复入库已故夫郎的同名人物）
    all_spouses = db.get_spouses(alive=False)
    for s in all_spouses:
        if s.name == spouse_name and s.is_alive:
            return False
    
    # 确定位份
    if not rank:
        rank = db.determine_intended_rank()
    
    # 构造合成标题，复用 _try_enroll_spouse 的全部入库逻辑
    synthetic_title = f"迎娶{spouse_name}为{rank}"
    _log.info(f"  💍 Layer2：AI叙事报告正式婚礼，补录入库「{synthetic_title}」")
    
    result_hint, _ = _try_enroll_spouse(db, synthetic_title, current_turn)
    # result_hint 是 origin_mismatch_hint（str 或 None），非 None 说明入库成功但有出身问题
    # 通过检查 spouses 表判断是否真正入库成功
    updated_spouses = db.get_spouses(alive=True)
    enrolled = any(s.name == spouse_name for s in updated_spouses)
    if enrolled:
        _log.info(f"  ✅ Layer2 补录成功：「{spouse_name}」已入库 spouses 表")
    else:
        # ═══ Layer2 兜底：从叙事文本中提取信息，创建候选人后重试 ═══
        _log.warning(f"  ⚠️ Layer2 首次尝试失败，尝试从叙事中提取「{spouse_name}」的信息...")
        fallback_data = _extract_spouse_info_from_narrative(narrative, spouse_name)
        fallback_data["name"] = spouse_name
        fallback_data["intended_rank"] = rank or db.determine_intended_rank()
        fallback_data["candidate_type"] = "narrative_fallback"
        fallback_data["generated_turn"] = current_turn
        try:
            cid = db.add_spouse_candidate(fallback_data)
            _log.info(f"  💍 Layer2 兜底：已从叙事创建候选人「{spouse_name}」(id={cid})，重试入库...")
            _try_enroll_spouse(db, synthetic_title, current_turn)
            updated_spouses = db.get_spouses(alive=True)
            enrolled = any(s.name == spouse_name for s in updated_spouses)
            if enrolled:
                _log.info(f"  ✅ Layer2 兜底补录成功：「{spouse_name}」已入库 spouses 表")
            else:
                _log.warning(f"  ⚠️ Layer2 兜底补录仍失败：「{spouse_name}」")
        except Exception as e:
            _log.warning(f"  ⚠️ Layer2 兜底创建候选人异常：{e}")
    return enrolled


# ═══════════════════════════════════════════
# R9-fix#10: 怀孕初始化（AI叙事驱动）
# ═══════════════════════════════════════════

def _handle_pregnancy_announcement(db: GameDB, narrative: dict):
    """
    处理 AI 叙事中的 pregnancy_announcement 字段，将夫侍标记为怀孕。
    
    这是怀孕系统的唯一入口：AI 在叙事中首次描述某夫侍怀孕时，
    通过此字段通知程序初始化 is_pregnant=True 和 pregnancy_months。
    后续每回合由 advance_pregnancy() 自动推进月份，
    达到 10 月时由 _check_pregnancy_and_birth() 触发出生。
    
    时序：
      Turn N: AI报告怀孕 → 本函数设置 is_pregnant=True, pregnancy_months=M
      Turn N+1: advance_pregnancy() → months += 3
      ...
      Turn N+K: months >= 10 → _check_pregnancy_and_birth() 触发出生
    """
    preg = narrative.get("pregnancy_announcement")
    if not preg or not isinstance(preg, dict):
        return
    
    spouse_name = preg.get("spouse_name", "").strip()
    if not spouse_name:
        return
    
    months = int(preg.get("months", 1))
    context = preg.get("context", "")
    
    # 查找夫侍
    spouse = db.find_spouse_by_name(spouse_name)
    if not spouse:
        _log.warning(f"  ⚠️ 怀孕初始化跳过：未找到夫侍「{spouse_name}」")
        return
    
    # 防重复：已怀孕则跳过
    if spouse.is_pregnant:
        _log.info(f"  ℹ️ 怀孕初始化跳过：{spouse_name}已处于怀孕状态（{spouse.pregnancy_months}月）")
        return
    
    # 合理性校验：月份范围
    months = max(1, min(months, 6))  # 钳制在1-6个月（超过6个月不可能刚发现）
    
    # 初始化怀孕状态
    db.update_spouse(spouse.id, is_pregnant=True, pregnancy_months=months)
    _log.info(f"  🤰 {spouse_name}确认有孕（{months}个月）" +
          (f"——{context}" if context else ""))
    
    # 记录事件日志
    db.insert_event(
        "family",
        f"{spouse_name}有孕",
        f"{spouse_name}确认怀有身孕，已{months}个月。" +
        (f"{context}。" if context else ""),
        consequences="需安胎调养，期待子嗣降生"
    )


# ═══════════════════════════════════════════
# P0-B fix#6: 子嗣婚姻记录
# ═══════════════════════════════════════════

def _handle_child_marriage(db: GameDB, narrative: dict):
    """
    处理 AI 叙事中的 child_marriage 字段，将子嗣标记为已婚。
    
    当 AI 在叙事中描述子嗣成婚/出嫁/迎娶时，通过此字段通知程序
    更新 children 表的 is_married 和 spouse_info。
    """
    marriage = narrative.get("child_marriage")
    if not marriage or not isinstance(marriage, dict):
        return
    
    child_name = marriage.get("child_name", "").strip()
    spouse_name = marriage.get("spouse_name", "").strip()
    if not child_name or not spouse_name:
        return
    
    # 查找子嗣
    children = db.get_children(alive=True)
    child = next((c for c in children if c.name == child_name), None)
    if not child:
        _log.warning(f"  ⚠️ 子嗣婚姻记录跳过：未找到子嗣「{child_name}」")
        return
    
    # 防重婚
    if child.is_married:
        _log.info(f"  ℹ️ 子嗣婚姻记录跳过：「{child_name}」已标记为已婚（配偶：{child.spouse_info}）")
        return
    
    # 更新婚姻状态
    spouse_family = marriage.get("spouse_family", "")
    spouse_info = f"{spouse_name}（{spouse_family}）" if spouse_family else spouse_name
    db.update_child(child.id, is_married=True, spouse_info=spouse_info)
    _log.info(f"  💍 子嗣婚姻记录：{child_name}成婚，配偶：{spouse_info}")
    
    # 记录事件
    context = marriage.get("context", "")
    import json as _json
    db.insert_event(
        "family",
        f"{child_name}成婚",
        f"{child_name}与{spouse_name}喜结连理。" + (f"{context}。" if context else ""),
        involved_characters=_json.dumps([child_name, spouse_name], ensure_ascii=False),
        consequences="家族添丁，人丁兴旺"
    )


# 婚姻动词（兜底扫描用于识别"谁成婚"）
_MARRIAGE_VERB_TOKENS = (
    "成婚", "完婚", "成亲", "喜结连理", "拜堂", "拜天地", "过门",
    "出嫁", "迎娶", "嫁给", "嫁与", "嫁入", "许配", "娶了", "求娶",
)

# 明显不是人名的片段（提取"配偶"时用于排除动词/称谓/群体词）
_NOT_PERSON_NAME = {
    "两家", "府中", "众人", "家人", "亲事", "婚事", "婚礼", "喜事",
    "宾客", "媒人", "亲家", "主角", "家主", "夫人", "夫郎", "妻君",
    "子嗣", "女儿", "男儿", "长辈", "族人", "街坊", "邻里",
}

# 配偶名后允许跟随的字符/词（避免把"张自远喜结连理"整段当作人名）
_NAME_FOLLOWER = (
    r"(?=[，。；：、！？\s\"'）)\]】]|$|为|之|的|与|和|在|成|完|喜|拜|结|嫁|娶|过|"
    r"府|家|便|遂|就|即|当|把|将|也|都|正|要|已|终)"
)


def _looks_like_person_name(text: str) -> bool:
    """兜底扫描专用：粗判 2-4 字中文人名，排除动词、称谓、群体词与家族代称。"""
    if not text:
        return False
    name = text.strip()
    if not 2 <= len(name) <= 4:
        return False
    if name in _NOT_PERSON_NAME:
        return False
    if any(tok in name for tok in _MARRIAGE_VERB_TOKENS):
        return False
    if name[-1] in "的了与和将被也都便就着过之":
        return False
    if name[-1] in "家府氏门堂馆":  # "嫁入李家"里的"李家"不是人名
        return False
    return True


def _iter_family_event_texts(family_events) -> list[str]:
    """兼容 dict/str 两种 family_events 结构，提取可扫描文本。"""
    texts = []
    if not isinstance(family_events, list):
        return texts
    for evt in family_events:
        if isinstance(evt, dict):
            parts = [evt.get("title") or "", evt.get("description") or ""]
            text = "。".join(p for p in parts if isinstance(p, str) and p.strip())
            if text:
                texts.append(text)
        elif isinstance(evt, str) and evt.strip():
            texts.append(evt)
    return texts


def _extract_spouse_from_child_text(child_name: str, text: str) -> str:
    """
    高置信配偶名提取：子嗣名必须处于主语/宾语位，且配偶名能通过人名粗判。
    返回空字符串表示无法高置信提取（调用方只记日志、不写库）。
    """
    name = re.escape(child_name)
    spouse = r"(?P<spouse>[^\s，。；：、！？（）()\"']{2,4}?)"
    patterns = (
        # 子嗣与配偶成婚
        rf"{name}\s*(?:与|同|和)\s*{spouse}\s*(?:成婚|完婚|成亲|喜结连理|拜堂|结为夫妻)",
        # 子嗣嫁给/许配给配偶
        rf"{name}\s*(?:嫁给|嫁与|许配给|许配与|嫁入)\s*{spouse}{_NAME_FOLLOWER}",
        # 配偶迎娶子嗣
        rf"{spouse}\s*(?:迎娶|求娶|娶了)\s*{name}",
        # 配偶与子嗣成婚（主宾倒装）
        rf"{spouse}\s*(?:与|同|和)\s*{name}\s*(?:成婚|完婚|成亲|喜结连理|结为夫妻)",
    )
    for pat in patterns:
        match = re.search(pat, text)
        if not match:
            continue
        candidate = (match.group("spouse") or "").strip()
        if candidate and candidate != child_name and _looks_like_person_name(candidate):
            return candidate
    return ""


def _scan_child_marriage_from_narrative(db: GameDB, narrative: dict):
    """
    兜底扫描：当 AI 忘填 child_marriage 字段时，从 family_events 文本补录子嗣婚姻。

    兼容 dict（当前 AI 输出 / 经 _sanitize_narrative_lists 归一化）与 str（旧格式）。
    仅在"婚姻动词 + 子嗣名处于主语/宾语位 + 可解析出合法配偶名"三条件同时满足时才写库；
    任一条件不满足只记 warning，不写状态，避免误标后不可逆。
    """
    event_texts = _iter_family_event_texts(narrative.get("family_events", []))
    if not event_texts:
        return

    children = db.get_children(alive=True)
    unmarried_children = {c.name: c for c in children if not c.is_married and c.name != "待取名"}
    if not unmarried_children:
        return

    for text in event_texts:
        if not any(tok in text for tok in _MARRIAGE_VERB_TOKENS):
            continue
        for child_name, child in list(unmarried_children.items()):
            if child_name not in text:
                continue
            spouse_name = _extract_spouse_from_child_text(child_name, text)
            if not spouse_name:
                _log.warning(
                    f"  ⚠️ 子嗣婚姻兜底：文本提及「{child_name}」与婚嫁，但无法高置信提取配偶名，"
                    f"未写库（应由 AI 的 child_marriage 字段补全）。原文：{text[:60]}"
                )
                continue
            db.update_child(child.id, is_married=True, spouse_info=spouse_name)
            _log.info(
                f"  💍 兜底扫描：{child_name}成婚（配偶：{spouse_name}，来源：family_events文本）"
            )
            del unmarried_children[child_name]
            break  # 每条事件文本最多处理一个子嗣


def _extract_spouse_info_from_narrative(narrative: dict, spouse_name: str) -> dict:
    """
    从叙事数据中提取夫郎信息，用于 Layer2 兜底创建候选人。
    
    搜索顺序：
    1. new_npcs 中同名人物（最准确）
    2. npc_updates 中同名人物
    3. family_events 文本中提取年龄/出身等线索
    4. 兜底默认值
    """
    info = {
        "age": 16, "origin": "", "ability": 50, "personality": "",
        "appearance": 55, "health": 80, "family_brief": "", "source": ""
    }
    
    # 1. 从 new_npcs 提取
    for npc in narrative.get("new_npcs", []):
        if npc.get("name") == spouse_name:
            info["age"] = npc.get("age", 16)
            info["personality"] = npc.get("personality", "")
            info["ability"] = npc.get("ability", 50)
            info["health"] = npc.get("health", 80)
            info["family_brief"] = npc.get("family_info", "")
            info["source"] = npc.get("introduction_context", "")
            info["origin"] = npc.get("family_info", "")
            return info
    
    # 2. 从 npc_updates 提取
    for npc in narrative.get("npc_updates", []):
        if npc.get("name") == spouse_name:
            if npc.get("event"):
                info["source"] = npc["event"][:50]
            return info
    
    # 3. 从 family_events 文本中搜索线索
    import re
    for evt in narrative.get("family_events", []):
        desc = evt.get("description", "")
        if spouse_name not in desc:
            continue
        # 尝试提取年龄
        age_match = re.search(rf"{spouse_name}.*?(\d{{1,2}})岁", desc)
        if not age_match:
            age_match = re.search(rf"年方(十[一二三四五六七八九]?|二十[一二三四五六七八九]?)", desc)
        if age_match:
            age_text = age_match.group(1)
            # 处理中文数字
            cn_map = {"十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
                      "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
                      "十": 10}
            if age_text in cn_map:
                info["age"] = cn_map[age_text]
            elif age_text.isdigit():
                info["age"] = int(age_text)
        # 尝试提取出身/母家信息
        origin_patterns = [
            rf"{spouse_name}.*?([\u4e00-\u9fff]{{1,4}}之[男子女])",
            rf"{spouse_name}.*?([\u4e00-\u9fff]{{2,6}}出身)",
        ]
        for pat in origin_patterns:
            m = re.search(pat, desc)
            if m:
                info["origin"] = m.group(1)
                break
        # 提取性格描述
        personality_patterns = [
            rf"{spouse_name}.*?生得([\u4e00-\u9fff]{{2,6}})",
            rf"{spouse_name}.*?性[情格]([\u4e00-\u9fff]{{2,6}})",
        ]
        for pat in personality_patterns:
            m = re.search(pat, desc)
            if m:
                info["personality"] = m.group(1)
                break
        info["family_brief"] = desc[:80]
        break
    
    return info


# ═══════════════════════════════════════════
# P4-A: 选项合法性过滤
# ═══════════════════════════════════════════

def _filter_invalid_options(db: GameDB, flat_options: list[dict]) -> list[dict]:
    """
    过滤掉不合条件的AI生成选项。
    
    当前规则：
    1. 后宅恩宠选项（category=陪伴夫侍 + title含恩宠）需要2位及以上夫侍
       - 0位夫侍：移除所有后宅相关选项（陪伴夫侍类）
       - 1位夫侍：移除恩宠安排选项（恩宠+子选项形式的），保留简单陪伴选项
    """
    spouses = db.get_spouses(alive=True)
    spouse_count = len(spouses)
    
    if spouse_count >= 2:
        return flat_options  # 多夫侍，不需过滤
    
    filtered = []
    removed_labels = set()  # 被移除的主选项 label，用于同时移除其子选项
    
    for opt in flat_options:
        title = opt.get("title", "")
        category = opt.get("category", "")
        is_sub = opt.get("is_sub_option", False)
        parent_label = opt.get("parent_label", "")
        
        # 如果是已被移除的主选项的子选项，也移除
        if is_sub and parent_label in removed_labels:
            continue
        
        should_remove = False
        
        if spouse_count == 0:
            # 无夫侍：移除所有陪伴夫侍类选项
            if category == "陪伴夫侍" or "恩宠" in title:
                should_remove = True
        elif spouse_count == 1:
            # 单夫侍：移除恩宠安排选项（多人分配型），保留简单陪伴
            if "恩宠" in title and ("安排" in title or "分配" in title):
                should_remove = True
        
        if should_remove:
            label = opt.get("label", "")
            if label and not is_sub:
                removed_labels.add(label)
            _log.info(f"  🔧 过滤选项：移除「{title}」（当前夫侍{spouse_count}人，不满足条件）")
            continue
        
        filtered.append(opt)
    
    return filtered


# ═══════════════════════════════════════════
# P1-2.2: 母家家族成员推断与存储
# ═══════════════════════════════════════════

def _populate_spouse_family_members(db: GameDB, spouse_id: int, candidate):
    """
    从候选人信息推断并存储母家家族成员。
    
    策略：
    1. 优先使用候选人附带的结构化 family_members 数据（AI 生成时可能提供）
    2. 兜底：从 family_brief 文本中提取关键人物
    
    即使只能提取1-2个成员（如"母亲"），也比纯文本好——后续回合中 AI 可以补充。
    """
    family_brief = candidate.family_brief or ""
    
    # 尝试从 notes 中解析 JSON 格式的 family_members（AI 可能在 notes 中提供结构化数据）
    try:
        notes_data = json.loads(candidate.notes) if candidate.notes and candidate.notes.startswith("{") else {}
        if "family_members" in notes_data:
            members = notes_data["family_members"]
            if isinstance(members, list):
                db.add_spouse_family_members_batch(spouse_id, members)
                return
    except (json.JSONDecodeError, TypeError):
        pass
    
    # 兜底：从 family_brief 文本中推断基本家族成员
    members = _infer_family_members_from_brief(family_brief, candidate.name)
    if members:
        db.add_spouse_family_members_batch(spouse_id, members)


def _infer_family_members_from_brief(family_brief: str, spouse_name: str) -> list[dict]:
    """
    从 family_brief 自然语言中推断母家成员。
    
    示例输入 → 输出：
    - "母亲为县学教谕" → [{"name": "X氏", "relation": "母亲", "sex": "女", "role": "县学教谕"}]
    - "母亲经营布庄" → [{"name": "X氏", "relation": "母亲", "sex": "女", "role": "布庄老板"}]
    - "官宦世家，母为知府" → [{"name": "X氏", "relation": "母亲", "sex": "女", "role": "知府"}]
    """
    members = []
    
    # 获取夫郎姓氏（如"周惠淑"→"周"）
    surname = spouse_name[0] if spouse_name else ""
    
    # 推断母亲（女性家长，外部身份）
    mother_role = ""
    mother_patterns = {
        "教谕": "教谕", "县令": "县令", "知县": "知县", "知府": "知府",
        "掌柜": "掌柜", "老板": "老板", "经营": "商户老板",
        "里正": "里正", "教书": "教书先生", "务农": "农户", "庄户": "庄户",
        "官": "官员", "将": "将领", "军": "军职人员", "商": "商户",
    }
    for keyword, role in mother_patterns.items():
        if keyword in family_brief:
            mother_role = role
            break
    
    # 推断出身类型
    origin_keywords = {
        "书香": "书香世家", "官宦": "官宦世家", "勋贵": "勋贵世家",
        "商户": "商户人家", "农家": "农家", "寒门": "寒门",
    }
    family_type = ""
    for kw, ft in origin_keywords.items():
        if kw in family_brief:
            family_type = ft
            break
    
    # 母亲（几乎总是可以推断出来的）
    if mother_role or family_brief:
        mother_name = f"{surname}母" if surname else "母亲"
        members.append({
            "name": mother_name,
            "relation": "母亲",
            "sex": "女",
            "role": mother_role or "不详",
            "status": "在世",
            "age": 0,
            "notes": family_brief,
        })
    
    # 从 family_brief 推断父亲（男性家长，内宅身份）
    if family_brief:
        father_name = f"{surname}父" if surname else "父亲"
        members.append({
            "name": father_name,
            "relation": "父亲",
            "sex": "男",
            "role": "持家",
            "status": "在世",
            "age": 0,
            "notes": "",
        })
    
    return members


# ═══════════════════════════════════════════
# NPC 自动生成与调度
# ═══════════════════════════════════════════

# NPC 生成节流配置
_NPC_MAX_ACTIVE = 8          # 活跃 NPC 上限，超过则不生成
_NPC_COOLDOWN_TURNS = 2      # 两次自动生成之间最少间隔回合数
_NPC_MIN_FOR_TRIGGER = 3     # NPC 数低于此值时更积极生成
_NPC_GENERATE_PROBABILITY = 0.5  # 满足条件时的基础生成概率


def _generate_and_persist_npcs(db: GameDB, api: DeepSeekClient,
                                context: str, count: int = 2,
                                source: str = "auto") -> list[dict]:
    """
    调用 AI 生成 NPC 并持久化到数据库
    
    完整流程：
    1. 构建 prompt → 调用 API
    2. 解析 JSON（兼容单个对象和数组）
    3. 性别-职业规则校验
    4. 称谓后处理修正
    5. 写入 npcs 表
    
    Args:
        db: 数据库连接
        api: API 客户端
        context: 生成需求描述
        count: 期望生成的 NPC 数量
        source: 生成来源标记（"starter" / "auto" / "narrative"）
    
    Returns:
        成功入库的 NPC 数据列表
    """
    _log.info(f"  🧑 正在生成 NPC（{source}，期望{count}个）...")
    
    # 构建 prompt 并调用 API
    if count == 1:
        messages = build_npc_prompt(db, context)
    else:
        messages = build_batch_npc_prompt(db, context, count)
    
    try:
        raw_result = api.generate_npc(messages)
    except Exception as e:
        _log.warning(f"  ⚠️ NPC 生成 API 调用失败：{e}")
        return []
    
    # 解析结果：兼容单个对象和数组
    if isinstance(raw_result, list):
        npc_list = raw_result
    elif isinstance(raw_result, dict):
        # 可能是 {"npcs": [...]} 或直接是单个 NPC
        if "npcs" in raw_result:
            npc_list = raw_result["npcs"]
        elif "name" in raw_result:
            npc_list = [raw_result]
        else:
            # 尝试取第一个值为列表的字段
            for v in raw_result.values():
                if isinstance(v, list):
                    npc_list = v
                    break
            else:
                _log.warning(f"  ⚠️ NPC 生成结果格式异常：{list(raw_result.keys())}")
                return []
    else:
        _log.warning(f"  ⚠️ NPC 生成结果类型异常：{type(raw_result)}")
        return []
    
    # 获取当前回合和已有 NPC 名字（去重用）
    current_turn = db.get_current_turn()
    existing_names = {n.name for n in db.get_npcs(alive=True)}
    
    persisted = []
    for npc_data in npc_list:
        if not isinstance(npc_data, dict) or not npc_data.get("name"):
            continue
        
        name = npc_data["name"]
        
        # 去重
        if name in existing_names:
            _log.warning(f"    ⚠️ NPC「{name}」已存在，跳过")
            continue
        
        # 性别-职业校验：先尝试自动修正，再做最终校验
        was_corrected, correction_msg = auto_correct_npc_gender(npc_data)
        if was_corrected:
            _log.info(f"    🔄 {correction_msg}")
        
        try:
            validate_all_npc(npc_data)
        except RuleViolation as e:
            _log.warning(f"    ⚠️ NPC「{name}」自动修正后仍校验失败：{e}，跳过")
            continue
        
        # 称谓后处理修正
        for text_field in ["role", "position", "relation_to_protagonist",
                           "personality", "ability", "family_info", "notes"]:
            if text_field in npc_data and npc_data[text_field]:
                npc_data[text_field] = fix_common_terminology(str(npc_data[text_field]))
        
        # fix#16.6: relation_to_protagonist 精简（关系图谱标签，不宜超过15字）
        rel = npc_data.get("relation_to_protagonist", "")
        if rel and len(rel) > 15:
            truncated = None
            # 优先在标点处截断（语义完整的子句）
            for sep in ("，", "、", "；", ","):
                if sep in rel[:15]:
                    truncated = rel[:rel.index(sep)]
                    break
            # 其次在虚词处截断（"的""之""与""和"），取最后一个虚词的位置
            if truncated is None:
                for particle in ("的", "之", "与", "和"):
                    idx = rel[:15].rfind(particle)
                    if idx >= 3:  # 至少保留3字，避免截成"XX的"
                        candidate = rel[:idx]
                        if truncated is None or len(candidate) > len(truncated):
                            truncated = candidate
            # 都找不到则保留原文（长一点总比语义断裂好）
            if truncated and len(truncated) >= 2:
                npc_data["relation_to_protagonist"] = truncated
        
        # life_events 处理（AI 可能返回列表，DB 存 JSON 字符串）
        life_events = npc_data.get("life_events", [])
        if isinstance(life_events, list):
            # 对每条事件也做称谓修正
            life_events = [fix_common_terminology(str(e)) for e in life_events]
            npc_data["life_events"] = json.dumps(life_events, ensure_ascii=False)
        elif isinstance(life_events, str):
            npc_data["life_events"] = life_events
        
        # 补全必要字段
        npc_data.setdefault("first_met_turn", current_turn)
        npc_data.setdefault("last_active_turn", current_turn)
        npc_data.setdefault("is_alive", True)
        
        # ── P4-A fix7: position 清理与兜底 ──
        # AI 可能返回 "无"/"暂无" 等无意义值，需要构建有意义的身份描述
        _EMPTY_POSITION = {"无", "暂无", "无职", "—", "", "无业"}
        position = npc_data.get("position", "")
        if not position or position.strip() in _EMPTY_POSITION:
            # 从 role、relation、sex 构建兜底 position
            role = npc_data.get("role", "")
            relation = npc_data.get("relation_to_protagonist", "")
            sex = npc_data.get("sex", "")
            
            if sex == "男":
                # 男性：根据关系构建身份描述
                if any(kw in relation for kw in ("议亲", "候选", "相亲")):
                    npc_data["position"] = "待字闺中"
                elif role:
                    npc_data["position"] = f"{role}之男"
                else:
                    npc_data["position"] = "闲居在家"
            else:
                # 女性：用 role 作为 position，或清空
                npc_data["position"] = role if role else ""
        
        # 确保数值字段是 int
        for num_field in ["age", "affinity", "health"]:
            if num_field in npc_data:
                try:
                    npc_data[num_field] = int(float(str(npc_data[num_field])))
                except (ValueError, TypeError):
                    pass
        
        # 写入数据库
        try:
            npc_id = db.add_npc(npc_data)
            existing_names.add(name)
            persisted.append(npc_data)
            sex_label = "♀" if npc_data.get("sex") == "女" else "♂"
            _log.info(f"    ✅ [{sex_label}] {name}（{npc_data.get('role', '?')}·{npc_data.get('position', '?')}），"
                  f"与主角：{npc_data.get('relation_to_protagonist', '?')}，好感{npc_data.get('affinity', '?')}")
        except Exception as e:
            _log.warning(f"    ⚠️ NPC「{name}」入库失败：{e}")
    
    if persisted:
        _log.info(f"  ✅ 成功生成并入库 {len(persisted)} 个 NPC")
    else:
        _log.warning(f"  ⚠️ 未能成功生成任何 NPC")
    
    return persisted


def _generate_starter_npcs(db: GameDB, api: DeepSeekClient):
    """
    开局生成初始 NPC（在 init_world 中调用）
    
    根据主角出身选择合适的生成上下文，固定生成2个 NPC。
    """
    protagonist = db.get_protagonist()
    origin = protagonist.origin or "寒门"
    
    # 匹配出身，找不到则用默认
    context = STARTER_NPC_CONTEXT.get(origin, "")
    if not context:
        # 尝试模糊匹配
        for key in STARTER_NPC_CONTEXT:
            if key in origin:
                context = STARTER_NPC_CONTEXT[key]
                break
        else:
            context = STARTER_NPC_CONTEXT.get("寒门", "请生成2个与主角相关的NPC。")
    
    return _generate_and_persist_npcs(db, api, context, count=2, source="starter")


# ═══════════════════════════════════════════
# P5: 叙事驱动 NPC 生成
# ═══════════════════════════════════════════

def _build_npc_hint(db: GameDB, categories: list[str] = None, is_init: bool = False) -> str:
    """
    根据游戏状态生成 NPC 引入提示，注入叙事 prompt。
    
    控制 AI 在叙事中引入新人物的节奏：
    - NPC 较多时：不建议引入
    - NPC 较少时：建议引入
    - init 阶段：低概率提示可引入旧识
    
    R2-NEW: categories 改为 list[str]，遍历所有类别收集角色原型
    """
    if categories is None:
        categories = []
    
    # ── init 阶段特殊提示 ──
    if is_init:
        return (
            "【NPC 提示】这是故事的开端。你可以（但不必）在叙事中提及1位主角在故事开始前已结识的人物"
            "（如一起长大的邻家、书院旧识、街坊故交），并在叙事中自然交代认识背景。\n"
            "如果引入了这样的人物，请在 new_npcs 中提供其完整信息。\n"
            "大多数情况下，不引入初始NPC也完全可以——让主角从白纸一张开始探索世界。"
        )
    
    # ── 常规回合 ──
    active_npcs = db.get_npcs(alive=True)
    npc_count = len(active_npcs)
    current_turn = db.get_current_turn()
    
    # 最近一次新 NPC 出现的回合
    latest_met = max((n.first_met_turn for n in active_npcs), default=0)
    turns_since_new = current_turn - latest_met
    
    # R2-NEW: 遍历所有 categories 收集角色原型建议
    all_archetypes = []
    for cat in categories:
        trigger = NPC_TRIGGER_MAP.get(cat, {})
        archetypes = trigger.get("archetypes", [])
        all_archetypes.extend(a for a in archetypes if a not in all_archetypes)
    archetype_hint = f"\n参考角色类型：{'、'.join(all_archetypes)}。" if all_archetypes else ""
    
    if npc_count >= _NPC_MAX_ACTIVE:
        return (
            f"【NPC 提示】当前社交圈已较丰富（{npc_count}人），本回合无需引入新人物。"
            "请专注于已有人物的互动和故事推进。new_npcs 留空数组 []。"
        )
    
    if npc_count < _NPC_MIN_FOR_TRIGGER or turns_since_new >= 3:
        # 迫切需要新 NPC
        return (
            f"【NPC 提示】主角社交圈尚小（当前{npc_count}人），建议在叙事中自然引入1位新人物。{archetype_hint}\n"
            "要求：新人物应在 family_events 中有具体的出场场景（如在书院结识同窗、在市集遇到商户、在官署与同僚共事），"
            "不要凭空提及一个从未出场的名字。\n"
            "如果引入了新人物，请在 new_npcs 中提供其完整信息。"
        )
    
    # 一般情况：可选引入
    return (
        f"【NPC 提示】如果故事发展自然需要出现新人物，可以引入1位。{archetype_hint}\n"
        "如果引入了新人物，请在 new_npcs 中提供其完整信息。\n"
        "如果没有合适的时机，不必强行引入，new_npcs 留空数组 []。"
    )


def _register_narrative_npcs(db: GameDB, narrative: dict) -> list[dict]:
    """
    P5: 从叙事 AI 输出中注册新 NPC。
    
    替代旧的独立 NPC 生成机制——NPC 从故事中自然走出。
    
    流程：
    1. 提取 new_npcs 列表
    2. 基础数据清洗
    3. 性别-职业校验（复用 auto_correct_npc_gender + validate_all_npc）
    4. position 清理（复用 fix7 逻辑）
    5. 入库
    
    Returns:
        成功入库的 NPC 数据列表
    """
    new_npcs = narrative.get("new_npcs", [])
    if not new_npcs or not isinstance(new_npcs, list):
        return []
    
    current_turn = db.get_current_turn()
    existing_names = {n.name for n in db.get_npcs(alive=True)}
    # 也获取已有配偶名，避免重复
    existing_names.update(s.name for s in db.get_spouses(alive=True))
    
    persisted = []
    for npc_data in new_npcs:
        if not isinstance(npc_data, dict) or not npc_data.get("name"):
            continue
        
        name = npc_data["name"]
        
        # 去重
        if name in existing_names:
            _log.warning(f"    ⚠️ 叙事新NPC「{name}」与已有人物重名，跳过")
            continue
        
        # 记录 introduction_context 到 notes
        intro_ctx = npc_data.pop("introduction_context", "")
        if intro_ctx:
            npc_data["notes"] = f"初遇：{intro_ctx}"
        
        # 复用完整的校验管线（与 _generate_and_persist_npcs 一致）
        from rules.gender_rules import auto_correct_npc_gender, validate_all_npc, RuleViolation
        # fix_common_terminology 已在本文件顶部定义，直接使用
        
        was_corrected, correction_msg = auto_correct_npc_gender(npc_data)
        if was_corrected:
            _log.info(f"    🔄 叙事新NPC性别修正：{correction_msg}")
        
        try:
            validate_all_npc(npc_data)
        except RuleViolation as e:
            _log.warning(f"    ⚠️ 叙事新NPC「{name}」校验失败：{e}，跳过")
            continue
        
        # 称谓修正（R2-19: 必须包含 role/position 等所有文本字段）
        for text_field in ["role", "position", "relation_to_protagonist",
                           "personality", "ability", "family_info", "notes"]:
            if text_field in npc_data and npc_data[text_field]:
                npc_data[text_field] = fix_common_terminology(str(npc_data[text_field]))
        
        # fix#16.6: relation_to_protagonist 精简（关系图谱标签，不宜超过15字）
        rel = npc_data.get("relation_to_protagonist", "")
        if rel and len(rel) > 15:
            truncated = None
            for sep in ("，", "、", "；", ","):
                if sep in rel[:15]:
                    truncated = rel[:rel.index(sep)]
                    break
            if truncated is None:
                for particle in ("的", "之", "与", "和"):
                    idx = rel[:15].rfind(particle)
                    if idx >= 3:
                        candidate = rel[:idx]
                        if truncated is None or len(candidate) > len(truncated):
                            truncated = candidate
            if truncated and len(truncated) >= 2:
                npc_data["relation_to_protagonist"] = truncated
        
        # life_events 处理
        life_events = npc_data.get("life_events", [])
        if isinstance(life_events, list):
            life_events = [fix_common_terminology(str(e)) for e in life_events]
            npc_data["life_events"] = json.dumps(life_events, ensure_ascii=False)
        elif isinstance(life_events, str):
            npc_data["life_events"] = life_events
        
        # position 清理（fix7 逻辑）
        _EMPTY_POSITION = {"无", "暂无", "无职", "—", "", "无业"}
        position = npc_data.get("position", "")
        if not position or position.strip() in _EMPTY_POSITION:
            role = npc_data.get("role", "")
            relation = npc_data.get("relation_to_protagonist", "")
            sex = npc_data.get("sex", "")
            if sex == "男":
                if any(kw in relation for kw in ("议亲", "候选", "相亲")):
                    npc_data["position"] = "待字闺中"
                elif role:
                    npc_data["position"] = f"{role}之男"
                else:
                    npc_data["position"] = "闲居在家"
            else:
                npc_data["position"] = role if role else ""
        
        # 补全必要字段
        npc_data.setdefault("first_met_turn", current_turn)
        npc_data.setdefault("last_active_turn", current_turn)
        npc_data.setdefault("is_alive", True)
        
        # 数值字段转换
        for num_field in ["age", "affinity", "health"]:
            if num_field in npc_data:
                try:
                    npc_data[num_field] = int(float(str(npc_data[num_field])))
                except (ValueError, TypeError):
                    pass
        
        # 入库
        try:
            npc_id = db.add_npc(npc_data)
            existing_names.add(name)
            persisted.append(npc_data)
            sex_label = "♀" if npc_data.get("sex") == "女" else "♂"
            _log.info(f"    🆕 叙事新NPC [{sex_label}] {name}（{npc_data.get('role', '?')}·{npc_data.get('position', '?')}），"
                  f"与主角：{npc_data.get('relation_to_protagonist', '?')}，好感{npc_data.get('affinity', '?')}")
        except Exception as e:
            _log.warning(f"    ⚠️ 叙事新NPC「{name}」入库失败：{e}")
    
    if persisted:
        _log.info(f"  🆕 从叙事中注册了 {len(persisted)} 个新 NPC")
    
    return persisted


def _fallback_generate_npcs(db: GameDB, api: DeepSeekClient,
                             categories: list[str], choice_title: str):
    """
    P5: 兜底 NPC 生成（仅当叙事驱动连续多回合未引入新 NPC 且 NPC 过少时触发）。
    
    降级自旧的 _maybe_generate_npcs()。
    R2-NEW: categories 改为 list[str]，遍历所有类别收集触发信息
    """
    active_npcs = db.get_npcs(alive=True)
    npc_count = len(active_npcs)
    current_turn = db.get_current_turn()
    
    # 条件：NPC < 3 且 距上次新 NPC ≥ 3 回合
    if npc_count >= _NPC_MIN_FOR_TRIGGER:
        return []
    
    latest_met = max((n.first_met_turn for n in active_npcs), default=0)
    if current_turn - latest_met < 3:
        return []
    
    _log.info(f"  ⚙️ 兜底NPC生成（NPC={npc_count}，距上次新NPC已{current_turn - latest_met}回合）")
    
    # R2-NEW: 遍历所有 categories 收集 context_hint
    context_hint = ""
    for cat in categories:
        trigger = NPC_TRIGGER_MAP.get(cat, {})
        hint = trigger.get("context_hint", "")
        if hint:
            context_hint = hint
            break
    if not context_hint:
        context_hint = "请生成1个与主角当前处境相关的NPC。"
    
    categories_str = '、'.join(categories) if categories else "谨慎行事"
    full_context = (
        f"{context_hint}\n"
        f"玩家本回合选择了：「{choice_title}」（类别：{categories_str}）。\n"
        f"请生成1个与此选择直接相关的NPC。"
    )
    
    return _generate_and_persist_npcs(db, api, full_context, count=1, source="fallback")


def _should_generate_npcs(db: GameDB, categories: list[str]) -> tuple[bool, str]:
    """
    判断当前回合是否需要自动生成 NPC
    
    R2-NEW: categories 改为 list[str]，遍历所有类别查找触发
    
    Returns:
        (should_generate, context_hint)
    """
    import random
    
    # R2-NEW: 遍历所有 categories 查找第一个有效触发
    trigger = None
    for cat in categories:
        t = NPC_TRIGGER_MAP.get(cat)
        if t:
            trigger = t
            break
    
    if not trigger:
        return False, ""
    
    # 检查活跃 NPC 数量
    active_npcs = db.get_npcs(alive=True)
    npc_count = len(active_npcs)
    
    if npc_count >= _NPC_MAX_ACTIVE:
        return False, ""
    
    # 检查冷却：最近 N 回合内是否已经生成过
    current_turn = db.get_current_turn()
    if active_npcs:
        latest_met = max(n.first_met_turn for n in active_npcs)
        if current_turn - latest_met < _NPC_COOLDOWN_TURNS:
            # 冷却中，但如果 NPC 太少则忽略冷却
            if npc_count >= _NPC_MIN_FOR_TRIGGER:
                return False, ""
    
    # 概率判定（NPC 越少概率越高）
    if npc_count < _NPC_MIN_FOR_TRIGGER:
        prob = 0.9  # NPC 太少，几乎必定生成
    else:
        prob = _NPC_GENERATE_PROBABILITY
    
    if random.random() > prob:
        return False, ""
    
    return True, trigger["context_hint"]


def _maybe_generate_npcs(db: GameDB, api: DeepSeekClient,
                          categories: list[str], choice_title: str):
    """
    在 execute_turn 中调用：根据玩家选择有条件地生成新 NPC
    
    此函数是「选择驱动 NPC 生成」的入口。
    R2-NEW: categories 改为 list[str]
    """
    should_gen, context_hint = _should_generate_npcs(db, categories)
    if not should_gen:
        return []
    
    categories_str = '、'.join(categories) if categories else "谨慎行事"
    # 在 context_hint 中补充玩家本回合的具体选择
    full_context = (
        f"{context_hint}\n"
        f"玩家本回合选择了：「{choice_title}」（类别：{categories_str}）。\n"
        f"请生成1个与此选择直接相关的NPC。"
    )
    
    return _generate_and_persist_npcs(db, api, full_context, count=1, source="auto")


def _sync_narrative_npcs(db: GameDB, narrative: dict, new_npc_names: set = None):
    """
    处理叙事 AI 返回的 npc_updates：
    - 已有 NPC → 更新活跃时间 + 好感变化
    - 刚通过 new_npcs 注册的 → 也更新活跃时间
    - 未知名字且不在 new_npcs 中 → 从 npc_updates 中移除 + 警告
    """
    if new_npc_names is None:
        new_npc_names = set()
    
    current_turn = db.get_current_turn()
    existing_names = {n.name for n in db.get_npcs(alive=True)}
    # R8-fix#3: 将配偶、奴仆、主角名字也纳入已知名单，避免误报"未注册NPC"
    existing_names |= {s.name for s in db.get_spouses(alive=True)}
    existing_names |= {s.name for s in db.get_servants(alive=True)}
    try:
        protagonist = db.get_protagonist()
        if protagonist and protagonist.name:
            existing_names.add(protagonist.name)
    except Exception:
        pass
    
    # P1-fix: 收集合法更新，过滤掉未注册的 NPC
    valid_updates = []
    stripped_names = []
    
    for npc_update in narrative.get("npc_updates", []):
        if not isinstance(npc_update, dict):
            continue  # 跳过非 dict 项（AI 偶尔返回纯字符串）
        npc_name = npc_update.get("name", "")
        if not npc_name:
            continue
        
        if npc_name in existing_names:
            # 已有 NPC（含刚注册的）：更新活跃时间 + 好感变化
            db.update_npc_activity(npc_name, current_turn)
            affinity_hint = npc_update.get("affinity_hint", "")
            if affinity_hint:
                _apply_affinity_hint(db, npc_name, affinity_hint)
            valid_updates.append(npc_update)
        elif npc_name in new_npc_names:
            # 刚通过 _register_narrative_npcs 注册但可能还没刷新 existing_names
            valid_updates.append(npc_update)
        else:
            # 叙事提及了未注册的 NPC 且 new_npcs 中也没有数据 → 移除
            stripped_names.append(npc_name)
            _log.warning(f"  ⚠️ 移除未注册NPC「{npc_name}」的 npc_updates 条目"
                  f"（该人物未在 new_npcs 中注册，无法追踪）")
    
    # P1-fix: 用过滤后的列表替换原始列表，防止下游代码引用幽灵 NPC
    if stripped_names:
        narrative["npc_updates"] = valid_updates
        _log.info(f"  ℹ️ 本回合共移除 {len(stripped_names)} 个未注册NPC引用：{'、'.join(stripped_names)}")


def _apply_affinity_hint(db: GameDB, npc_name: str, hint: str):
    """
    尝试从 affinity_hint 中解析并应用好感度变化。
    
    R2-08: 限制单回合变化幅度 + 天花板/地板效应，防止好感飙升。
    """
    import re as _re
    match = _re.search(r'([+-]?\d+)', hint)
    if not match:
        return
    delta = int(match.group(1))
    if delta == 0:
        return
    
    # R2-08: 单回合变化上限 [-10, +8]
    delta = max(-10, min(8, delta))
    
    # 找到 NPC 并更新
    npcs = db.get_npcs(alive=True)
    for npc in npcs:
        if npc.name == npc_name:
            # R2-08: 天花板/地板效应
            if delta > 0:
                if npc.affinity >= 90:
                    delta = min(delta, 1)   # 90+ 最多 +1
                elif npc.affinity >= 80:
                    delta = min(delta, 3)   # 80-89 最多 +3
                elif npc.affinity >= 70:
                    delta = min(delta, 5)   # 70-79 最多 +5
            elif delta < 0:
                if npc.affinity <= 10:
                    delta = max(delta, -1)  # 10以下 最多 -1
                elif npc.affinity <= 20:
                    delta = max(delta, -3)  # 10-20 最多 -3
            
            new_affinity = max(0, min(100, npc.affinity + delta))
            db.update_npc(npc.id, affinity=new_affinity)
            break


# ═══════════════════════════════════════════
# 剧情线生命周期管理
# ═══════════════════════════════════════════

def _sync_plotlines(db: GameDB, narrative: dict) -> list[str]:
    """
    处理叙事 AI 返回的 plotline_updates：
    - action="new"      → 创建新剧情线
    - action="progress"  → 更新现有剧情线的进展
    - action="resolve"   → 完结剧情线
    
    匹配策略：按 title 精确匹配或包含匹配。
    
    Returns:
        玩家可见的剧情线变动消息列表（P4-A fix7）
    """
    updates = narrative.get("plotline_updates", [])
    if not updates or not isinstance(updates, list):
        return []
    
    current_turn = db.get_current_turn()
    player_messages = []  # P4-A fix7: 收集玩家可见消息
    
    for item in updates:
        if not isinstance(item, dict):
            continue
        
        action = item.get("action", "").strip().lower()
        title = item.get("title", "").strip()
        desc = item.get("description", "").strip()
        
        if not title:
            continue
        
        if action == "new":
            # 检查是否已存在同名剧情线（防止重复创建）
            existing = db.get_plotline_by_title(title)
            if existing:
                # 已存在 → 视为 progress
                _update_existing_plotline(db, existing, item, current_turn)
                _log.info(f"  📖 剧情线已存在，更新进展：【{existing.title}】")
                if desc:
                    player_messages.append(f"📖 剧情线推进：【{existing.title}】\n     └─ {desc}")
                else:
                    player_messages.append(f"📖 剧情线推进：【{existing.title}】")
                continue
            
            # 创建新剧情线
            involved = item.get("involved_characters", "")
            if isinstance(involved, list):
                involved = "，".join(str(c) for c in involved)
            
            priority = item.get("priority", 5)
            if not isinstance(priority, int):
                try:
                    priority = int(priority)
                except (ValueError, TypeError):
                    priority = 5
            priority = max(1, min(10, priority))
            
            next_trigger = item.get("next_trigger_turn", 0)
            if not isinstance(next_trigger, int):
                try:
                    next_trigger = int(next_trigger)
                except (ValueError, TypeError):
                    next_trigger = 0
            
            plotline_data = {
                "title": title,
                "description": desc,
                "started_turn": current_turn,
                "status": "active",
                "involved_characters": involved,
                "priority": priority,
                "next_trigger_turn": next_trigger,
                "notes": item.get("notes", ""),
            }
            pid = db.add_plotline(plotline_data)
            _log.info(f"  📖 新剧情线开启：【{title}】（优先级{priority}，ID={pid}）")
            # P4-A fix7: 玩家消息含描述
            if desc:
                player_messages.append(f"📖 新剧情线：【{title}】\n     └─ {desc}")
            else:
                player_messages.append(f"📖 新剧情线：【{title}】")
        
        elif action == "progress":
            existing = db.get_plotline_by_title(title)
            if not existing:
                _log.warning(f"  ⚠️ 剧情线推进失败：未找到【{title}】")
                continue
            _update_existing_plotline(db, existing, item, current_turn)
            _log.info(f"  📖 剧情线推进：【{existing.title}】")
            # P4-A fix7: 玩家消息含描述
            progress_desc = desc or existing.description
            if progress_desc:
                player_messages.append(f"📖 剧情线推进：【{existing.title}】\n     └─ {progress_desc}")
            else:
                player_messages.append(f"📖 剧情线推进：【{existing.title}】")
        
        elif action == "resolve":
            existing = db.get_plotline_by_title(title)
            if not existing:
                _log.warning(f"  ⚠️ 剧情线完结失败：未找到【{title}】")
                continue
            
            # --- P4-A fix11: 孕产剧情线完结守卫 ---
            # AI可能在"准备就绪"时就标记完结，但实际应等到出生事件触发后
            # 精准匹配孕产类剧情线，避免误伤"子嗣教养""子嗣争嫡"等非孕产线
            _PREGNANCY_PLOTLINE_KEYWORDS = ("有孕", "怀孕", "临盆", "添丁", "怀胎", "待产", "分娩", "子嗣之喜")
            plotline_text = (existing.title or "") + (existing.description or "")
            is_pregnancy_plotline = any(kw in plotline_text for kw in _PREGNANCY_PLOTLINE_KEYWORDS)
            if is_pregnancy_plotline:
                pregnant_spouses = [s for s in db.get_spouses(alive=True) if s.is_pregnant]
                children_this_turn = [c for c in db.get_children() if c.birth_turn == current_turn]
                if pregnant_spouses and not children_this_turn:
                    # 仍有人怀孕且本回合无出生 → 降级为 progress
                    _log.warning(f"  ⚠️ 剧情线【{existing.title}】尚有夫侍在孕中、婴儿未出生，不可完结，降级为推进")
                    _update_existing_plotline(db, existing, item, current_turn)
                    progress_desc = desc or existing.description
                    if progress_desc:
                        player_messages.append(f"📖 剧情线推进：【{existing.title}】\n     └─ {progress_desc}")
                    else:
                        player_messages.append(f"📖 剧情线推进：【{existing.title}】")
                    continue
            # --- end fix11 ---
            
            # 更新最终描述（如有），然后标记完结
            final_desc = desc
            if final_desc:
                db.update_plotline(existing.id, description=final_desc)
            
            resolution = item.get("notes", "").strip() or "已完结"
            db.update_plotline(existing.id, notes=resolution)
            db.resolve_plotline(existing.id, "resolved")
            
            age = current_turn - existing.started_turn
            _log.info(f"  📖 剧情线完结：【{existing.title}】（历时{age}回合）")
            # P4-A fix7: 玩家消息含完结说明
            resolve_text = final_desc or existing.description or resolution
            player_messages.append(f"📖 剧情线完结：【{existing.title}】（历时{age}回合）\n     └─ {resolve_text}")
            
            # 记录到事件日志
            db.insert_event(
                "plotline", f"剧情线完结：{existing.title}",
                final_desc or existing.description,
                consequences=resolution
            )
        
        else:
            _log.warning(f"  ⚠️ 未知剧情线操作：action='{action}'，跳过")
    
    return player_messages


def _update_existing_plotline(db: GameDB, plotline, item: dict, current_turn: int):
    """更新现有剧情线的字段"""
    updates = {}
    
    desc = item.get("description", "").strip()
    if desc:
        updates["description"] = desc
    
    notes = item.get("notes", "").strip()
    if notes:
        updates["notes"] = notes
    
    priority = item.get("priority")
    if priority is not None:
        try:
            updates["priority"] = max(1, min(10, int(priority)))
        except (ValueError, TypeError):
            pass
    
    next_trigger = item.get("next_trigger_turn")
    if next_trigger is not None:
        try:
            updates["next_trigger_turn"] = int(next_trigger)
        except (ValueError, TypeError):
            pass
    
    involved = item.get("involved_characters")
    if involved:
        if isinstance(involved, list):
            involved = "，".join(str(c) for c in involved)
        updates["involved_characters"] = involved
    
    if updates:
        db.update_plotline(plotline.id, **updates)


# fix#16.2: 剧情线超期自动收束
# ═══════════════════════════════════════════

MAX_PLOTLINE_AGE = 8  # 硬性上限：超过8回合自动收束（prompt在6回合就要求resolve）

def _auto_resolve_overdue_plotlines(db: GameDB) -> list[str]:
    """
    fix#16.2: 代码级安全网——自动收束严重超期的剧情线。
    
    逻辑：如果一条剧情线已存在超过 MAX_PLOTLINE_AGE 回合且仍为active，
    说明AI未遵守prompt中的收束要求，系统强制resolve它。
    
    Returns:
        玩家可见消息列表
    """
    plotlines = db.get_active_plotlines()
    if not plotlines:
        return []
    
    current_turn = db.get_current_turn()
    player_messages = []
    
    for pl in plotlines:
        age = current_turn - pl.started_turn
        if age >= MAX_PLOTLINE_AGE:
            # 强制收束
            resolution_note = f"此剧情线已持续{age}回合，自动收束（事态发展已超出原有范畴）"
            db.update_plotline(pl.id, notes=resolution_note)
            db.resolve_plotline(pl.id, "resolved")
            
            _log.warning(f"  ⚠️ 剧情线自动收束：【{pl.title}】（已持续{age}回合，超过{MAX_PLOTLINE_AGE}回合上限）")
            player_messages.append(
                f"📖 剧情线收束：【{pl.title}】（历时{age}回合）\n"
                f"     └─ 此阶段告一段落，后续发展将以新剧情线呈现"
            )
            
            # 记录事件日志
            db.insert_event(
                "plotline", f"剧情线自动收束：{pl.title}",
                f"已持续{age}回合，超出生命周期上限，系统自动收束",
                consequences=resolution_note
            )
    
    return player_messages


# ═══ R8-fix#8: 路线确认时机校验 ═══

# 选择类别 → 发展方向映射
_CATEGORY_TO_DIRECTION = {
    "苦读诗书": "civil",
    "专注公务": "civil",
    "尝试经商": "commerce",
    "踏实劳作": "agriculture",  # R10-fix#7: 新增务农方向
    "习武练兵": "military",
}

# 路线名称 → 发展方向映射
_PATH_TO_DIRECTION = {
    "civil": ["科举", "文官", "仕途"],
    "commerce": ["经商", "商业", "商", "贸"],
    "military": ["武官", "从军", "军", "武"],
    "agriculture": ["田庄", "农", "耕"],  # R10-fix#7
}


def _infer_direction_from_path(career_path: str) -> str | None:
    """从 career_path 字符串推断发展方向"""
    if not career_path:
        return None
    for direction, keywords in _PATH_TO_DIRECTION.items():
        if any(kw in career_path for kw in keywords):
            return direction
    return None


def _count_direction_turns(db: GameDB, direction: str) -> int:
    """
    查询历史选择中有多少个回合的选择类别属于指定方向。
    只统计不同回合数（同一回合多选只算1次）。
    """
    events = db.get_recent_events(last_n_turns=20)
    direction_turns = set()
    for evt in events:
        if evt.event_type != "player_choice":
            continue
        desc = evt.description or ""
        # 解析"类别：苦读诗书、尝试经商"
        if "类别：" in desc:
            cats_str = desc.split("类别：")[1].strip()
            cats = [c.strip() for c in cats_str.split("、")]
            for cat in cats:
                if _CATEGORY_TO_DIRECTION.get(cat) == direction:
                    direction_turns.add(evt.turn)
                    break
    return len(direction_turns)


def _should_block_premature_path(db: GameDB, career_update: dict, current_turn: int) -> bool:
    """
    R8-fix#8: 检查路线确认是否过早。
    
    规则：从"白手起家/待定"首次确认具体路线时，
    必须有至少2个不同回合的选择属于该方向。
    
    已有路线的晋升（如"秀才→举人"）不受限制。
    """
    new_path = career_update.get("new_career_path", "")
    if not new_path or not new_path.strip():
        return False  # 没有路线变更，仅品级变化→不拦截
    
    protagonist = db.get_protagonist()
    old_path = protagonist.career_path
    
    # 只拦截从"白手起家/待定/空"变为具体路线的情况
    if old_path not in ("白手起家", "待定", "", None):
        return False  # 已有路线→路线内变化→不拦截
    
    direction = _infer_direction_from_path(new_path.strip())
    if not direction:
        return False  # 无法识别方向→放行（让其他校验器处理）
    
    # 统计含本回合在内的同方向选择回合数
    direction_count = _count_direction_turns(db, direction)
    # 注意：本回合的 player_choice 事件已在 execute_turn 开头插入
    
    if direction_count < 2:
        _log.info(f"  ℹ️ R8-fix#8: 路线'{new_path}'方向'{direction}'仅有{direction_count}回合选择，"
              f"需至少2回合才能确认")
        return True
    
    return False


def _apply_career_update(db: GameDB, career_update: dict, turn_result):
    """
    P4-2: 应用仕途变动到数据库。
    
    处理：
    - 更新 career_path 和 career_rank
    - 记录晋升事件到日志
    - 应用晋升带来的权势/名声加成
    """
    new_rank = career_update.get("new_career_rank", "")
    new_path = career_update.get("new_career_path", "")
    reason = career_update.get("reason", "")
    
    if not new_rank or not isinstance(new_rank, str) or not new_rank.strip():
        return
    
    new_rank = new_rank.strip()
    protagonist = db.get_protagonist()
    old_rank = protagonist.career_rank
    
    # 如果品级没有实质变化，跳过
    if new_rank == old_rank and not new_path:
        return
    
    updates = {"career_rank": new_rank}
    if new_path and new_path.strip():
        updates["career_path"] = new_path.strip()
    
    # 计算晋升效果（权势加成等）
    from rules.career_validator import get_promotion_effects
    effects = get_promotion_effects(old_rank, new_rank)
    
    power_bonus = effects.get("_power_bonus", 0)
    rep_bonus = effects.get("_reputation_bonus", 0)
    
    if power_bonus:
        current_power = protagonist.power + (turn_result.power_change if turn_result else 0)
        from engine.turn_processor import clamp
        updates["power"] = clamp(current_power + power_bonus)
        turn_result.power_change = turn_result.power_change + power_bonus
    
    if rep_bonus:
        current_rep = protagonist.reputation + (turn_result.reputation_change if turn_result else 0)
        from engine.turn_processor import clamp
        updates["reputation"] = clamp(current_rep + rep_bonus)
        turn_result.reputation_change = turn_result.reputation_change + rep_bonus
    
    db.update_protagonist(**updates)
    
    # 记录仕途变动事件
    event_desc = f"{old_rank}→{new_rank}"
    if reason:
        event_desc += f"（{reason}）"
    db.insert_event("career", "仕途变动", event_desc)
    
    _log.info(f"  🏛️ 仕途变动：{old_rank} → {new_rank}")
    if power_bonus:
        _log.info(f"  📈 权势 +{power_bonus}（品级提升加成）")
    if rep_bonus:
        _log.info(f"  📈 名声 +{rep_bonus}（功名加成）")
    
    # 保存到 turn_result 供终端渲染
    turn_result.career_change = {
        "old_rank": old_rank,
        "new_rank": new_rank,
        "reason": reason,
    }


def execute_turn(db: GameDB, api: DeepSeekClient, player_input: str,
                 narrative_stream_callback=None,
                 pre_narrative_callback=None) -> tuple[TurnResult, dict]:
    """
    执行一个完整回合
    
    步骤：
    ① 解析玩家选择 → 映射到选择类别
    ② 数值计算（程序完成，不调 API）
    ③ 构建 Prompt → 调用 AI 生成叙事
    ④ 后处理校验 → 如有违规则重试
    ⑤ 将结果写入事件日志
    ⑥ 保存下回合选项
    
    Returns:
        (TurnResult, narrative_dict)
    """
    _turn_start_time = time.time()
    
    # ① 解析玩家选择
    current_turn = db.get_current_turn()
    
    # P3-B Week 5: 设置成本追踪器的当前回合
    api.set_current_turn(current_turn)
    
    # ═══ P0-B fix#2: 旧存档清理 — 移除 npcs 表中与 spouses 表重名的记录 ═══
    try:
        _cleanup_stale_spouse_npcs(db)
    except Exception as e:
        _log.warning(f"  ⚠️ 旧存档NPC清理异常（不影响游戏）：{e}")
    
    # P0-A: 从玩家输入中提取取名指令（在 classify_choice 之前）
    naming_child_id = None
    naming_child_name = None
    player_input_for_choice = player_input
    try:
        player_input_for_choice, naming_child_id, naming_child_name = \
            extract_naming_from_input(player_input, db)
    except Exception as e:
        _log.warning(f"  ⚠️ 取名解析异常：{e}")
    
    # P0-A: 如果有取名，校验并应用
    if naming_child_id and naming_child_name:
        protagonist = db.get_protagonist()
        surname = protagonist.name[0] if protagonist and protagonist.name else ""
        household = db.get_household()
        gen_chars_str = household.generation_chars if household else ""
        # 获取子嗣性别
        _naming_child = None
        for _c in db.get_children(alive=False):
            if _c.id == naming_child_id:
                _naming_child = _c
                break
        gen_char = ""
        if _naming_child and protagonist:
            gen_char = parse_gen_char_by_sex(gen_chars_str, protagonist.generation, _naming_child.sex)
        
        is_valid, msg = validate_custom_name(naming_child_name, surname, gen_char, db)
        if is_valid:
            apply_naming(db, naming_child_id, naming_child_name)
            order_label = get_birth_order_label(db, naming_child_id, _naming_child.sex) if _naming_child else "子嗣"
            db.insert_event("family", f"{order_label}取名",
                           f"{order_label}取名\u201c{naming_child_name}\u201d。{msg}")
            _log.info(f"  ✏️ 玩家为{order_label}取名：{naming_child_name} {msg}")
        else:
            _log.warning(f"  ⚠️ 取名校验失败：{msg}（玩家输入：{naming_child_name}）")
    
    turn_options = db.get_turn_options(current_turn)
    choice_title, categories = classify_choice(player_input_for_choice, turn_options)
    
    _log.info(f"  📋 玩家选择：{choice_title}（类别：{'、'.join(categories)}）")

    # R8-fix#8: 记录玩家选择类别，用于路线确认前的历史回溯
    db.insert_event("player_choice", choice_title, 
                    f"类别：{'、'.join(categories)}")

    # ①.5 检测婚姻选择 → 从 spouse_candidates 入库 spouses
    origin_mismatch_hint, marriage_cost = _try_enroll_spouse(db, choice_title, current_turn)

    # ①.7 P5: 构建 NPC 引入提示（替代旧的独立 NPC 生成）
    npc_hint = _build_npc_hint(db, categories)

    # ② 机械性数值计算（不含属性变化，属性由 AI 驱动）
    turn_result = process_turn_mechanical(db, player_input, choice_title, categories)
    
    # R8-fix#4: 注入婚姻费用到一次性支出
    if marriage_cost:
        turn_result.one_time_expenses.append(
            ("聘礼", marriage_cost.bride_price, f"迎娶{marriage_cost.spouse_name}")
        )
        turn_result.one_time_expenses.append(
            (f"婚宴·{marriage_cost.wedding_tier}", marriage_cost.wedding_cost,
             f"{marriage_cost.final_rank}婚仪")
        )
        turn_result.reputation_change += marriage_cost.reputation_delta
        _recalculate_quarterly_totals(turn_result)
        
        # R11-fix#13: 补扣婚姻费用到DB
        # _apply_mechanical_to_db 已在 process_turn_mechanical 内执行完毕，
        # 当时 silver_change 尚未包含婚姻费用，因此DB银两未扣除聘礼+婚宴。
        # 此处手动补扣，确保 DB silver 与 silver_change 一致。
        marriage_total = marriage_cost.bride_price + marriage_cost.wedding_cost
        protagonist_fresh = db.get_protagonist()
        new_silver = round(protagonist_fresh.silver - marriage_total, 1)
        db.update_protagonist(silver=new_silver)
        _log.info(f"  💒 婚姻费用已从银两中扣除：{protagonist_fresh.silver} - {marriage_total} = {new_silver}")
    
    for msg in turn_result.messages:
        _log.info(f"  📊 {msg}")

    # ②.5 P3-C: 王朝事件处理（在主叙事之前，以便事件注入 AI 上下文）
    try:
        from engine.dynasty_events import process_dynasty_tick, build_dynasty_event_context
        meta = db.get_game_meta()
        is_new_year = turn_result.is_new_year
        dynasty_events = process_dynasty_tick(
            db, current_turn, meta.current_season, meta.current_year, is_new_year
        )
        if dynasty_events:
            turn_result.dynasty_events = dynasty_events
            for evt in dynasty_events:
                icon = {"emperor_death": "⚰️", "emperor_succession": "👑", "war": "⚔️",
                        "disaster": "🌊", "reform": "📜", "faction": "🏛️",
                        "economy": "💰", "emperor_ill": "🤒"}.get(evt.event_type, "📢")
                _log.info(f"  {icon} 王朝事件：{evt.title}")
    except Exception as e:
        _log.warning(f"  ⚠️ 王朝事件处理异常：{e}")
        dynasty_events = []

    # ③ 构建 Prompt 并调用 AI
    # 推送机械数据预览（选择、属性变化、季度结算等在 API 调用前已就绪）
    if pre_narrative_callback:
        try:
            pre_narrative_callback(turn_result, choice_title, categories)
        except Exception as e:
            _log.warning(f"  ⚠️ pre_narrative_callback 异常：{e}")
    _log.info(f"  🤖 正在生成叙事...")
    messages = build_narrative_prompt(db, turn_result, choice_title,
                                      categories=categories,
                                      dynasty_events=getattr(turn_result, 'dynasty_events', []),
                                      origin_mismatch_hint=origin_mismatch_hint,
                                      npc_hint=npc_hint,
                                      marriage_cost=marriage_cost)
    _api_start = time.time()
    if narrative_stream_callback:
        narrative = api.generate_narrative_stream(
            messages, event_callback=narrative_stream_callback)
    else:
        narrative = api.generate_narrative(messages)
    _api_elapsed = time.time() - _api_start
    _log.info(f"  ⏱️ 主叙事API耗时：{_api_elapsed:.1f}s")

    # ③.5 后处理：修正常见称谓错误（递归覆盖所有字符串字段）
    narrative = fix_narrative_json(narrative, db=db)

    # ③.6 P4B-fix: 清理叙事列表字段中的非dict项（AI偶尔返回字符串而非对象）
    _sanitize_narrative_lists(narrative)

    # ④ 后处理校验（P4A-fix#10: 分类校验，避免为可本地修正的称谓违规触发API重试）
    structural, locally_fixable, needs_retry = validate_narrative_json_classified(narrative)
    
    # ④.5 P4-2: 校验仕途变动合理性
    from rules.output_validator import validate_career_update
    protagonist = db.get_protagonist()
    protag_attrs = {
        "intelligence": protagonist.intelligence,
        "martial": protagonist.martial,
        "worldliness": protagonist.worldliness,
        "leadership": protagonist.leadership,
    }
    career_violations = validate_career_update(
        narrative, protagonist.career_path, protagonist.career_rank, protag_attrs,
        current_turn=current_turn
    )
    # 仕途违规（非警告）需要拒绝并重试
    career_errors = [v for v in career_violations if "不合理" in v]
    career_warnings = [v for v in career_violations if "警告" in v]
    for w in career_warnings:
        _log.info(f"  ℹ️ {w}")
    
    # P4A-fix#10: 称谓违规如果经过 fix_narrative_json 后仍然存在，说明递归修正遗漏了
    # 尝试对整个 JSON 字符串做最后一次全文替换
    if locally_fixable:
        _log.info(f"  🔧 本地修正残留称谓违规（{len(locally_fixable)}项）...")
        for v in locally_fixable:
            _log.info(f"    {v}")
        # 全文替换兜底：序列化→替换→反序列化
        raw_json = json.dumps(narrative, ensure_ascii=False)
        raw_json = fix_common_terminology(raw_json)
        try:
            narrative = json.loads(raw_json)
        except json.JSONDecodeError:
            _log.warning(f"  ⚠️ 全文替换后JSON解析失败，保留原版本")
        # 重新校验，看是否已清除
        _, still_fixable, _ = validate_narrative_json_classified(narrative)
        if still_fixable:
            _log.info(f"  ℹ️ {len(still_fixable)}项称谓违规本地修正后仍存在（已忽略，不触发API重试）")
    
    # P4A-fix#10: 只有结构性违规、逻辑违规、仕途错误才触发 API 重试
    must_retry = structural + needs_retry + career_errors
    
    if must_retry:
        _log.warning(f"  ⚠️ 检测到需AI修正的违规（{len(must_retry)}项），正在重新生成...")
        for v in must_retry:
            _log.info(f"    {v}")
        
        # 添加修正指令并重试
        correction = build_correction_prompt(must_retry)
        messages.append({"role": "assistant", "content": json.dumps(narrative, ensure_ascii=False)})
        messages.append({"role": "user", "content": correction})
        _corr_start = time.time()
        narrative = api.generate_narrative(messages, call_type="correction")
        _log.info(f"  ⏱️ 校验重试API耗时：{time.time() - _corr_start:.1f}s")
        narrative = fix_narrative_json(narrative, db=db)  # 再次修正
        _sanitize_narrative_lists(narrative)  # P4B-fix
        
        # 二次校验（只检查结构性和需重试的）
        structural2, _, needs_retry2 = validate_narrative_json_classified(narrative)
        career_violations2 = validate_career_update(
            narrative, protagonist.career_path, protagonist.career_rank, protag_attrs,
            current_turn=current_turn
        )
        career_errors2 = [v for v in career_violations2 if "不合理" in v]
        remaining = structural2 + needs_retry2 + career_errors2
        if remaining:
            _log.warning(f"  ⚠️ 二次校验仍有{len(remaining)}项问题，将使用当前版本并标记")
            for v in remaining:
                _log.info(f"    {v}")
    elif not locally_fixable:
        # 无任何违规——什么都不打印（静默通过）
        pass

    # ④.9 R2-NEW: 校验并应用 AI 的属性变化
    ai_stat_changes = narrative.get("stat_changes", {})
    validated = validate_stat_changes(ai_stat_changes, categories)
    apply_ai_stat_changes(db, validated, turn_result)

    # ④.10 R2-02: 校验并应用 AI 的产业变动
    ai_property_updates = narrative.get("property_updates", [])
    if ai_property_updates:
        existing_props = db.get_properties()
        validated_props = validate_property_updates(ai_property_updates, existing_props)
        if validated_props:
            apply_property_updates(db, validated_props, turn_result)

    # R10-fix#5 / P1-fix: 叙事-产业一致性检查
    # 关键词分为两组：正向经济活动 vs 负向（排除误判用）
    _ECON_POSITIVE_KW = [
        "签约", "契约", "供货", "供粮", "成交", "利润", "月入", "铺面",
        "买卖", "商路", "销路", "订单", "进货", "出货", "合作", "丰收",
        "增产", "扩产", "收入增", "利润增", "生意红火", "供不应求",
        "开张", "新铺", "新店", "分号", "加盟", "承包",
    ]
    _ECON_NEGATIVE_KW = [
        "亏损", "倒闭", "关张", "荒废", "破产", "血本无归",
        "赔了", "利润下降", "收入减", "萧条", "入不敷出",
    ]
    _family_text = " ".join(
        e.get("description", "") + " " + e.get("consequences", "")
        for e in narrative.get("family_events", [])
    )
    _matched_positive = [kw for kw in _ECON_POSITIVE_KW if kw in _family_text]
    _matched_negative = [kw for kw in _ECON_NEGATIVE_KW if kw in _family_text]
    _has_econ_narrative = bool(_matched_positive) and not _matched_negative
    _has_property_update = bool(ai_property_updates)
    if _has_econ_narrative and not _has_property_update:
        _log.warning(f"  ⚠️ 叙事-产业一致性警告：家族事件中提及经济活动"
              f"（关键词：{'、'.join(_matched_positive[:3])}），"
              f"但 AI 未输出 property_updates。月收入可能与叙事脱节。")
        # P1: 将不一致信息附加到 turn_result，便于监控和调试
        if not hasattr(turn_result, 'consistency_warnings'):
            turn_result.consistency_warnings = []
        turn_result.consistency_warnings.append(
            f"叙事提及经济活动（{'、'.join(_matched_positive[:3])}）但无 property_updates"
        )

    # ④.11 v2.1: 校验并应用 AI 的支出调整
    ai_expense_changes = narrative.get("expense_changes", [])
    if ai_expense_changes and isinstance(ai_expense_changes, list):
        # fix#6: 构建支出项索引，支持模糊匹配
        all_items = db.get_expense_items()
        _item_index = {}  # (category, label) → item
        _label_index = {}  # label → (category, label)  （按label反查）
        for item in all_items:
            _item_index[(item.category, item.label)] = item
            _label_index[item.label] = (item.category, item.label)
        
        # AI常见的中文category → 实际英文category映射
        _CAT_ALIAS = {
            "家用": "household", "生活": "household", "基本": "household",
            "奴仆": "servant", "仆人": "servant",
            "夫侍": "spouse", "月银": "spouse", "正夫": "spouse", "侧夫": "spouse",
            "子女": "child", "教育": "education",
            "门面": "facade", "运营": "business", "产业": "business",
        }
        
        def _resolve_expense_item(category: str, label: str):
            """智能查找expense_item，返回 (real_category, real_label) 或 None"""
            # 1. 精确匹配
            if (category, label) in _item_index:
                return (category, label)
            # 2. category可能是中文别名
            real_cat = _CAT_ALIAS.get(category)
            if real_cat and (real_cat, label) in _item_index:
                return (real_cat, label)
            # 3. AI可能把label当作category（如 category="家用", label="家用"）
            if label in _label_index:
                return _label_index[label]
            # 4. AI的category可能就是label（如 category="正夫·钱淑宁月银"）
            if category in _label_index:
                return _label_index[category]
            # 5. 模糊匹配：label包含关系
            for real_label, real_key in _label_index.items():
                if label in real_label or real_label in label:
                    return real_key
            return None
        
        for change in ai_expense_changes:
            try:
                action = change.get("action", "adjust")
                category = change.get("category", "")
                label = change.get("label", "")
                # R9-fix#8: deduct 用 amount 字段，其他操作用 new_amount
                new_amount = float(change.get("new_amount", 0) or change.get("amount", 0))
                reason = change.get("reason", "")
                duration = int(change.get("duration", 0))

                if action == "adjust" and (category or label):
                    resolved = _resolve_expense_item(category, label)
                    if resolved:
                        real_cat, real_label = resolved
                        success = db.update_expense_item_amount(real_cat, real_label, new_amount)
                        if success:
                            _log.info(f"  💰 支出调整：{real_label} → {new_amount:.1f}两（{reason}）")
                        else:
                            _log.warning(f"  ⚠️ 支出调整失败：{real_cat}/{real_label} 更新失败")
                    else:
                        _log.warning(f"  ⚠️ 支出调整跳过：未找到匹配项 {category}/{label}")
                elif action == "add" and label and new_amount > 0:
                    cat = _CAT_ALIAS.get(category, category) or "special"
                    db.upsert_expense_item(
                        category=cat, label=label,
                        amount=new_amount, base_amount=new_amount,
                        min_amount=0, max_amount=round(new_amount * 2, 1),
                        source="ai", duration=duration,
                        notes=reason
                    )
                    _log.info(f"  💰 新增支出：{label} {new_amount:.1f}两" +
                          (f"（持续{duration}回合）" if duration else "") +
                          f"（{reason}）")
                elif action == "remove" and label:
                    resolved = _resolve_expense_item(category or "special", label)
                    if resolved:
                        db.remove_expense_item(*resolved)
                        _log.info(f"  💰 移除支出：{label}（{reason}）")
                    else:
                        _log.warning(f"  ⚠️ 移除支出跳过：未找到匹配项 {label}")
                # ═══ R9-fix#8: 一次性扣款（投资/打点/购置等） ═══
                elif action == "deduct" and label and new_amount > 0:
                    # R10-fix#4: 过滤AI重复报告的婚姻费用（系统已自动扣除）
                    _WEDDING_DEDUCT_KEYWORDS = ["婚礼", "聘礼", "婚宴", "迎娶", "嫁妆", "婚事", "娶夫", "纳妾"]
                    if marriage_cost and any(kw in label for kw in _WEDDING_DEDUCT_KEYWORDS):
                        _log.warning(f"  ⚠️ 跳过重复扣款：{label} {new_amount:.0f}两（婚姻费用已由系统处理）")
                        continue
                    
                    # 合理性钳制：单次扣款不超过当前银两的80%（防AI虚构天价开支）
                    protagonist = db.get_protagonist()
                    max_deduct = max(protagonist.silver * 0.8, 50)  # 至少允许50两
                    clamped = min(new_amount, max_deduct)
                    if clamped < new_amount:
                        _log.warning(f"  ⚠️ 一次性扣款钳制：{label} {new_amount:.0f}两→{clamped:.0f}两"
                              f"（上限{max_deduct:.0f}）")
                        new_amount = clamped
                    
                    # 直接扣减DB银两（此时 _apply_mechanical_to_db 已执行完毕）
                    new_silver = round(protagonist.silver - new_amount, 1)
                    db.update_protagonist(silver=new_silver)
                    
                    # 同步到 turn_result 供显示
                    turn_result.one_time_expenses.append(
                        (label, new_amount, reason)
                    )
                    turn_result.silver_change -= new_amount
                    
                    _log.info(f"  💸 一次性扣款：{label} {new_amount:.0f}两（{reason}）")
            except Exception as e:
                _log.warning(f"  ⚠️ 支出调整异常：{e}")
        
        # 重新计算月支出并更新
        from engine.turn_processor import sync_expense_items
        sync_expense_items(db)
        all_items = db.get_expense_items()
        new_monthly = sum(item.amount for item in all_items)
        db.update_protagonist(monthly_expense=round(new_monthly, 1))

    # ④.12 R8-fix#13: 修正季度结算显示 + 生成下季预估
    # 必须在 property_updates 和 expense_changes 全部应用后调用
    try:
        from engine.turn_processor import finalize_quarterly_display
        finalize_quarterly_display(db, turn_result)
    except Exception as e:
        _log.info(f"  ℹ️ 季度显示修正跳过：{e}")

    # ⑤ 写入事件日志
    for event in narrative.get("national_events", []):
        db.insert_event("national", event.get("title", ""), event.get("description", ""))
    
    for event in narrative.get("family_events", []):
        db.insert_event(
            "family", 
            event.get("title", ""), 
            event.get("description", ""),
            consequences=event.get("consequences", "")
        )
    
    # 记录叙事摘要
    summary = narrative.get("narrative_summary", choice_title)
    db.insert_event("turn_summary", f"第{db.get_current_turn()}回合", summary)

    # ⑥ P5: 从叙事中注册新 NPC（叙事驱动 NPC 生成）
    new_npcs_registered = _register_narrative_npcs(db, narrative)
    
    # ⑥.1 同步叙事中已有 NPC 的动态（更新活跃时间 + 好感变化）
    _sync_narrative_npcs(db, narrative, new_npc_names={n["name"] for n in new_npcs_registered})
    
    # ⑥.2 P5: 兜底 NPC 生成标记（实际执行移入 ⑧.8 并行块，避免串行阻塞）
    _need_fallback_npcs = not new_npcs_registered

    # ⑥.3 R2-01 Layer 2：叙事后婚姻校验（AI JSON 输出 marriage_event）
    # 当 Layer 1（关键词匹配）未触发，但 AI 叙事中描述了婚礼时，此处补录
    try:
        _post_narrative_marriage_check(db, narrative, current_turn)
    except Exception as e:
        _log.warning(f"  ⚠️ Layer2 婚姻校验异常：{e}")

    # ⑥.4 R9-fix#10: 怀孕初始化（AI叙事驱动）
    # AI 通过 pregnancy_announcement 字段报告怀孕 → 程序设置 is_pregnant=True
    try:
        _handle_pregnancy_announcement(db, narrative)
    except Exception as e:
        _log.warning(f"  ⚠️ 怀孕初始化异常：{e}")

    # ⑥.4b P0-B fix#6: 子嗣婚姻记录（AI叙事驱动）
    # AI 通过 child_marriage 字段报告子嗣成婚 → 程序设置 is_married=True
    try:
        _handle_child_marriage(db, narrative)
    except Exception as e:
        _log.warning(f"  ⚠️ 子嗣婚姻记录异常：{e}")
    # 兜底：从叙事文本中扫描子嗣婚姻关键词（AI 忘填 child_marriage 时）
    try:
        _scan_child_marriage_from_narrative(db, narrative)
    except Exception as e:
        _log.warning(f"  ⚠️ 子嗣婚姻兜底扫描异常：{e}")

    # ⑥.5 同步剧情线生命周期（新建/推进/完结）
    plotline_msgs = _sync_plotlines(db, narrative)
    # fix#16.2: 代码级强制收束——如果AI未主动resolve超期剧情线，系统自动收束
    auto_msgs = _auto_resolve_overdue_plotlines(db)
    plotline_msgs.extend(auto_msgs)
    # P4-A fix7: 存入 turn_result 供渲染
    if not hasattr(turn_result, 'plotline_messages'):
        turn_result.plotline_messages = []
    turn_result.plotline_messages.extend(plotline_msgs)

    # ⑦ 保存下回合选项（展平子选项）
    options = narrative.get("options", [])
    flat_options = []
    for opt in options:
        # 主选项
        main_opt = {k: v for k, v in opt.items() if k != "sub_options"}
        flat_options.append(main_opt)
        # 展平子选项
        for sub in opt.get("sub_options", []):
            sub_flat = dict(sub)
            sub_flat["is_sub_option"] = True
            sub_flat["parent_label"] = opt.get("label", "")
            # P4-B fix#2: 不再从母选项继承 description/risk/reward
            # AI 应为每个子选项生成独立的描述（由 prompt 约束）
            flat_options.append(sub_flat)
    next_turn = db.get_current_turn()
    # ═══ P4-A fix: 过滤不合条件的选项（如只有0-1夫侍时的恩宠选项） ═══
    flat_options = _filter_invalid_options(db, flat_options)
    
    # P0-A: 注入子嗣命名选项（如有待取名子嗣）
    options_context = narrative.get("options_context", "")
    if options_context and isinstance(options_context, str):
        options_context = fix_common_terminology(options_context.strip())
    try:
        flat_options, options_context = inject_naming_options(db, flat_options, options_context or "")
    except Exception as e:
        _log.warning(f"  ⚠️ 命名选项注入异常：{e}")
    
    db.save_turn_options(next_turn, flat_options)
    
    # P5-A fix8: 存储选项引导语
    if options_context:
        db.update_options_context(options_context)

    # ⑧ 更新王朝动态（R2-04: 扩展为全字段更新）
    dynasty_update = narrative.get("dynasty_update", {})
    if dynasty_update and isinstance(dynasty_update, dict):
        dynasty_changes = {}
        # 四项概述（文本字段）
        text_field_map = {
            "court_change": "court_status",
            "economy_change": "economy_status",
            "military_change": "military_status",
            "culture_change": "culture_status",
        }
        for json_key, db_field in text_field_map.items():
            val = dynasty_update.get(json_key)
            if val and isinstance(val, str) and val.strip():
                dynasty_changes[db_field] = fix_common_terminology(val.strip())
        
        # 皇室成员文本字段
        # fix#8: "无变化"表示AI确认无需更新，跳过覆写（保护系统管理的年龄）
        _NO_CHANGE_KW = {"无变化", "无", "不变", "同上", "unchanged", ""}
        
        heirs_update = dynasty_update.get("heirs_update")
        if heirs_update and isinstance(heirs_update, str) and heirs_update.strip():
            if heirs_update.strip() not in _NO_CHANGE_KW:
                # AI提供了具体内容：修正其中的年龄（防止AI擅自+1）
                corrected = _fix_ages_in_text(heirs_update.strip(), db.get_dynasty().heirs_info or "")
                dynasty_changes["heirs_info"] = fix_common_terminology(corrected)
        
        dowager_update = dynasty_update.get("dowager_update")
        if dowager_update and isinstance(dowager_update, str) and dowager_update.strip():
            if dowager_update.strip() not in _NO_CHANGE_KW:
                corrected = _fix_ages_in_text(dowager_update.strip(), db.get_dynasty().dowager_info or "")
                dynasty_changes["dowager_info"] = fix_common_terminology(corrected)
        
        # fix#5: 近况字段（与属性分离）
        dowager_status = dynasty_update.get("dowager_status")
        if dowager_status and isinstance(dowager_status, str) and dowager_status.strip():
            dynasty_changes["dowager_status"] = fix_common_terminology(dowager_status.strip())
        
        heirs_status = dynasty_update.get("heirs_status")
        if heirs_status and isinstance(heirs_status, str) and heirs_status.strip():
            # R9-fix#5+#9+#4: 校验称号/年龄/未成年怀孕
            current_heirs_info = db.get_dynasty().heirs_info or ""
            validated = _validate_heirs_status(heirs_status.strip(), current_heirs_info)
            dynasty_changes["heirs_status"] = fix_common_terminology(validated)
        
        emperor_status = dynasty_update.get("emperor_status")
        if emperor_status and isinstance(emperor_status, str) and emperor_status.strip():
            dynasty_changes["emperor_status"] = fix_common_terminology(emperor_status.strip())
        
        empress_status = dynasty_update.get("empress_status")
        if empress_status and isinstance(empress_status, str) and empress_status.strip():
            # R9-fix#4: 移除未成年皇嗣不合理怀孕描述
            current_heirs_info = db.get_dynasty().heirs_info or ""
            validated = _remove_underage_pregnancy_from_empress_status(
                empress_status.strip(), current_heirs_info
            )
            dynasty_changes["empress_status"] = fix_common_terminology(validated)
        
        # 数值字段（健康、能力分）
        # fix#12: 皇帝健康由系统 dynasty_events._decay_emperor_health() 按年龄自然衰减，
        #   AI 叙事只做事件性微调（如急病-5、调养+3）。
        #   为避免双重衰减导致皇帝过早驾崩，对 AI 的健康变动做 delta 钳位。
        current_dynasty = db.get_dynasty()
        for json_key, db_field, lo, hi in [
            ("emperor_health", "emperor_health", 0, 100),
            ("empress_health", "empress_health", 0, 100),
            ("emperor_ability_score", "emperor_ability_score", 0, 100),
        ]:
            val = dynasty_update.get(json_key)
            if val is not None:
                try:
                    val_int = int(val)
                    val_int = max(lo, min(hi, val_int))
                    
                    # fix#12: 对皇帝/皇后健康做 delta 钳位
                    if db_field in ("emperor_health", "empress_health"):
                        current_val = getattr(current_dynasty, db_field, val_int)
                        delta = val_int - current_val
                        # AI 每回合最多降 5 点（重大事件如急病），最多升 5 点（调养恢复）
                        # 如果 AI 只是照抄或微调（|delta| <= 5），原值通过
                        # 如果 AI 大幅改动（如一次降 15），钳位到 -5
                        MAX_AI_HEALTH_DELTA = 5
                        if delta < -MAX_AI_HEALTH_DELTA:
                            val_int = current_val - MAX_AI_HEALTH_DELTA
                        elif delta > MAX_AI_HEALTH_DELTA:
                            val_int = current_val + MAX_AI_HEALTH_DELTA
                        # 如果 AI 给的值等于当前值（无变化），跳过写入避免覆盖系统衰减
                        if val_int == current_val:
                            continue
                    
                    dynasty_changes[db_field] = val_int
                except (ValueError, TypeError):
                    pass
        
        if dynasty_changes:
            db.update_dynasty(**dynasty_changes)

    # ⑧.5 P4-1.1: 更新属性描述文字
    attr_desc_updates = narrative.get("attr_desc_updates", {})
    if attr_desc_updates and isinstance(attr_desc_updates, dict):
        desc_updates = {}
        valid_desc_fields = [
            "appearance_desc", "intelligence_desc", "leadership_desc",
            "martial_desc", "worldliness_desc", "reputation_desc", "power_desc"
        ]
        for field in valid_desc_fields:
            val = attr_desc_updates.get(field, "")
            if val and isinstance(val, str) and len(val.strip()) > 0:
                desc_updates[field] = val.strip()
        if desc_updates:
            db.update_protagonist(**desc_updates)
    
    # ⑧.6 R2-NEW: 属性变化已在 ④.9 步骤由 apply_ai_stat_changes() 处理
    # （旧代码：从 narrative.attr_change_reasons 读取纯文字原因）

    # ⑧.6.1 P5-A fix7a: 更新家族总体评价
    family_summary = narrative.get("family_summary", "")
    if family_summary and isinstance(family_summary, str) and family_summary.strip():
        family_summary = fix_common_terminology(family_summary.strip())
        db.update_household(family_summary=family_summary)

    # ⑧.7 P4-2: 处理仕途变动
    career_update = narrative.get("career_update", {})
    if career_update and isinstance(career_update, dict):
        # R8-fix#8: 路线首次确认需要至少2回合同方向选择
        if _should_block_premature_path(db, career_update, current_turn):
            _log.info(f"  🚫 R8-fix#8: 路线确认过早，忽略本次 career_update")
        else:
            _apply_career_update(db, career_update, turn_result)

    # ═══════════════════════════════════════════
    # Phase 3-B: 多次 API 调用（R4: 并行执行 NPC + 推演 + 兜底NPC）
    # ═══════════════════════════════════════════

    # ⑧.8 + ⑧.9 + ⑥.2: NPC 自主行为 + 复杂推演 + 兜底NPC生成 并行执行
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    npc_error = None
    reasoning_error = None
    fallback_npc_error = None
    
    def _run_npc():
        nonlocal npc_error
        try:
            _execute_npc_actions(db, api, narrative, turn_result)
        except Exception as e:
            npc_error = e
            _log.warning(f"  ⚠️ NPC自主行为异常：{e}")
    
    def _run_reasoning():
        nonlocal reasoning_error
        try:
            _execute_complex_reasoning(db, api, turn_result)
        except Exception as e:
            reasoning_error = e
            _log.warning(f"  ⚠️ 复杂推演异常：{e}")
    
    def _run_fallback_npcs():
        nonlocal fallback_npc_error
        try:
            _fallback_generate_npcs(db, api, categories, choice_title)
        except Exception as e:
            fallback_npc_error = e
            _log.warning(f"  ⚠️ 兜底NPC生成异常：{e}")
    
    _npc_reasoning_start = time.time()
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [
            executor.submit(_run_npc),
            executor.submit(_run_reasoning),
        ]
        # ⑥.2 兜底NPC生成：条件触发，与NPC行为/推演并行
        if _need_fallback_npcs:
            futures.append(executor.submit(_run_fallback_npcs))
        for f in as_completed(futures):
            f.result()  # propagate any uncaught exceptions
    _npc_reasoning_elapsed = time.time() - _npc_reasoning_start
    if _npc_reasoning_elapsed > 1.0:
        _log.info(f"  ⏱️ NPC/推演耗时：{_npc_reasoning_elapsed:.1f}s")
    
    if npc_error:
        _log.info(f"  ℹ️ NPC自主行为完成但有异常")
    if reasoning_error:
        _log.info(f"  ℹ️ 复杂推演完成但有异常")
    if fallback_npc_error:
        _log.info(f"  ℹ️ 兜底NPC生成完成但有异常")

    # ⑨ 处理生育事件
    if turn_result.birth_event:
        _handle_birth(db, api, turn_result.birth_event, narrative)
        # P0-A: 为新生儿存储取名候选
        try:
            # 找到刚创建的子嗣（本回合出生、name="待取名"）
            newborns = [c for c in db.get_children(alive=True)
                        if c.birth_turn == db.get_current_turn()
                        and (c.name == "待取名" or c.name.startswith("待取名_"))]
            for nb in newborns:
                store_naming_candidates_after_birth(db, nb.id, nb.father_id, narrative)
        except Exception as e:
            _log.warning(f"  ⚠️ 候选名存储异常：{e}")

    # ⑨.5 P0-B: 处理叙事子嗣注册（child_birth 结构化字段）
    try:
        handle_child_birth_field(db, narrative, api)
        # 对 child_birth 创建的子嗣也存储候选名
        newborns_cb = [c for c in db.get_children(alive=True)
                       if c.birth_turn == db.get_current_turn()
                       and (c.name == "待取名" or c.name.startswith("待取名_"))
                       and not getattr(c, 'naming_candidates', '')]
        for nb in newborns_cb:
            store_naming_candidates_after_birth(db, nb.id, nb.father_id, narrative)
    except Exception as e:
        _log.warning(f"  ⚠️ child_birth 处理异常：{e}")

    # ⑩ Phase 3: 子女成长（每回合推进）
    try:
        from engine.child_growth import grow_children
        growth_msgs = grow_children(db)
        for msg in growth_msgs:
            _log.info(f"  {msg}")
        if growth_msgs:
            turn_result.messages.extend(growth_msgs)
    except Exception as e:
        _log.warning(f"  ⚠️ 子女成长计算异常：{e}")

    # ⑩.5 P0-A: 满周岁自动命名（birth_turn + 4 回合未取名的子嗣）
    try:
        auto_naming_msgs = auto_name_overdue_children(db)
        for msg in auto_naming_msgs:
            _log.info(f"  {msg}")
        if auto_naming_msgs:
            turn_result.messages.extend(auto_naming_msgs)
    except Exception as e:
        _log.warning(f"  ⚠️ 自动命名异常：{e}")

    # ⑪ Phase 3: 传承触发检测
    try:
        from engine.succession import check_succession_trigger
        succession_signal = check_succession_trigger(db)
        if succession_signal:
            turn_result.succession_trigger = succession_signal
            if succession_signal == "death":
                turn_result.messages.append("💀 主角健康归零，即将触发代际传承...")
            elif succession_signal == "abdication":
                turn_result.messages.append("👑 主角已达退位年龄，可考虑传位于后人。")
    except Exception as e:
        _log.warning(f"  ⚠️ 传承检测异常：{e}")

    _total_elapsed = time.time() - _turn_start_time
    _log.info(f"  ⏱️ 回合执行总耗时：{_total_elapsed:.1f}s")

    return turn_result, narrative


# ═══════════════════════════════════════════
# Phase 3-B: 多次 API 调用辅助函数
# ═══════════════════════════════════════════

def _execute_npc_actions(db: GameDB, api: DeepSeekClient,
                         narrative: dict, turn_result):
    """
    第二次 API 调用：NPC 自主行为。
    
    Week 5 改进：
    - 传入主叙事摘要防矛盾
    - 后验证 NPC 行为合规性
    - 性格驱动行为提示
    - 优雅降级（NPC 调用失败不影响主流程）
    """
    from engine.npc_scheduler import (
        select_active_npcs, extract_mentioned_npcs,
        apply_npc_actions, validate_npc_actions,
        get_narrative_summary_for_npc
    )
    from engine.context_builder import build_npc_action_prompt
    
    # 检查：至少有 NPC 才有意义
    all_npcs = db.get_npcs(alive=True)
    if not all_npcs:
        return  # 无 NPC，跳过
    
    # 提取已在主叙事中出现的 NPC
    mentioned = extract_mentioned_npcs(narrative, db)
    
    # 选择需要推进的 NPC
    selected = select_active_npcs(db, max_count=3, exclude_names=mentioned)
    
    if not selected:
        return  # 没有需要推进的 NPC
    
    npc_names = [s["npc"].name for s in selected]
    _log.info(f"  🎭 NPC自主行为：{', '.join(npc_names)}")
    
    # Week 5: 提取主叙事摘要供防矛盾
    narrative_summary = get_narrative_summary_for_npc(narrative)
    
    # 构建 Prompt 并调用 API（带 narrative_summary）
    messages = build_npc_action_prompt(db, selected, narrative_summary)
    npc_result = api.generate_npc(messages, call_type="npc_action")
    
    # Week 5: 后验证
    npc_result, val_warnings = validate_npc_actions(npc_result, narrative, db)
    for w in val_warnings:
        _log.warning(f"  ⚠️ NPC验证：{w}")
    
    # 应用结果
    action_msgs = apply_npc_actions(db, npc_result)
    
    # 存入 turn_result
    turn_result.npc_action_results = action_msgs
    turn_result.npc_action_narrative = npc_result
    
    for msg in action_msgs:
        _log.info(f"  {msg}")


def _execute_complex_reasoning(db: GameDB, api: DeepSeekClient,
                               turn_result):
    """
    第三次 API 调用：复杂剧情推演（条件触发）。
    
    流程：
    1. 检查是否满足触发条件
    2. 如满足 → 获取核心剧情线 → 构建 Prompt
    3. 使用 reasoner 或 chat 模型进行推演
    4. 将结果写入数据库
    5. 存入 turn_result 供终端渲染
    """
    from engine.npc_scheduler import (
        should_trigger_complex_reasoning,
        get_reasoning_trigger_plotline,
        apply_reasoning_results
    )
    from engine.context_builder import build_complex_reasoning_prompt
    
    should_trigger, reason = should_trigger_complex_reasoning(db)
    
    if not should_trigger:
        return
    
    trigger_plotline = get_reasoning_trigger_plotline(db)
    if not trigger_plotline:
        return
    
    _log.info(f"  🔮 触发复杂推演：{reason}")
    _log.info(f"    核心剧情线：【{trigger_plotline['title']}】")
    
    # 构建 Prompt
    messages = build_complex_reasoning_prompt(db, trigger_plotline, reason)
    
    # 尝试使用 reasoner（更聪明），失败则降级为 chat
    try:
        reasoning_result = api.generate_complex_plot(messages)
    except Exception as e:
        _log.warning(f"  ⚠️ Reasoner 失败，降级为 chat：{e}")
        reasoning_result = api.generate_narrative(
            messages, temperature=0.7, max_tokens=4096
        )
    
    # 应用结果
    reasoning_msgs = apply_reasoning_results(db, reasoning_result)
    
    # 存入 turn_result
    turn_result.reasoning_results = reasoning_msgs
    
    for msg in reasoning_msgs:
        _log.info(f"  {msg}")
    
    # 更新剧情线的 next_trigger_turn（避免连续触发）
    if trigger_plotline.get("id"):
        db.update_plotline(
            trigger_plotline["id"],
            next_trigger_turn=db.get_current_turn() + 3
        )
        db.conn.commit()


# ═══════════════════════════════════════════
# Phase 3: 传承回合执行
# ═══════════════════════════════════════════

def handle_succession_turn(db: GameDB, api: DeepSeekClient,
                           heir_child_id: int, cause: str) -> tuple[dict, dict]:
    """
    执行传承回合：数据迁移 + AI 叙事生成。
    
    这个函数在主循环中被调用，当玩家确认继承人后执行。
    
    Week 3 增强：使用事务安全版传承 + 数据验证。
    
    Args:
        db: 数据库实例
        api: API 客户端
        heir_child_id: 继承人的 child_id
        cause: 'death' 或 'abdication'
    
    Returns:
        (succession_summary, narrative_dict)
    """
    from engine.succession import execute_succession_safe, execute_succession
    from engine.context_builder import build_succession_prompt
    
    # Step 1: 执行数据迁移（使用安全版本）
    _log.info("  👑 执行代际传承...")
    try:
        succession_summary = execute_succession_safe(db, heir_child_id, cause)
    except Exception as e:
        # 安全版本异常，回退到原始版本
        _log.warning(f"  ⚠️ 安全传承异常，使用标准流程：{e}")
        succession_summary = execute_succession(db, heir_child_id, cause)
    
    if "error" in succession_summary:
        _log.error(f"  ❌ 传承失败：{succession_summary['error']}")
        return succession_summary, {}
    
    # Step 2: 构建传承叙事 Prompt 并调用 API
    _log.info("  🤖 正在生成传承叙事...")
    messages = build_succession_prompt(db, succession_summary)
    narrative = api.generate_narrative(messages, temperature=0.8, max_tokens=6144)
    
    # Step 3: 后处理：修正常见称谓错误
    narrative = fix_narrative_json(narrative, db=db)
    _sanitize_narrative_lists(narrative)  # P4B-fix
    
    # Step 4: 写入事件日志
    for event in narrative.get("national_events", []):
        db.insert_event("national", event.get("title", ""), event.get("description", ""))
    
    for event in narrative.get("family_events", []):
        db.insert_event(
            "family",
            event.get("title", ""),
            event.get("description", ""),
            consequences=event.get("consequences", "")
        )
    
    # 记录传承事件
    old_name = succession_summary.get("old_protagonist", {}).get("name", "?")
    new_name = succession_summary.get("new_protagonist", {}).get("name", "?")
    cause_text = "亡故" if cause == "death" else "禅让"
    db.insert_event(
        "succession",
        f"第{succession_summary.get('new_generation', '?')}代传承",
        f"{old_name}{cause_text}，{new_name}继任家主。"
    )
    
    # Step 5: 更新属性描述（传承后新主角需要全套描述）
    attr_desc_updates = narrative.get("attr_desc_updates", {})
    if attr_desc_updates and isinstance(attr_desc_updates, dict):
        desc_updates = {}
        for field in ["appearance_desc", "intelligence_desc", "leadership_desc",
                       "martial_desc", "worldliness_desc", "reputation_desc", "power_desc"]:
            val = attr_desc_updates.get(field, "")
            if val and isinstance(val, str) and len(val.strip()) > 0:
                desc_updates[field] = val.strip()
        if desc_updates:
            db.update_protagonist(**desc_updates)
    
    # Step 6: 保存下回合选项（展平子选项）
    options = narrative.get("options", [])
    flat_options = []
    for opt in options:
        main_opt = {k: v for k, v in opt.items() if k != "sub_options"}
        flat_options.append(main_opt)
        for sub in opt.get("sub_options", []):
            sub_flat = dict(sub)
            sub_flat["is_sub_option"] = True
            sub_flat["parent_label"] = opt.get("label", "")
            # P4-B fix#2: 不再从母选项继承 description/risk/reward
            flat_options.append(sub_flat)
    next_turn = db.get_current_turn()
    # ═══ P4-A fix: 过滤不合条件的选项（如只有0-1夫侍时的恩宠选项） ═══
    flat_options = _filter_invalid_options(db, flat_options)
    
    # P0-A: 注入子嗣命名选项（如有待取名子嗣）
    options_context = narrative.get("options_context", "")
    if options_context and isinstance(options_context, str):
        options_context = fix_common_terminology(options_context.strip())
    try:
        flat_options, options_context = inject_naming_options(db, flat_options, options_context or "")
    except Exception as e:
        _log.warning(f"  ⚠️ 命名选项注入异常：{e}")
    
    db.save_turn_options(next_turn, flat_options)
    
    # P5-A fix8: 存储选项引导语
    if options_context:
        db.update_options_context(options_context)
    
    # Step 7: 同步剧情线
    _sync_plotlines(db, narrative)
    
    # Step 8: 更新王朝动态
    dynasty_update = narrative.get("dynasty_update", {})
    if dynasty_update and isinstance(dynasty_update, dict):
        dynasty_changes = {}
        if dynasty_update.get("court_change"):
            dynasty_changes["court_status"] = dynasty_update["court_change"]
        if dynasty_update.get("economy_change"):
            dynasty_changes["economy_status"] = dynasty_update["economy_change"]
        if dynasty_update.get("military_change"):
            dynasty_changes["military_status"] = dynasty_update["military_change"]
        if dynasty_changes:
            db.update_dynasty(**dynasty_changes)
    
    return succession_summary, narrative


_INIT_PROTAGONIST_KEYS = (
    "protagonist", "protag", "player", "character", "主角", "main_character",
)


def _extract_init_protagonist(data: dict) -> dict:
    """兼容常见键名，提取主角数据。"""
    if not isinstance(data, dict):
        return {}
    for key in _INIT_PROTAGONIST_KEYS:
        value = data.get(key)
        if isinstance(value, dict) and value.get("name"):
            return value
    return {}


def _init_data_complete(data: dict) -> tuple[bool, str]:
    """初始化 JSON 的最低完整性要求；截断修复后的半成品必须被拒绝。"""
    if not isinstance(data, dict):
        return False, "返回不是 JSON 对象"
    if not _extract_init_protagonist(data):
        return False, "缺少 protagonist.name"
    dynasty = data.get("dynasty")
    if not isinstance(dynasty, dict) or not dynasty.get("dynasty_name") or not dynasty.get("era_name"):
        return False, "缺少 dynasty.dynasty_name / era_name"
    options = data.get("initial_options")
    if not isinstance(options, list) or not options:
        return False, "initial_options 为空"
    return True, ""


def _generate_init_payload(api: DeepSeekClient, messages: list,
                           narrative_stream_callback=None,
                           max_tokens: int = 12288,
                           attempts: int = 3) -> dict:
    """生成初始化数据：校验完整性，失败则加大 token 预算重试；最终失败抛错。"""
    cur_max = max_tokens
    last_reason = ""
    for attempt in range(attempts):
        if narrative_stream_callback and attempt == 0:
            data = api.generate_narrative_stream(
                messages, temperature=0.7, max_tokens=cur_max,
                event_callback=narrative_stream_callback, call_type="init",
            )
        else:
            data = api.generate_init(messages, max_tokens=cur_max)
        _sanitize_narrative_lists(data)
        ok, reason = _init_data_complete(data)
        if ok:
            return data
        last_reason = reason
        _log.warning(
            f"  ⚠️ 初始化数据不完整（{reason}），第 {attempt + 1}/{attempts} 次返回被拒绝"
        )
        cur_max = min(cur_max + 2048, 16384)
        if attempt < attempts - 1:
            time.sleep(1 + attempt)
    raise RuntimeError(
        f"初始化失败：连续 {attempts} 次返回不完整数据（{last_reason}），请重试"
    )


def init_world(db: GameDB, api: DeepSeekClient,
               narrative_stream_callback=None) -> dict:
    """
    初始化游戏世界（第一回合）
    
    调用 AI 生成创意设定，然后由程序精确写入数据库。

    """
    _log.info("🌍 正在生成游戏世界...")
    _init_start = time.time()
    
    messages = build_init_prompt()
    init_data = _generate_init_payload(api, messages, narrative_stream_callback)
    _api_elapsed = time.time() - _init_start
    _log.info(f"  ⏱️ API 生成耗时：{_api_elapsed:.1f}s")
    
    # ─── DEBUG: 打印解析到的顶层键 ───
    _log.info(f"  📦 解析到的数据键：{list(init_data.keys())}")
    
    # ─── 数据验证与补全 ───
    dynasty_data = init_data.get("dynasty") or {}
    if not isinstance(dynasty_data, dict) or not dynasty_data.get("dynasty_name"):
        raise RuntimeError("初始化失败：缺少王朝数据")
    
    protag_data = _extract_init_protagonist(init_data)
    if not protag_data:
        raise RuntimeError("初始化失败：缺少主角数据")
    
    # 打印关键数据确认
    _log.info(f"  📋 王朝：{dynasty_data.get('dynasty_name', '?')}·{dynasty_data.get('era_name', '?')}")
    _log.info(f"  📋 主角：{protag_data.get('name', '(缺失)')}，{protag_data.get('age', '?')}岁，出身{protag_data.get('origin', '(缺失)')}")
    _log.info(f"  📋 奴仆：{len(init_data.get('servants', []))}人，选项：{len(init_data.get('initial_options', []))}个")
    
    # 写入王朝
    # ─── 后处理：修正 AI 常见的称谓错误 ───
    
    # dynasty_name 去掉"朝""代"后缀（国号不需要这些字）
    if "dynasty_name" in dynasty_data:
        dn = dynasty_data["dynasty_name"]
        for suffix in ["朝", "代", "国"]:
            if dn.endswith(suffix) and len(dn) > 1:
                dn = dn[:-1]
        dynasty_data["dynasty_name"] = dn
    
    # 对所有王朝文本字段应用通用修正
    for text_field in ["court_status", "economy_status", "military_status", 
                       "culture_status", "dowager_info", "heirs_info"]:
        if text_field in dynasty_data and dynasty_data[text_field]:
            dynasty_data[text_field] = fix_common_terminology(dynasty_data[text_field])
    
    # heirs_info 专项修正（皇室称谓）
    if "heirs_info" in dynasty_data:
        heirs = dynasty_data["heirs_info"]
        heirs = heirs.replace("皇女", "皇子")
        heirs = re.sub(r'长公主', '大皇子', heirs)
        heirs = re.sub(r'次公主', '二皇子', heirs)
        heirs = re.sub(r'三公主', '三皇子', heirs)
        heirs = re.sub(r'皇子\s*[（(]女[）)]', '皇子', heirs)
        heirs = re.sub(r'皇男\s*[（(]男[）)]', '皇男', heirs)
        dynasty_data["heirs_info"] = heirs
        _log.info(f"  📋 皇嗣信息：{heirs}")
    
    # 后宫称谓修正：妃→仪，嫔→使（女尊世界不用带女字旁的字）
    for field in ["heirs_info", "dowager_info", "court_status"]:
        if field in dynasty_data and dynasty_data[field]:
            text = dynasty_data[field]
            text = text.replace("妃嫔", "仪使")
            text = re.sub(r'([贵贤德淑丽惠庄敬端太])妃', r'\1仪', text)
            text = text.replace("妃", "仪")
            text = text.replace("嫔", "使")
            dynasty_data[field] = text
    
    # empress_family 专项修正（皇后是男性，用"嫡男"而非"嫡子"）
    if "empress_family" in dynasty_data:
        ef = dynasty_data["empress_family"]
        ef = ef.replace("嫡子", "嫡男")
        ef = re.sub(r'之子', '之男', ef)
        dynasty_data["empress_family"] = ef
    
    # ═══ P4-B fix#0: 年号避讳校验 ═══
    # 年号用字不得与皇帝名讳（含姓氏）重字
    _emperor_name = dynasty_data.get("emperor_name", "")
    _era_name = dynasty_data.get("era_name", "")
    if _emperor_name and _era_name:
        _emperor_chars = set(_emperor_name)
        _era_chars = set(_era_name)
        _overlap = _emperor_chars & _era_chars
        if _overlap:
            _log.warning(f"  ⚠️ 年号避讳冲突！皇帝「{_emperor_name}」年号「{_era_name}」重字：{'、'.join(_overlap)}")
            # 自动修正：从预设年号池中选择一个不冲突的
            _era_pool = [
                "天和", "建安", "永昌", "太平", "嘉定", "绍兴", "开元", "贞观",
                "泰始", "元丰", "咸宁", "乾德", "淳化", "至和", "熙宁", "崇宁",
                "大观", "宣和", "靖康", "绍熙", "庆元", "嘉泰", "端平", "淳祐",
                "咸淳", "延祐", "至正", "洪武", "永乐", "宣德", "弘治", "隆庆",
            ]
            _new_era = None
            for _candidate_era in _era_pool:
                _c_chars = set(_candidate_era)
                if not (_c_chars & _emperor_chars):
                    _new_era = _candidate_era
                    break
            if _new_era:
                _log.info(f"  🔧 年号自动修正：「{_era_name}」→「{_new_era}」")
                dynasty_data["era_name"] = _new_era
            else:
                # 极端情况：所有预设年号都冲突（几乎不可能），用随机两字
                import random as _rnd0
                _safe_chars = [c for c in "天地玄黄宇宙洪荒永泰平安康宁嘉祥瑞福" if c not in _emperor_chars]
                if len(_safe_chars) >= 2:
                    _new_era = _rnd0.choice(_safe_chars) + _rnd0.choice(_safe_chars)
                    _log.info(f"  🔧 年号随机生成：「{_era_name}」→「{_new_era}」")
                    dynasty_data["era_name"] = _new_era
    
    # emperor_ability_score 校验（确保为0-100整数）
    eas = dynasty_data.get("emperor_ability_score", 0)
    try:
        eas = int(eas)
    except (TypeError, ValueError):
        eas = 75  # 默认中上水平
    dynasty_data["emperor_ability_score"] = max(0, min(100, eas))
    
    # P5-A fix3: 年号纪年 vs 皇帝年龄一致性校验（方案B兜底）
    _era_year = dynasty_data.get("era_year", 1)
    _emperor_age = dynasty_data.get("emperor_age", 30)
    if isinstance(_era_year, str):
        try: _era_year = int(_era_year)
        except: _era_year = 1
    if isinstance(_emperor_age, str):
        try: _emperor_age = int(_emperor_age)
        except: _emperor_age = 30
    if _era_year > _emperor_age:
        # 皇帝不可能在出生前登基——修正 era_year
        old_era = _era_year
        _era_year = max(1, _emperor_age)  # 最早出生年即登基
        dynasty_data["era_year"] = _era_year
        _log.info(f"  🔧 年号纪年修正：{old_era}→{_era_year}（皇帝{_emperor_age}岁，不可能在出生前登基）")
    coronation_age = _emperor_age - _era_year
    if coronation_age < 14:
        _log.info(f"  👶 幼帝登基：皇帝{coronation_age}岁即位，在位{_era_year}年")
    
    db.init_dynasty(dynasty_data)
    
    # ─── 后处理：修正 national_events / family_events 叙事文本 ───
    protag_age = protag_data.get("age", 16)
    
    def _fix_narrative_text(text: str) -> str:
        """对叙事文本应用通用修正 + 女性主角专项修正"""
        text = fix_common_terminology(text)
        # 女性主角专项：及笄→弱冠
        text = text.replace("及笄之年", "弱冠之年")
        text = text.replace("及笄", "弱冠")
        # 年龄准确性：弱冠特指20岁，如主角不是20岁则替换
        if protag_age != 20 and "弱冠" in text:
            if protag_age == 16:
                text = text.replace("弱冠之年", "二八之年")
                text = text.replace("年方弱冠", "年方二八")
                text = text.replace("今已弱冠", "年方十六")
            else:
                age_str = f"十{['零','一','二','三','四','五','六','七','八','九'][protag_age % 10]}" if 10 < protag_age < 20 else str(protag_age)
                text = text.replace("弱冠之年", f"年方{age_str}")
                text = text.replace("年方弱冠", f"年方{age_str}")
                text = text.replace("今已弱冠", f"年方{age_str}")
                text = re.sub(r'弱冠(?!之)', f'{age_str}岁', text)
        # 母父对女儿称"妻君"→"我儿"
        text = re.sub(r'(母父|母亲|父亲)(.{0,30}(?:道|说|言|曰|叮嘱|催促|劝).{0,60}?)妻君',
                      lambda m: m.group(0).replace('妻君', '我儿'), text)
        return text
    
    for evt in init_data.get("national_events", []):
        if evt.get("description"):
            evt["description"] = _fix_narrative_text(evt["description"])
        if evt.get("title"):
            evt["title"] = fix_common_terminology(evt["title"])
    
    for evt in init_data.get("family_events", []):
        if evt.get("description"):
            evt["description"] = _fix_narrative_text(evt["description"])
        if evt.get("title"):
            evt["title"] = fix_common_terminology(evt["title"])
        if evt.get("consequences"):
            evt["consequences"] = fix_common_terminology(evt["consequences"])
    
    
    # ─── 后处理：修正 generation_chars 格式 ───
    household_data = init_data.get("household", {})
    gen_chars = household_data.get("generation_chars", "")
    if gen_chars:
        # 标准化格式：确保以"第一代为"开头
        if "第一代" not in gen_chars and gen_chars:
            # 旧格式如 "继字辈为当代，下一代用承字辈" → 新格式
            gen_chars = re.sub(
                r'(\w)字辈为当代[，,]\s*下一代用(\w)字辈',
                r"第一代为'\1'字辈，下一代为'\2'字辈",
                gen_chars
            )
            household_data["generation_chars"] = gen_chars
    
    # ─── 后处理：修正 spouse_candidates（夫郎候选人是男性） ───
    for candidate in init_data.get("spouse_candidates", []):
        if "origin" in candidate:
            origin = candidate["origin"]
            origin = re.sub(r'之子', '之男', origin)
            origin = origin.replace("嫡子", "嫡男")
            candidate["origin"] = origin
    
    # 写入游戏元数据
    from engine.database import GameMeta
    # era_year: AI 生成的开局年号纪年（如16=景和十六年），默认1（元年）
    era_year = dynasty_data.get("era_year", 1)
    try:
        era_year = max(1, int(float(str(era_year))))
    except (ValueError, TypeError):
        era_year = 1
    # initial_season: AI 生成的开局季节，默认"春"
    initial_season = init_data.get("initial_season", "春")
    if initial_season not in ("春", "夏", "秋", "冬"):
        # 尝试从 family_events 第一条推断季节
        family_evts = init_data.get("family_events", [])
        narr = family_evts[0].get("description", "") if family_evts else ""
        for s in ("春", "夏", "秋", "冬"):
            if s in narr[:30]:  # 只检查叙事开头
                initial_season = s
                break
        else:
            initial_season = "春"
        _log.warning(f"  ⚠️ initial_season 无效，已修正为：{initial_season}")
    meta = GameMeta(
        current_turn=1,
        current_season=initial_season,
        current_year=era_year,
        era_name=dynasty_data.get("era_name", "天和"),
        dynasty_name=dynasty_data.get("dynasty_name", "云"),
    )
    db.init_game_meta(meta)
    
    # 写入主角（补全必要字段）
    protag_data["generation"] = 1
    protag_data["sex"] = "女"
    protag_data["career_path"] = protag_data.get("career_path", "白手起家")
    protag_data["career_rank"] = protag_data.get("career_rank", "待定")
    # 确保数值字段是 int/float
    for num_field in ["age", "appearance", "intelligence", "leadership", "martial", 
                      "worldliness", "health", "silver", "reputation", "power"]:
        if num_field in protag_data:
            try:
                protag_data[num_field] = int(float(str(protag_data[num_field])))
            except (ValueError, TypeError):
                pass  # 保留默认值
    # P2-1.1: 解析并设置出身等级
    protag_origin = protag_data.get("origin", "")
    protag_data["origin_level"] = resolve_origin_level(protag_origin)
    
    # P4-1.1: 确保属性描述字段存在（AI 可能遗漏）
    _ensure_attr_descs(protag_data)
    
    # P5-A fix5: 对 init 属性描述应用称谓修正（"商贾之女"→"商贾之子"等）
    for desc_field in ("appearance_desc", "intelligence_desc", "leadership_desc",
                       "martial_desc", "worldliness_desc", "reputation_desc", "power_desc"):
        if desc_field in protag_data and protag_data[desc_field]:
            protag_data[desc_field] = fix_common_terminology(protag_data[desc_field])
    
    # P4-4: 初始化武力基准值（用于武力-健康联动）
    martial_val = protag_data.get("martial", 50)
    protag_data["martial_base"] = martial_val
    
    db.init_protagonist(protag_data)
    
    # 写入后宅
    household_data = init_data.get("household", {})
    # P5-A fix7a: 对家族总体评价应用称谓修正
    if household_data.get("family_summary"):
        household_data["family_summary"] = fix_common_terminology(household_data["family_summary"])
    db.init_household(household_data)
    
    # 写入奴仆（带性别校验 + R8-fix#5b: 月钱出身上限）
    # 防止AI无视指导价生成过高月钱
    _SERVANT_COST_CAP = {"农家": 1.5, "寒门": 2.5, "商户": 3.5}
    protag_name = protag_data.get("name", "主角")
    for servant_data in init_data.get("servants", []):
        try:
            validate_servant_role(servant_data.get("sex", ""), servant_data.get("role", ""))
            # R8-fix#5b: 按出身cap月钱
            cost = float(servant_data.get("monthly_cost", 1.0))
            cap = _SERVANT_COST_CAP.get(origin, 5.0)
            if cost > cap:
                _log.info(f"  ℹ️ 奴仆{servant_data.get('name','')}月钱{cost}→{cap}（{origin}上限）")
                servant_data["monthly_cost"] = cap
            # P4-A fix4: 初始化时设置归属为当前家主
            if not servant_data.get("master_name"):
                servant_data["master_name"] = protag_name
            db.add_servant(servant_data)
        except RuleViolation as e:
            _log.warning(f"  ⚠️ 奴仆校验失败：{e}，跳过")
    
    # P5-A fix4: 按出身创建初始产业（祖产/铺面/田地）
    _ORIGIN_PROPERTIES = {
        "商户": {"type": "商铺", "name": "祖传铺面", "monthly_income": 8, "notes": "母父留下的铺面，经营尚可"},
        "农家": {"type": "田产", "name": "薄田数亩", "monthly_income": 4, "notes": "祖上留下的几亩薄田，年景好时尚有余粮"},
        "寒门": {"type": "祖产", "name": "微薄祖产", "monthly_income": 3, "notes": "仅余一处旧宅，偶有零星租金和散活进项"},
    }
    origin = protag_data.get("origin", "寒门")
    origin_prop = _ORIGIN_PROPERTIES.get(origin, _ORIGIN_PROPERTIES["寒门"])
    prop_data = {**origin_prop, "status": "正常", "acquired_turn": 0}
    db.add_property(prop_data)
    _log.info(f"  📋 初始产业：{origin_prop['name']}（月入{origin_prop['monthly_income']}两）")
    
    # P5-A fix4: 计算并存储初始月度收支
    from engine.turn_processor import sync_expense_items
    init_income = origin_prop["monthly_income"]  # 初始仅有祖产收入
    
    # fix#5: 填充expense_items表，使第1回合月度收支明细不为空
    sync_expense_items(db)
    
    # R8-fix#1: 从expense_items表汇总实际月支出（含产业运营等sync自动添加的项目）
    all_items = db.get_expense_items()
    init_expense = round(sum(item.amount for item in all_items), 1)
    db.update_protagonist(monthly_income=init_income, monthly_expense=init_expense)
    net = init_income - init_expense
    net_str = f"盈余{net:.1f}" if net >= 0 else f"亏损{abs(net):.1f}"
    _log.info(f"  📋 初始收支：月入{init_income:.1f}两 | 月出{init_expense:.1f}两 | {net_str}两")
    
    # 保存初始选项
    initial_options = init_data.get("initial_options", [])
    # 添加夫郎候选人作为选项 & 持久化到 spouse_candidates 表
    candidates = init_data.get("spouse_candidates", [])
    # fix#10: 原条件 `"娶" in title` 过于宽泛——"议亲娶夫"这种泛化标题也会误中，
    # 导致候选人子选项被跳过。改为检查是否已有子选项（label 含"-"或 is_sub_option=True），
    # 只有 AI 已生成具体候选人子选项时才跳过。
    _has_existing_sub_options = any(
        opt.get("is_sub_option") or "-" in str(opt.get("label", ""))
        for opt in initial_options
    )
    if candidates and not _has_existing_sub_options:
        _log.info(f"  📋 候选人{len(candidates)}人，正在生成子选项…")
        # fix#4: 找到"接受议亲"类父选项（排除"拒绝议亲"等否定选项）
        _MARRIAGE_POS_KW = ["议亲", "择夫", "提亲", "成亲", "娶夫", "婚", "亲事", 
                            "说亲", "定亲", "应亲", "说媒", "做媒", "托媒",
                            "择婿", "成家", "纳夫", "选夫", "招夫", "娶亲", "良配", "配偶"]
        _MARRIAGE_NEG_KW = ["拒绝", "婉拒", "暂不", "不理", "推辞", "回绝", "不议", "不娶"]
        
        parent_idx = None
        parent_label = None
        best_score = -1
        
        for idx, opt in enumerate(initial_options):
            title = opt.get("title", "") + opt.get("description", "")
            
            # 计算匹配分数
            pos_match = sum(1 for kw in _MARRIAGE_POS_KW if kw in title)
            if pos_match == 0:
                continue  # 完全无婚姻关键词，跳过
            
            neg_match = any(kw in title for kw in _MARRIAGE_NEG_KW)
            if neg_match:
                continue  # 含否定词的选项（如"拒绝议亲"）直接排除
            
            # 正面匹配越多分越高
            score = pos_match
            if score > best_score:
                best_score = score
                parent_idx = idx
                parent_label = opt.get("label", chr(65 + idx))
        
        # 如果所有含婚姻关键词的选项都是否定的，回退到第一个含关键词的选项
        if parent_idx is None:
            for idx, opt in enumerate(initial_options):
                title = opt.get("title", "") + opt.get("description", "")
                if any(kw in title for kw in _MARRIAGE_POS_KW):
                    parent_idx = idx
                    parent_label = opt.get("label", chr(65 + idx))
                    break
        
        # fix#4 代码兜底：如果议亲父选项的描述中写死了某个候选人名字，自动泛化
        if parent_idx is not None:
            parent_opt = initial_options[parent_idx]
            parent_desc = parent_opt.get("description", "")
            candidate_names = [c.get("name", "") for c in candidates if c.get("name")]
            mentioned_name = None
            for cname in candidate_names:
                if cname in parent_desc:
                    mentioned_name = cname
                    break
            if mentioned_name:
                # AI写死了一个人的名字，替换为泛化描述
                import re as _re4
                # 广泛匹配：包含候选人名字的从句（如"，与木匠之子张秀林定亲"）
                new_desc = _re4.sub(
                    rf'[，,]\s*(?:与|迎娶|纳)?[^，。,]*{_re4.escape(mentioned_name)}[^，。,]*',
                    '，从几位人选中择一良配',
                    parent_desc
                )
                if new_desc == parent_desc:
                    # 回退：直接替换名字
                    new_desc = parent_desc.replace(mentioned_name, "合适人选")
                parent_opt["description"] = new_desc
                _log.info(f"  🔧 fix#4: 议亲选项描述已泛化（移除写死的候选人名「{mentioned_name}」）")
        
        # 构建候选人子选项
        candidate_options = []
        for i, c in enumerate(candidates):
            # fix#2: 规范化候选人属性，确保health等字段有值
            if not c.get("health") or c.get("health") == "?":
                import random as _rand
                c["health"] = _rand.randint(75, 90)
            if not c.get("appearance"):
                c["appearance"] = 50
            if not c.get("ability"):
                c["ability"] = 50
            
            # R10-fix#6: 候选人年龄下限校验
            cand_age = c.get("age", 0)
            if cand_age and cand_age < 14:
                _log.warning(f"  ⚠️ R10-fix#6: 候选人{c.get('name', '?')}年龄{cand_age}岁过小（<14），自动修正为15岁")
                c["age"] = 15
            elif cand_age == 14:
                _log.info(f"  ℹ️ R10-fix#6: 候选人{c.get('name', '?')}年龄14岁，未及笄，婚姻回合将生成叙事提示")
            
            # 确定位份（开局通常是正夫，但由程序根据后宅状态决定）
            intended_rank = db.determine_intended_rank()
            
            # 写入 spouse_candidates 表（持久化）
            candidate_data = {
                "name": c.get("name", ""),
                "age": c.get("age", 0),
                "origin": c.get("origin", ""),
                "ability": c.get("ability", 50),
                "personality": c.get("personality", ""),
                "appearance": c.get("appearance", 50),
                "health": c.get("health", 80),
                "family_brief": c.get("family_brief", ""),
                "source": c.get("source", ""),  # fix#4v2: 引荐渠道
                "talent": c.get("talent", ""),
                "bride_price": c.get("bride_price", 0),
                "dowry": c.get("dowry", ""),
                "dowry_value": c.get("dowry_value", 0),
                "alliance_pro": c.get("alliance_pro", ""),
                "alliance_con": c.get("alliance_con", ""),
                "intended_rank": intended_rank,
                "candidate_type": "initial",
                "generated_turn": 1,
            }
            candidate_id = db.add_spouse_candidate(candidate_data)
            
            # 子选项编号：如父选项是A，则子选项为A-1, A-2, A-3
            if parent_label:
                sub_label = f"{parent_label}-{i + 1}"
            else:
                # 无明确父选项，用独立字母编号
                sub_label = chr(65 + len(initial_options) + i)
            
            # fix#4v2: 来源故事显示在标题中，描述更紧凑
            source = c.get("source", "")
            title_text = f"迎娶{c['name']}为{intended_rank}"
            if source:
                title_text += f"——{source}"
            
            # fix#3: 构建丰富的候选人信息卡片（fix#4: 含婚宴费用预览）
            p_origin_lvl = resolve_origin_level(protag_data.get("origin", "寒门"))
            p_silver = protag_data.get("silver", 0)
            desc = _build_candidate_description(c, intended_rank,
                                                protagonist_origin_level=p_origin_lvl,
                                                protagonist_silver=p_silver)
            
            # fix#3: 更有意义的风险/收益提示
            alliance_con = c.get("alliance_con", "")
            alliance_pro = c.get("alliance_pro", "")
            risk_text = alliance_con if alliance_con else "婚姻是终身大事"
            reward_text = alliance_pro if alliance_pro else f"外貌{c.get('appearance', '?')}，能力{c.get('ability', '?')}"
            
            candidate_options.append({
                "label": sub_label,
                "title": title_text,
                "description": desc,
                "risk": risk_text,
                "reward": reward_text,
                "category": "照顾家庭",
                "is_sub_option": True,
                "parent_label": parent_label or "",
            })
        
        # 插入位置：紧跟在父选项之后
        if parent_idx is not None:
            insert_pos = parent_idx + 1
            for j, co in enumerate(candidate_options):
                initial_options.insert(insert_pos + j, co)
        else:
            # 无父选项，追加到末尾
            initial_options.extend(candidate_options)
    elif candidates and _has_existing_sub_options:
        _log.info(f"  ℹ️ AI已生成子选项，跳过候选人子选项注入（候选人{len(candidates)}人）")
    elif not candidates:
        _log.info(f"  ℹ️ 无候选人数据，跳过子选项生成")
    
    _log.info(f"  📋 最终选项数：{len(initial_options)}个（含子选项）")
    db.save_turn_options(1, initial_options)
    
    # P5-A fix8: 存储初始选项引导语
    init_options_context = init_data.get("options_context", "")
    if init_options_context and isinstance(init_options_context, str):
        init_options_context = fix_common_terminology(init_options_context.strip())
        db.update_options_context(init_options_context)
    
    # ─── 记录所有初始事件到事件日志（确保后续回合叙事AI可以检索到） ───
    family_evts = init_data.get("family_events", [])
    if family_evts:
        # 第一条作为"游戏开始"系统事件
        first_evt = family_evts[0]
        opening_desc = first_evt.get("description", "游戏开始。")
        opening_consequences = first_evt.get("consequences", "")
        db.insert_event("system", "游戏开始", opening_desc,
                        consequences=opening_consequences)
        # 后续事件逐条记录为 family 类型
        for evt in family_evts[1:]:
            title = evt.get("title", "开局事件")
            desc = evt.get("description", "")
            consequences = evt.get("consequences", "")
            full_desc = desc
            if consequences:
                full_desc += f"（后续影响：{consequences}）"
            db.insert_event("family", title, full_desc,
                            consequences=consequences)
    else:
        db.insert_event("system", "游戏开始", "游戏开始。")

    # 记录初始国家大事
    for evt in init_data.get("national_events", []):
        title = evt.get("title", "")
        desc = evt.get("description", "")
        if title or desc:
            db.insert_event("national", title, desc)

    # ─── 为有明确后续影响的 init 事件自动创建剧情线 ───
    for evt in family_evts[1:]:  # 跳过第一条（开场叙事，非独立事件线）
        consequences = evt.get("consequences", "")
        title = evt.get("title", "")
        if consequences and title:
            db.add_plotline({
                "title": title,
                "description": f"{evt.get('description', '')} → {consequences}",
                "started_turn": 1,
                "status": "active",
                "priority": 5,
                "involved_characters": "[]",
                "notes": "由开局事件自动生成"
            })
            _log.info(f"  📋 自动创建剧情线：【{title}】")
    
    # ─── P5: 从 init 叙事中注册新 NPC（如有） ───
    # 替代旧的 _generate_starter_npcs()：NPC 从叙事中自然走出
    init_narrative = {"new_npcs": init_data.get("new_npcs", [])}
    init_npcs = _register_narrative_npcs(db, init_narrative)
    if init_npcs:
        _log.info(f"  🆕 从开局叙事中注册了 {len(init_npcs)} 个初始 NPC")
    else:
        _log.info(f"  ℹ️ 开局无初始 NPC——主角从白纸一张开始探索世界")
    
    # Phase 3: 注册第一代主角到族谱
    try:
        from engine.succession import register_protagonist_to_tree
        register_protagonist_to_tree(db)
        _log.info("  🏯 族谱已建立")
    except Exception as e:
        _log.warning(f"  ⚠️ 族谱初始化异常（不影响游戏）：{e}")
    
    _log.info("✅ 游戏世界生成完成！")
    _total_elapsed = time.time() - _init_start
    _log.info(f"  ⏱️ init_world 总耗时：{_total_elapsed:.1f}s（API {_api_elapsed:.1f}s + 数据处理 {_total_elapsed - _api_elapsed:.1f}s）")
    
    return init_data


def _handle_birth(db: GameDB, api: DeepSeekClient, birth_event: dict, narrative: dict):
    """
    处理生育事件
    
    P0 遗传规则实现：
    - 3.2: 外貌遗传基于生父 appearance（非 ability）
    - 3.1: 生父博学(ability>=70)则子女初始智慧≥30
    - 3.4: 子女属性综合主角（母）和生父两方
    """
    import random
    
    father_name = birth_event.get("father_name", "")
    father_id = birth_event.get("father_id", 0)
    is_legitimate = birth_event.get("is_legitimate", False)
    
    # 性别随机（女性概率略高，女尊社会更看重女儿）
    sex = random.choice(["女", "女", "女", "男", "男"])
    
    # 获取母父双方属性
    protagonist = db.get_protagonist()
    spouses = db.get_spouses()
    father = next((s for s in spouses if s.id == father_id), None)
    
    # ─── 母亲（主角）属性 ───
    m_appearance = getattr(protagonist, 'appearance', 50) if protagonist else 50
    m_intelligence = getattr(protagonist, 'intelligence', 50) if protagonist else 50
    m_leadership = getattr(protagonist, 'leadership', 50) if protagonist else 50
    m_martial = getattr(protagonist, 'martial_base', getattr(protagonist, 'martial', 50)) if protagonist else 50
    # P4-4: 使用 martial_base（未受健康惩罚的真实武力）进行遗传
    if m_martial < 0:
        m_martial = getattr(protagonist, 'martial', 50) if protagonist else 50
    m_worldliness = getattr(protagonist, 'worldliness', 30) if protagonist else 30
    
    # ─── 生父属性 ───
    f_appearance = father.appearance if father else 50       # P0-3.2: 使用 appearance 而非 ability
    f_ability = father.ability if father else 50
    f_health = father.health if father else 80
    
    # ═══ P0-3.4: 综合遗传公式 ═══
    # 基础公式：母父加权平均(各40%) + 随机变异(20%)
    # 母亲权重略高于生父（女尊社会，母系遗传更强）
    
    def inherit_attr(mother_val: int, father_val: int, 
                     rand_min: int = -15, rand_max: int = 15,
                     floor: int = 10, ceil: int = 90) -> int:
        """综合遗传计算：母45% + 父35% + 随机20%"""
        base = mother_val * 0.45 + father_val * 0.35
        random_factor = random.randint(rand_min, rand_max)
        result = int(base + random_factor)
        return clamp(result, floor, ceil)
    
    # P0-3.2: 外貌遗传——基于双方 appearance
    child_appearance = inherit_attr(m_appearance, f_appearance, rand_min=-10, rand_max=10)
    
    # P0-3.1 + P0-3.4: 智慧遗传
    child_intelligence = inherit_attr(m_intelligence, f_ability, rand_min=-10, rand_max=15, floor=15)
    # P0-3.1: 生父博学(ability>=70)则子女智慧≥30
    if f_ability >= 70:
        child_intelligence = max(30, child_intelligence)
    
    # P0-3.4: 领导力遗传（偏母系，女尊社会）
    child_leadership = inherit_attr(m_leadership, f_ability * 0.5, rand_min=-10, rand_max=10, floor=5)
    
    # P0-3.4: 武力遗传（偏母系）
    child_martial = inherit_attr(m_martial, 30, rand_min=-10, rand_max=10, floor=5)
    
    # P0-3.4: 世故遗传（基础值低，主要靠后天）
    child_worldliness = inherit_attr(m_worldliness * 0.3, f_ability * 0.2, 
                                      rand_min=5, rand_max=20, floor=5, ceil=40)
    
    # 健康值：受生父健康影响
    child_health = inherit_attr(85, f_health, rand_min=-5, rand_max=5, floor=60, ceil=100)
    
    # ═══ P3-3.3: 秉性/性格遗传 ═══
    child_trait = _inherit_trait(protagonist, father)
    
    child_data = {
        "name": f"待取名",  # 等待玩家命名
        "sex": sex,
        "age": 0,
        "father_id": father_id,
        "father_name": father_name,
        "is_legitimate": is_legitimate,
        "health": child_health,
        "appearance": clamp(child_appearance),
        "intelligence": clamp(child_intelligence),
        "leadership": clamp(child_leadership),
        "martial": clamp(child_martial),
        "worldliness": clamp(child_worldliness),
        "trait": child_trait,                          # P3-3.3: 秉性
        "birth_turn": db.get_current_turn(),
    }
    
    # ═══ P2-3.7: 命名偏旁规则辅助信息 ═══
    # 查询同父已有子女的名字，提取第三个字的偏旁信息供AI取名参考
    naming_hints = _build_naming_hints(db, father_id, father_name)
    
    # ═══ P1-3.5: 抚养权判定 ═══
    raised_by_id = father_id
    raised_by_type = "birth_father"
    raised_by_name = father_name
    
    if father:
        can_raise = SPOUSE_CAN_RAISE.get(father.rank, True)
        if not can_raise:
            # 生父等级为偏房/陪房/通房，需转交抚养
            # 优先级：1.正夫 2.高等级夫侍 3.主角父亲（如在世）
            custody_found = False
            
            # 按等级从高到低查找可抚养的夫侍
            all_spouses_by_rank = sorted(spouses, key=lambda s: s.rank_level)
            for candidate_raiser in all_spouses_by_rank:
                if candidate_raiser.id == father_id:
                    continue  # 跳过生父本人
                if not candidate_raiser.is_alive:
                    continue
                if SPOUSE_CAN_RAISE.get(candidate_raiser.rank, False):
                    raised_by_id = candidate_raiser.id
                    raised_by_type = "spouse"
                    raised_by_name = candidate_raiser.name
                    custody_found = True
                    break
            
            # 如果没有合适的夫侍，检查主角父亲是否在世
            if not custody_found and protagonist:
                if getattr(protagonist, 'father_alive', False):
                    raised_by_id = 0  # 主角父亲不在 spouses 表中，用特殊标记
                    raised_by_type = "grandfather"
                    raised_by_name = getattr(protagonist, 'father_name', '主角之父')
                    custody_found = True
            
            if not custody_found:
                # 兜底：仍由生父抚养（虽不合规则，但总要有人养）
                raised_by_id = father_id
                raised_by_type = "birth_father"
                raised_by_name = father_name
    
    child_data["raised_by_id"] = raised_by_id
    child_data["raised_by_type"] = raised_by_type
    
    child_id = db.add_child(child_data)
    
    # Phase 3: 新生儿注册到族谱
    try:
        from engine.succession import register_child_to_tree
        register_child_to_tree(db, child_id)
    except Exception as e:
        _log.warning(f"  ⚠️ 族谱注册异常（不影响游戏）：{e}")
    
    # 更新父亲怀孕状态
    if father_id:
        db.update_spouse(father_id, is_pregnant=False, pregnancy_months=0)
    
    # ═══ P1-4.2/4.3: 自动生成兄弟姐妹关系 ═══
    existing_children = db.get_children(alive=True)
    child_name_placeholder = f"待取名_{child_id}"  # 临时用于关系表（命名后更新）
    
    for sibling in existing_children:
        if sibling.id == child_id:
            continue
        sibling_name = sibling.name if sibling.name != "待取名" else f"待取名_{sibling.id}"
        
        if sibling.father_id == father_id:
            # P1-4.2: 同父子女关系好
            affinity = random.randint(60, 85)
            relation_type = "同父姊妹" if sex == "女" and sibling.sex == "女" else \
                           "同父兄弟" if sex == "男" and sibling.sex == "男" else "同父姊弟"
        else:
            # P1-4.3: 异父子女关系中性
            affinity = random.randint(30, 55)
            relation_type = "异父姊妹" if sex == "女" and sibling.sex == "女" else \
                           "异父兄弟" if sex == "男" and sibling.sex == "男" else "异父姊弟"
        
        db.add_relationship(child_name_placeholder, sibling_name, relation_type, affinity)
    
    # P1-3.5: 如果抚养人不是生父，建立养父子女关系
    if raised_by_type != "birth_father" and raised_by_type != "grandfather":
        db.add_relationship(child_name_placeholder, raised_by_name, "养父子女", random.randint(50, 65))
    
    # 生成遗传说明（用于叙事上下文）
    inherit_notes = []
    if f_ability >= 70:
        inherit_notes.append(f"生父{father_name}博学多才，此子智慧天赋出众(智慧{child_intelligence})")
    if child_appearance >= 75:
        inherit_notes.append("天生丽质" if sex == "男" else "资质出众")
    # P3-3.3: 秉性说明
    if child_trait:
        inherit_notes.append(f"秉性：{child_trait}")
    
    # P1-3.5: 抚养权说明
    custody_note = ""
    if raised_by_type == "spouse":
        custody_note = f"因生父{father_name}位份低微，由{raised_by_name}代为抚养。"
    elif raised_by_type == "grandfather":
        custody_note = f"因生父{father_name}位份低微，由主角之父{raised_by_name}代为抚养。"
    
    inherit_desc = "，".join(inherit_notes) if inherit_notes else ""
    
    # P2-3.7: 命名偏旁规则说明
    naming_note = ""
    if naming_hints:
        naming_note = f" 【取名参考】{naming_hints}"
    
    db.insert_event("family", "新生儿降生",
                     f"{father_name}诞下{'一子' if sex == '女' else '一男'}，"
                     f"{'嫡出' if is_legitimate else '庶出'}，母{'子' if sex == '女' else '男'}平安。"
                     f"{inherit_desc}{custody_note}{naming_note}")


# ═══════════════════════════════════════════
# fix#3: 夫郎候选人信息卡片构建
# ═══════════════════════════════════════════

def _build_candidate_description(c: dict, intended_rank: str = "正夫",
                                  protagonist_origin_level: int = 0,
                                  protagonist_silver: float = 0) -> str:
    """构建丰富的候选人信息卡片描述，用于选项子项展示。
    
    R8-fix#4: 含三档婚宴费用预览。
    
    格式示例：
      周惠宁，15岁，乡绅之男出身。知书达理，略腼腆。
      特长：擅长诗词书法，能协助处理文书
      外貌70 | 能力58 | 健康85
      母家：母亲为本地乡绅
      聘礼约15两 | 陪嫁：书籍百余卷（估值8两）
      💰 婚宴费用：简办6两 / 正常15两 / 隆重30两（建议：正常）
      ✦ 联姻优势：母家通文墨，可引荐学官
      ⚠ 联姻劣势：家境清贫，经济上无力帮衬
    """
    lines = []
    
    # 第一行：基本信息
    name = c.get("name", "?")
    age = c.get("age", "?")
    origin = c.get("origin", "?")
    personality = c.get("personality", "")
    line1 = f"{name}，{age}岁，{origin}出身。{personality}"
    lines.append(line1)
    
    # 第二行：特长（如有）
    talent = c.get("talent", "")
    if talent:
        lines.append(f"特长：{talent}")
    
    # 第三行：三维属性
    appearance = c.get("appearance", "?")
    ability = c.get("ability", "?")
    health = c.get("health", "?")
    lines.append(f"外貌{appearance} | 能力{ability} | 健康{health}")
    
    # 第四行：母家
    family_brief = c.get("family_brief", "不详")
    lines.append(f"母家：{family_brief}")
    
    # 第五行：聘礼与陪嫁
    bride_price = c.get("bride_price", 0)
    dowry = c.get("dowry", "")
    dowry_value = c.get("dowry_value", 0)
    econ_parts = []
    if bride_price:
        econ_parts.append(f"聘礼约{bride_price}两")
    if dowry:
        dowry_text = f"陪嫁：{dowry}"
        if dowry_value:
            dowry_text += f"（估值{dowry_value}两）"
        econ_parts.append(dowry_text)
    if econ_parts:
        lines.append(" | ".join(econ_parts))
    
    # R8-fix#4: 婚宴三档费用预览（R9-fix#13: 与 _calculate_marriage_costs 公式对齐）
    if protagonist_origin_level > 0:
        cfg = _load_wedding_config()

        # R9-fix#13: 婚宴基准仅取主角出身（与实际扣款 L1184 一致）
        # 旧代码用 max(protagonist, spouse) 导致预估偏差
        base_cost_table = cfg.get("wedding_base_cost", {})
        base_cost = get_with_warn(
            base_cost_table, str(protagonist_origin_level), 25, "wedding.base_cost"
        )
        rank_mult_table = cfg.get("rank_multiplier", {})
        rank_mult = get_with_warn(
            rank_mult_table, intended_rank, 1.0, "wedding.rank_multiplier"
        )
        tier_mult_table = cfg.get("tier_multiplier", {"简办": 0.4, "正常": 1.0, "隆重": 2.0})
        
        cost_simple = round(base_cost * rank_mult * tier_mult_table.get("简办", 0.4))
        cost_normal = round(base_cost * rank_mult * tier_mult_table.get("正常", 1.0))
        cost_grand = round(base_cost * rank_mult * tier_mult_table.get("隆重", 2.0))
        
        # R9-fix#13: 聘礼 fallback 与实际扣款 L1173-1177 一致
        display_bp = bride_price
        if not display_bp:
            spouse_origin = c.get("origin", "")
            sp_lvl = resolve_origin_level(spouse_origin) if spouse_origin else protagonist_origin_level
            bp_table = cfg.get("bride_price_estimate", {})
            if sp_lvl > 0:
                display_bp = get_with_warn(bp_table, str(sp_lvl), 10, "wedding.bride_price")
            else:
                display_bp = 10

        suggested = suggest_wedding_tier(protagonist_silver, cost_normal)
        total_simple = display_bp + cost_simple
        total_normal = display_bp + cost_normal
        total_grand = display_bp + cost_grand
        lines.append(f"💰 总费用：简办~{total_simple}两 / 正常~{total_normal}两 / 隆重~{total_grand}两（建议：{suggested}）")
    
    # 第六行：联姻优势
    alliance_pro = c.get("alliance_pro", "")
    if alliance_pro:
        lines.append(f"✦ 联姻优势：{alliance_pro}")
    
    # 第七行：联姻劣势
    alliance_con = c.get("alliance_con", "")
    if alliance_con:
        lines.append(f"⚠ 联姻劣势：{alliance_con}")
    
    return "\n".join(lines)


def clamp(value, min_val=0, max_val=100):
    return max(min_val, min(max_val, value))


# ═══════════════════════════════════════════
# P3-3.3: 子女秉性/性格遗传
# ═══════════════════════════════════════════

# 秉性词库：按正面/中性/负面分类
_TRAIT_POOL = {
    "正面": ["聪慧", "坚韧", "仁厚", "果敢", "沉稳", "机敏", "勤勉", "正直", "豁达", "温良"],
    "中性": ["谨慎", "倔强", "内敛", "好胜", "敏感", "固执", "寡言", "多思", "率真", "执着"],
    "负面": ["懦弱", "浮躁", "猜忌", "骄纵", "冷淡", "偏激", "怠惰", "虚荣", "急躁", "阴郁"],
}

# 母亲秉性 → 子女可能遗传的倾向
_TRAIT_INHERIT_MAP = {
    "坚韧": ["坚韧", "果敢", "倔强", "执着"],
    "谨慎": ["谨慎", "沉稳", "多思", "内敛"],
    "仁厚": ["仁厚", "温良", "豁达", "敏感"],
    "果敢": ["果敢", "好胜", "坚韧", "急躁"],
    "聪慧": ["聪慧", "机敏", "多思", "好胜"],
    "沉稳": ["沉稳", "谨慎", "内敛", "寡言"],
    "机敏": ["机敏", "聪慧", "率真", "浮躁"],
    "勤勉": ["勤勉", "执着", "正直", "倔强"],
    "正直": ["正直", "果敢", "勤勉", "固执"],
    "豁达": ["豁达", "仁厚", "率真", "温良"],
}

# 生父性格关键词 → 对子女秉性的影响
_FATHER_PERSONALITY_INFLUENCE = {
    "温": ["温良", "仁厚", "内敛"],
    "贤": ["勤勉", "沉稳", "谨慎"],
    "柔": ["温良", "敏感", "内敛"],
    "刚": ["果敢", "倔强", "坚韧"],
    "烈": ["好胜", "果敢", "急躁"],
    "精": ["机敏", "聪慧", "多思"],
    "慧": ["聪慧", "机敏", "多思"],
    "静": ["沉稳", "内敛", "寡言"],
    "傲": ["好胜", "骄纵", "执着"],
    "忍": ["谨慎", "沉稳", "坚韧"],
}


def _inherit_trait(protagonist, father) -> str:
    """
    P3-3.3: 根据母父属性遗传子女秉性。
    
    规则：
    1. 60% 概率从母亲秉性(trait_1/trait_2)的关联词库中选取
    2. 25% 概率受生父性格(personality)影响
    3. 15% 概率完全随机
    
    返回一个秉性词，如"聪慧"、"坚韧"等。
    """
    import random as _rand
    
    candidates = []
    
    # 从母亲秉性推导候选
    mother_traits = []
    if protagonist:
        for t in [getattr(protagonist, 'trait_1', ''), getattr(protagonist, 'trait_2', '')]:
            if t:
                mother_traits.append(t)
                # 查映射表获取关联秉性
                if t in _TRAIT_INHERIT_MAP:
                    candidates.extend(_TRAIT_INHERIT_MAP[t])
    
    # 从生父性格推导候选
    father_candidates = []
    if father:
        personality = getattr(father, 'personality', '') or ''
        for kw, traits in _FATHER_PERSONALITY_INFLUENCE.items():
            if kw in personality:
                father_candidates.extend(traits)
    
    roll = _rand.random()
    
    if roll < 0.60 and candidates:
        # 母系遗传
        return _rand.choice(candidates)
    elif roll < 0.85 and father_candidates:
        # 父系影响
        return _rand.choice(father_candidates)
    else:
        # 完全随机（正面60%、中性30%、负面10%）
        pool_roll = _rand.random()
        if pool_roll < 0.60:
            return _rand.choice(_TRAIT_POOL["正面"])
        elif pool_roll < 0.90:
            return _rand.choice(_TRAIT_POOL["中性"])
        else:
            return _rand.choice(_TRAIT_POOL["负面"])


# ═══════════════════════════════════════════
# P2-3.7: 命名偏旁规则辅助
# ═══════════════════════════════════════════

# CJK 偏旁部首映射表（常见汉字 → 偏旁）
# 用于检测同父子女名字第三个字的偏旁是否一致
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

def _get_char_radical_group(char: str) -> str:
    """查找汉字所属的偏旁分组，返回分组名（如"王（玉）旁"）或空字符串"""
    for group_name, chars in _RADICAL_GROUPS.items():
        if char in chars:
            return group_name
    return ""


def _build_naming_hints(db, father_id: int, father_name: str) -> str:
    """
    P2-3.7: 构建取名提示信息
    
    规则：同一辈中生父相同的子男名字的第三个字偏旁部首一致。
    
    查询同父已命名子女，提取第三个字的偏旁信息。
    如果存在已命名的兄弟姐妹，提示AI保持偏旁一致。
    """
    existing_children = db.get_children(alive=False)  # 包括已故（命名规则应考虑所有子女）
    same_father_names = []
    
    for child in existing_children:
        if child.father_id == father_id and child.name and child.name != "待取名" and not child.name.startswith("待取名_"):
            same_father_names.append(child.name)
    
    if not same_father_names:
        # 无已命名的同父子女，无偏旁约束
        household = db.get_household()
        gen_chars = household.generation_chars if household else ""
        if gen_chars:
            return f"字辈规则：{gen_chars}。此为{father_name}第一个子女，第三个字偏旁自由选择。"
        return ""
    
    # 提取第三个字的偏旁
    third_chars = []
    for name in same_father_names:
        if len(name) >= 3:
            third_char = name[2]
            radical = _get_char_radical_group(third_char)
            third_chars.append((name, third_char, radical))
    
    if not third_chars:
        return ""
    
    # 找到已有的偏旁分组
    existing_radicals = [r for _, _, r in third_chars if r]
    if existing_radicals:
        target_radical = existing_radicals[0]  # 取第一个作为标准
        example_names = "、".join(n for n, _, _ in third_chars)
        example_chars = "、".join(c for _, c, _ in third_chars)
        
        # 提供同偏旁候选字
        candidate_chars = _RADICAL_GROUPS.get(target_radical, "")
        used_chars = {c for _, c, _ in third_chars}
        available = [c for c in candidate_chars if c not in used_chars][:10]
        available_str = "、".join(available) if available else "（请自行选择同偏旁字）"
        
        return (f"同父已有子女：{example_names}，第三字为「{example_chars}」"
                f"（{target_radical}），新子女第三字须用同偏旁。"
                f"可选：{available_str}")
    else:
        # 已有子女但无法识别偏旁
        example_names = "、".join(n for n, _, _ in third_chars)
        example_chars = "、".join(c for _, c, _ in third_chars)
        return f"同父已有子女：{example_names}，第三字为「{example_chars}」，新子女第三字偏旁部首须与之一致。"