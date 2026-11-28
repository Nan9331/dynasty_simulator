"""
王朝事件生成器 — P3-C 核心模块

在较长的时间跨度内，以概率驱动王朝级大事件：
  - 皇帝老化与驾崩
  - 皇位更替 + 年号更改
  - 战争 / 外敌入侵
  - 天灾（旱灾 / 水灾 / 疫病）
  - 变法 / 新政
  - 党争 / 宫廷政变
  - 科举变革
  - 经济波动

设计原则：
  1. 事件由程序概率触发，AI 只负责生成叙事细节
  2. 皇帝有完整生命周期（老化 → 驾崩 → 新帝继位）
  3. 冷却机制防止事件过于密集
  4. 事件结果直接影响 dynasty 表数据
  5. 对主角的影响通过 narrative prompt 注入
"""

import random
import json
from dataclasses import dataclass, field, asdict
from typing import Optional


# ═══════════════════════════════════════════
# 数据类
# ═══════════════════════════════════════════

@dataclass
class DynastyEvent:
    """一条王朝事件记录"""
    event_type: str = ""           # emperor_death/war/disaster/reform/faction/economy/exam_reform
    title: str = ""                # 事件标题
    description: str = ""          # 事件描述（程序生成的骨架，AI可丰富）
    severity: str = "moderate"     # minor/moderate/major/catastrophic
    effects: dict = field(default_factory=dict)  # 对 dynasty 表的具体变更
    protagonist_impact: str = ""   # 对主角的影响提示（注入 narrative prompt）
    turn: int = 0                  # 触发回合
    year: int = 0                  # 触发年份
    season: str = ""               # 触发季节
    resolved: bool = False         # 是否已解决
    resolution_turn: int = 0       # 解决回合


# ═══════════════════════════════════════════
# 常量与概率配置
# ═══════════════════════════════════════════

# 皇帝姓名候选（用于新帝生成）
_EMPEROR_SURNAMES = [
    "萧", "赵", "陈", "卫", "沈", "谢", "林", "王", "李", "周",
    "楚", "顾", "苏", "韩", "慕容", "独孤", "上官", "裴", "秦", "杨"
]

# 年号候选（两字组合）
_ERA_NAME_PARTS_1 = [
    "永", "承", "泰", "景", "开", "天", "宣", "建", "嘉", "元",
    "瑞", "昭", "明", "光", "至", "定", "正", "绍", "启", "洪"
]
_ERA_NAME_PARTS_2 = [
    "安", "平", "宁", "和", "定", "明", "德", "庆", "禧", "化",
    "兴", "熙", "靖", "佑", "武", "文", "治", "祥", "福", "泽"
]

# 皇帝能力评价模板
_EMPEROR_ABILITY_TEMPLATES = [
    "雄才大略，知人善任", "文武兼备，锐意进取", "精明干练，善于平衡朝局",
    "宽仁爱民，恩威并施", "刚毅果断，铁腕治国", "聪慧过人，有中兴之志",
    "守成之主，循规蹈矩", "年幼懵懂，有待成长", "优柔寡断，缺乏主见",
    "好大喜功，穷兵黩武", "志大才疏，好用谗佞", "勤勉务实，不尚浮华"
]

_EMPEROR_PERSONALITY_TEMPLATES = [
    "外宽内严，深不可测", "性情刚烈，不容忤逆", "温文尔雅，善纳谏言",
    "多疑寡信，喜弄权术", "胸怀宽广，从谏如流", "沉默寡言，城府极深",
    "豪爽直率，恩怨分明", "阴鸷冷峻，杀伐果断", "仁厚宽和，优柔有余",
    "傲慢自负，目中无人"
]

# 灾害类型
_DISASTER_TYPES = {
    "春": ["蝗灾", "春瘟", "倒春寒冻灾"],
    "夏": ["大水", "旱灾", "疫病"],
    "秋": ["秋旱", "蝗灾", "瘟疫"],
    "冬": ["雪灾", "冻灾", "瘟疫"],
}

_DISASTER_REGIONS = [
    "江南", "北方", "西北", "东南", "中原", "岭南", "关中", "蜀中", "齐鲁", "荆楚"
]

# 战争类型
_WAR_TYPES = [
    {"type": "border_conflict", "title": "边境冲突", "severity": "moderate"},
    {"type": "barbarian_invasion", "title": "外族入侵", "severity": "major"},
    {"type": "rebellion", "title": "地方叛乱", "severity": "major"},
    {"type": "border_skirmish", "title": "边关小规模摩擦", "severity": "minor"},
    {"type": "pirate_raid", "title": "海寇犯境", "severity": "moderate"},
    {"type": "tribal_uprising", "title": "部族起事", "severity": "moderate"},
]

# 变法/新政类型
_REFORM_TYPES = [
    {"title": "税制改革", "area": "economy", "desc": "朝廷推行新税法，调整田赋商税。"},
    {"title": "军制改革", "area": "military", "desc": "整顿军务，裁撤冗兵，充实边防。"},
    {"title": "科举变制", "area": "culture", "desc": "科举取士之法有所更张，增减科目。"},
    {"title": "吏治整顿", "area": "court", "desc": "皇帝下诏整饬吏治，严查贪腐。"},
    {"title": "开边通商", "area": "economy", "desc": "开放边市，鼓励通商，活跃贸易。"},
    {"title": "重文抑武", "area": "culture", "desc": "朝廷偏重文治，削减武官权柄。"},
    {"title": "重武轻文", "area": "military", "desc": "朝廷扩军备武，拨重金充实军资。"},
]

# 党争类型
_FACTION_TYPES = [
    {"title": "新旧党争", "desc": "新进官员与守旧派系争夺朝堂话语权。"},
    {"title": "外戚干政", "desc": "皇后母家势力日盛，与朝臣产生摩擦。"},
    {"title": "宦官弄权", "desc": "内侍省权势膨胀，干预朝政。"},  # 男性宦官在女尊世界=女性内侍
    {"title": "后宫纷争", "desc": "后宫诸君争宠，波及前朝。"},
    {"title": "宗室夺权", "desc": "皇室旁支觊觎大位，暗中结党。"},
    {"title": "地方割据", "desc": "地方权贵势大，与朝廷离心离德。"},
]

# 经济波动类型
_ECONOMY_EVENTS = [
    {"title": "商路繁荣", "direction": "positive", "desc": "贸易兴旺，商税大增。"},
    {"title": "银荒", "direction": "negative", "desc": "白银外流，钱贵物贱，民生困顿。"},
    {"title": "丰年", "direction": "positive", "desc": "风调雨顺，五谷丰登。"},
    {"title": "盐铁专卖变革", "direction": "neutral", "desc": "朝廷调整盐铁专营政策。"},
    {"title": "土地兼并加剧", "direction": "negative", "desc": "豪强兼并田亩，流民渐多。"},
]

# 状态评价词库
_COURT_STATUS = {
    "good": ["朝堂清明，政令通畅", "百官各司其职，朝堂安定", "贤臣辅政，朝纲振作"],
    "neutral": ["朝堂平稳，暗流涌动", "新旧势力交替之际", "朝堂格局尚在调整"],
    "bad": ["党争激烈，朝堂动荡", "朝纲不振，百官懈怠", "权臣当道，政出多门"],
}
_ECONOMY_STATUS = {
    "good": ["国库充盈，百业兴旺", "商路繁荣，民生富足", "物阜民丰，百废俱兴"],
    "neutral": ["经济平稳，温饱有余", "南方商路繁荣，北方略显萧条", "经济尚可，偶有波折"],
    "bad": ["国库空虚，赋税沉重", "灾后凋敝，百业萧条", "银荒蔓延，民生困顿"],
}
_MILITARY_STATUS = {
    "good": ["边境安定，兵精粮足", "武备精良，四海靖安", "军威赫赫，外族不敢犯"],
    "neutral": ["边境偶有摩擦，总体安定", "军力尚可，需居安思危", "边防布置妥当，偶有小患"],
    "bad": ["边患频仍，军费浩大", "战事胶着，将士疲弊", "军心不稳，亟待整顿"],
}
_CULTURE_STATUS = {
    "good": ["文风鼎盛，人才辈出", "学术昌明，诗书满路", "教化广布，礼乐兴盛"],
    "neutral": ["文风尚可，学术平稳", "人才虽不乏，尚非极盛", "科举取士如常，文运平平"],
    "bad": ["文风凋敝，士子消沉", "学术禁锢，言路不畅", "教化废弛，风俗浇薄"],
}


# ═══════════════════════════════════════════
# 冷却时间配置（回合数）
# ═══════════════════════════════════════════

EVENT_COOLDOWNS = {
    "emperor_death": 20,      # 皇帝驾崩后至少20回合（5年）不再驾崩
    "war": 8,                 # 战争后至少8回合（2年）冷却
    "disaster": 4,            # 天灾后至少4回合（1年）冷却
    "reform": 12,             # 变法后至少12回合（3年）冷却
    "faction": 8,             # 党争后至少8回合冷却
    "economy": 6,             # 经济事件后至少6回合冷却
}


# ═══════════════════════════════════════════
# 王朝事件生成器
# ═══════════════════════════════════════════

class DynastyEventGenerator:
    """
    王朝事件的概率触发与状态更新引擎。
    
    每回合调用 `process_dynasty_tick()` 完成：
      1. 皇帝/皇后老化
      2. 概率掷骰决定是否触发事件
      3. 生成事件骨架
      4. 写入数据库
    """

    def __init__(self):
        self._cooldown_tracker: dict[str, int] = {}  # event_type → last_triggered_turn
        self._event_history: list[DynastyEvent] = []

    # ─────────────────────────────────────────
    # 公开接口
    # ─────────────────────────────────────────

    def process_dynasty_tick(self, db, current_turn: int, current_season: str,
                              current_year: int, is_new_year: bool) -> list[DynastyEvent]:
        """
        每回合调用一次，处理王朝状态演进。
        
        Returns:
            本回合触发的王朝事件列表（可能为空）
        """
        dynasty = db.get_dynasty()
        events: list[DynastyEvent] = []

        # ① 皇帝/皇后老化（每年一次 = 每4回合，在冬→春跨年时）
        if is_new_year:
            aging_event = self._age_royals(db, dynasty, current_turn, current_year, current_season)
            if aging_event:
                events.append(aging_event)
                # 如果皇帝驾崩，立即处理继位
                if aging_event.event_type == "emperor_death":
                    succession_event = self._handle_emperor_succession(
                        db, dynasty, current_turn, current_year, current_season
                    )
                    if succession_event:
                        events.append(succession_event)
                    # 驾崩后跳过其他事件掷骰
                    self._record_events(db, events, current_turn, current_year, current_season)
                    return events

        # ② 皇帝健康自然衰减（每回合，不只是跨年）
        health_event = self._decay_emperor_health(db, dynasty, current_turn, current_year, current_season)
        if health_event:
            events.append(health_event)
            if health_event.event_type == "emperor_death":
                succession_event = self._handle_emperor_succession(
                    db, dynasty, current_turn, current_year, current_season
                )
                if succession_event:
                    events.append(succession_event)
                self._record_events(db, events, current_turn, current_year, current_season)
                return events

        # ③ 概率掷骰：各类王朝事件
        # 每回合最多触发1个额外事件（避免信息过载）
        event_roll = self._roll_events(db, dynasty, current_turn, current_season, current_year)
        if event_roll:
            events.append(event_roll)

        # ④ 记录事件
        if events:
            self._record_events(db, events, current_turn, current_year, current_season)

        return events

    def get_event_history(self) -> list[DynastyEvent]:
        """获取本次会话的王朝事件历史"""
        return list(self._event_history)

    def load_cooldowns_from_db(self, db):
        """从数据库加载冷却计时器（用于存档恢复）"""
        try:
            rows = db.conn.execute(
                "SELECT event_type, MAX(turn) as last_turn FROM dynasty_events GROUP BY event_type"
            ).fetchall()
            for row in rows:
                self._cooldown_tracker[row["event_type"]] = row["last_turn"]
        except Exception:
            pass  # 表可能不存在（旧存档）

    def is_on_cooldown(self, event_type: str, current_turn: int) -> bool:
        """检查某类事件是否在冷却中"""
        last_turn = self._cooldown_tracker.get(event_type, 0)
        cooldown = EVENT_COOLDOWNS.get(event_type, 0)
        return (current_turn - last_turn) < cooldown

    # ─────────────────────────────────────────
    # 皇帝生命周期
    # ─────────────────────────────────────────

    def _age_royals(self, db, dynasty, current_turn: int, current_year: int,
                     current_season: str) -> Optional[DynastyEvent]:
        """
        跨年时检查皇帝是否因年老驾崩。
        
        ⚠ 注意：年龄+1 和健康衰减已在 database.age_all_characters() 中统一处理，
        本函数**不再重复更新年龄和健康**，仅做驾崩判定。
        （P4A-fix7: 修复皇帝/皇后每年双重+1的bug）
        """
        # 读取已由 age_all_characters() 更新后的最新年龄
        fresh_dynasty = db.get_dynasty()
        current_emperor_age = fresh_dynasty.emperor_age

        # 检查皇帝是否因年老而驾崩（极高龄直接判定）
        if current_emperor_age >= 80 and fresh_dynasty.emperor_health < 20:
            return self._create_emperor_death_event(
                fresh_dynasty, current_turn, current_year, current_season,
                cause="年迈体衰，寿终正寝"
            )

        return None

    def _decay_emperor_health(self, db, dynasty, current_turn: int, current_year: int,
                                current_season: str) -> Optional[DynastyEvent]:
        """
        每回合（季度）自然衰减皇帝健康。
        衰减速率取决于年龄。
        
        fix#12: 重新平衡衰减速率，避免皇帝健康下降过快。
        设计目标（从健康85起算的预期存活年数）：
          75+: ~7年 | 70-74: ~11年 | 60-69: ~21年 | 50-59: ~42年
        """
        age = dynasty.emperor_age
        health = dynasty.emperor_health

        if health <= 0:
            # 已经死了，不再衰减
            return None

        # fix#12: 基础衰减（每季度），更细致的年龄分档 + 更温和的衰减
        if age >= 75:
            decay = random.randint(2, 4)      # 极高龄：avg 3/季 ≈ 12/年
        elif age >= 70:
            decay = random.randint(1, 3)      # 高龄：avg 2/季 ≈ 8/年
        elif age >= 60:
            decay = random.randint(0, 2)      # 年迈：avg 1/季 ≈ 4/年
        elif age >= 50:
            # 中年：约半数季度衰减1点
            decay = random.choice([0, 0, 1])  # avg 0.33/季 ≈ 1.3/年
        elif age >= 40:
            # 壮年：偶尔衰减
            decay = random.choice([0, 0, 0, 0, 1])  # avg 0.2/季 ≈ 0.8/年
        else:
            decay = 0  # 年轻皇帝不自然衰减

        # 有小概率突发急病（非年龄相关）
        if random.random() < 0.005:
            decay += random.randint(5, 15)

        if decay > 0:
            new_health = max(0, health - decay)
            db.update_dynasty(emperor_health=new_health)

            # 检查是否驾崩
            if new_health <= 0:
                cause = "积劳成疾，龙驭上宾" if age < 50 else "年迈体衰，驾崩于寝殿"
                return self._create_emperor_death_event(
                    dynasty, current_turn, current_year, current_season, cause=cause
                )

            # 健康警告（低于30时提示）
            if new_health < 30 and health >= 30:
                return DynastyEvent(
                    event_type="emperor_ill",
                    title="圣躬不豫",
                    description=f"皇帝{dynasty.emperor_name}近来龙体欠安，朝臣忧心忡忡。",
                    severity="moderate",
                    effects={},
                    protagonist_impact="皇帝抱恙，朝堂气氛微妙，百官各怀心思。",
                    turn=current_turn,
                    year=current_year,
                    season=current_season,
                )

        return None

    def _create_emperor_death_event(self, dynasty, current_turn, current_year,
                                     current_season, cause: str) -> DynastyEvent:
        """创建皇帝驾崩事件"""
        self._cooldown_tracker["emperor_death"] = current_turn
        return DynastyEvent(
            event_type="emperor_death",
            title=f"帝崩·{dynasty.emperor_name}驾崩",
            description=(
                f"皇帝{dynasty.emperor_name}于{current_season}月{cause}，"
                f"享年{dynasty.emperor_age}岁。举国哀悼，朝野震动。"
            ),
            severity="catastrophic",
            effects={"emperor_health": 0},
            protagonist_impact=(
                f"皇帝驾崩，天下缟素。朝堂格局即将大变，"
                f"对主角的仕途和家族前途可能产生深远影响。"
            ),
            turn=current_turn,
            year=current_year,
            season=current_season,
        )

    def _handle_emperor_succession(self, db, dynasty, current_turn: int,
                                     current_year: int,
                                     current_season: str) -> Optional[DynastyEvent]:
        """
        处理皇位更替。
        生成新皇帝、新年号，更新 dynasty 表。
        """
        old_emperor = dynasty.emperor_name
        old_empress = dynasty.empress_name

        # 从 heirs_info 中推断继位者（简化处理：生成新皇帝）
        new_emperor = self._generate_new_emperor(dynasty)
        new_era = self._generate_era_name(db)
        new_empress = self._generate_new_empress(new_emperor)

        # 旧皇后 → 太后
        old_dowager = dynasty.dowager_info or ""
        new_dowager_parts = []
        # 保留旧的太皇太后信息（如果有的话）
        if old_dowager:
            for part in old_dowager.split("；"):
                part = part.strip()
                if "太皇太后" in part:
                    # 太皇太后大概率已薨
                    if "已逝" not in part and "已故" not in part and "已薨" not in part:
                        new_dowager_parts.append(part.replace("太皇太后", "太皇太后") + "（已薨）")
                # 旧太后 → 太皇太后（如果还活着的话）
                elif "太后" in part:
                    if "已逝" not in part and "已故" not in part and "已薨" not in part:
                        new_dowager_parts.append(part.replace("太后", "太皇太后"))
                    else:
                        new_dowager_parts.append(part)

        # 旧皇后 → 太后
        if old_empress and old_empress != "无":
            new_dowager_parts.append(
                f"太后：{old_empress}，{dynasty.empress_age}岁"
            )

        new_dowager = "；".join(new_dowager_parts) if new_dowager_parts else "太后：无"

        # 新皇嗣信息
        new_heirs = self._generate_heirs_info(new_emperor)

        # 更新数据库
        dynasty_updates = {
            "emperor_name": new_emperor["name"],
            "emperor_age": new_emperor["age"],
            "emperor_ability": new_emperor["ability"],
            "emperor_personality": new_emperor["personality"],
            "emperor_health": new_emperor["health"],
            "empress_name": new_empress["name"],
            "empress_age": new_empress["age"],
            "empress_ability": new_empress.get("ability", 50),
            "empress_personality": new_empress["personality"],
            "empress_health": new_empress["health"],
            "empress_family": new_empress.get("family", ""),
            "dowager_info": new_dowager,
            "heirs_info": new_heirs,
        }

        # 朝堂可能因换帝而动荡
        dynasty_updates["court_status"] = random.choice([
            "新帝初立，朝堂百废待兴",
            "新帝登基，百官观望",
            "帝位更迭，朝堂格局重新洗牌",
            "新帝雷厉风行，朝堂气象一新",
        ])

        db.update_dynasty(**dynasty_updates)

        # 更新年号
        meta = db.get_game_meta()
        db.conn.execute(
            "UPDATE game_meta SET era_name=? WHERE id=1", (new_era,)
        )
        db.conn.commit()

        # 生成继位事件
        relation_to_old = random.choice([
            f"先帝{old_emperor}之长女",
            f"先帝{old_emperor}之皇子",
            f"先帝{old_emperor}所立太女",
            f"宗室近支，先帝遗诏所立",
        ])

        return DynastyEvent(
            event_type="emperor_succession",
            title=f"新帝·{new_emperor['name']}登基",
            description=(
                f"{relation_to_old}{new_emperor['name']}继承大统，"
                f"年号改元「{new_era}」。{new_emperor['name']}"
                f"年方{new_emperor['age']}，{new_emperor['ability']}。"
                f"册{new_empress['name']}为皇后。"
            ),
            severity="catastrophic",
            effects=dynasty_updates,
            protagonist_impact=(
                f"新帝登基，年号改元「{new_era}」。朝堂格局即将大变，"
                f"主角需审时度势，在新朝中找到自己的位置。"
            ),
            turn=current_turn,
            year=current_year,
            season=current_season,
        )

    # ─────────────────────────────────────────
    # 随机事件掷骰
    # ─────────────────────────────────────────

    def _roll_events(self, db, dynasty, current_turn: int,
                      current_season: str, current_year: int) -> Optional[DynastyEvent]:
        """
        每回合掷骰决定是否触发一个王朝事件。
        按优先级依次检查各类事件。
        
        Returns:
            触发的事件，或 None
        """
        # 前3回合不触发事件（让游戏稳定开局）
        if current_turn <= 3:
            return None

        # 按优先级排列候选事件
        candidates = []

        # ① 战争
        if not self.is_on_cooldown("war", current_turn):
            war_prob = self._calc_war_probability(dynasty, current_season)
            if random.random() < war_prob:
                candidates.append(self._generate_war_event(
                    dynasty, current_turn, current_year, current_season
                ))

        # ② 天灾
        if not self.is_on_cooldown("disaster", current_turn):
            disaster_prob = self._calc_disaster_probability(dynasty, current_season)
            if random.random() < disaster_prob:
                candidates.append(self._generate_disaster_event(
                    dynasty, current_turn, current_year, current_season
                ))

        # ③ 变法/新政
        if not self.is_on_cooldown("reform", current_turn):
            reform_prob = self._calc_reform_probability(dynasty, current_turn)
            if random.random() < reform_prob:
                candidates.append(self._generate_reform_event(
                    dynasty, current_turn, current_year, current_season
                ))

        # ④ 党争
        if not self.is_on_cooldown("faction", current_turn):
            faction_prob = self._calc_faction_probability(dynasty)
            if random.random() < faction_prob:
                candidates.append(self._generate_faction_event(
                    dynasty, current_turn, current_year, current_season
                ))

        # ⑤ 经济波动
        if not self.is_on_cooldown("economy", current_turn):
            economy_prob = 0.04  # 4%基础概率
            if random.random() < economy_prob:
                candidates.append(self._generate_economy_event(
                    dynasty, current_turn, current_year, current_season
                ))

        # 从候选中随机选一个（如果有多个同时触发）
        if candidates:
            event = random.choice(candidates)
            # 记录冷却
            base_type = event.event_type.split("_")[0] if "_" in event.event_type else event.event_type
            self._cooldown_tracker[base_type] = current_turn
            return event

        return None

    # ─────────────────────────────────────────
    # 各类事件概率计算
    # ─────────────────────────────────────────

    def _calc_war_probability(self, dynasty, season: str) -> float:
        """战争概率：军情差时更高，春秋用兵季更高"""
        base = 0.03
        # 军情评价
        mil = dynasty.military_status.lower() if dynasty.military_status else ""
        if any(kw in mil for kw in ["频仍", "胶着", "不稳", "入侵", "犯境"]):
            base += 0.03
        elif any(kw in mil for kw in ["安定", "靖安", "精良"]):
            base -= 0.01
        # 用兵季节
        if season in ("春", "秋"):
            base += 0.01
        return max(0.01, min(base, 0.08))

    def _calc_disaster_probability(self, dynasty, season: str) -> float:
        """天灾概率：季节影响"""
        base = 0.04
        if season == "夏":
            base += 0.02  # 夏季水灾多
        elif season == "冬":
            base += 0.01  # 冬季雪灾
        return base

    def _calc_reform_probability(self, dynasty, current_turn: int) -> float:
        """变法概率：新帝即位后更可能变法"""
        base = 0.015
        # 新帝（年轻皇帝更可能变法）
        if dynasty.emperor_age < 35:
            base += 0.01
        # 朝堂动荡更可能催生变法
        court = dynasty.court_status or ""
        if any(kw in court for kw in ["动荡", "百废", "新帝"]):
            base += 0.01
        return base

    def _calc_faction_probability(self, dynasty) -> float:
        """党争概率：朝堂不稳时更高"""
        base = 0.025
        court = dynasty.court_status or ""
        if any(kw in court for kw in ["动荡", "党争", "交替", "观望"]):
            base += 0.02
        if any(kw in court for kw in ["清明", "安定"]):
            base -= 0.01
        return max(0.01, base)

    # ─────────────────────────────────────────
    # 各类事件生成器
    # ─────────────────────────────────────────

    def _generate_war_event(self, dynasty, turn, year, season) -> DynastyEvent:
        """生成战争事件"""
        war = random.choice(_WAR_TYPES)
        region = random.choice(_DISASTER_REGIONS[:5])  # 战争多在北方/边境

        # 影响评估
        effects = {}
        protag_impact = ""
        if war["severity"] == "major":
            effects["military_status"] = random.choice(_MILITARY_STATUS["bad"])
            effects["economy_status"] = random.choice([
                "战事频仍，军费浩大，国库吃紧",
                "战火波及，商路断绝，经济受创"
            ])
            protag_impact = (
                f"{region}方向爆发{war['title']}，朝廷征调兵马钱粮。"
                f"武官路线的主角可能被征召，文官路线的主角需筹措军费。"
                f"全体百姓赋税可能加重。"
            )
        elif war["severity"] == "moderate":
            effects["military_status"] = f"{region}方向发生{war['title']}，边防吃紧"
            protag_impact = (
                f"{region}发生{war['title']}，朝廷关注。"
                f"对主角影响有限，但军事形势的变化可能创造机遇或危机。"
            )
        else:
            effects["military_status"] = f"{region}边关有小规模摩擦，不影响大局"
            protag_impact = f"{region}边关有小规模摩擦，对主角暂无直接影响。"

        return DynastyEvent(
            event_type="war",
            title=f"军情·{region}{war['title']}",
            description=f"{region}方向爆发{war['title']}，朝廷紧急调兵应对。",
            severity=war["severity"],
            effects=effects,
            protagonist_impact=protag_impact,
            turn=turn, year=year, season=season,
        )

    def _generate_disaster_event(self, dynasty, turn, year, season) -> DynastyEvent:
        """生成天灾事件"""
        disaster_list = _DISASTER_TYPES.get(season, ["瘟疫"])
        disaster_type = random.choice(disaster_list)
        region = random.choice(_DISASTER_REGIONS)

        severity = random.choice(["minor", "moderate", "major"])
        effects = {}
        protag_impact = ""

        if severity == "major":
            effects["economy_status"] = f"{region}遭遇严重{disaster_type}，灾后凋敝"
            protag_impact = (
                f"{region}大{disaster_type}，死伤无数，流民遍野。"
                f"朝廷可能征调官员前往赈灾，主角若是文官可能被派遣。"
                f"银两可能因赋税加征而减少。"
            )
        elif severity == "moderate":
            effects["economy_status"] = f"{region}发生{disaster_type}，经济受到一定影响"
            protag_impact = (
                f"{region}发生{disaster_type}，朝廷拨银赈济。"
                f"对主角影响有限，但可能是展现能力的机会。"
            )
        else:
            protag_impact = f"{region}有小范围{disaster_type}，已在控制之中。"

        return DynastyEvent(
            event_type="disaster",
            title=f"天灾·{region}{disaster_type}",
            description=(
                f"{region}遭遇{disaster_type}，"
                f"{'灾情惨重，朝廷急拨银两赈济' if severity != 'minor' else '灾情尚在控制之中'}。"
            ),
            severity=severity,
            effects=effects,
            protagonist_impact=protag_impact,
            turn=turn, year=year, season=season,
        )

    def _generate_reform_event(self, dynasty, turn, year, season) -> DynastyEvent:
        """生成变法/新政事件"""
        reform = random.choice(_REFORM_TYPES)
        effects = {}

        # 根据改革领域设置影响
        area_map = {
            "economy": "economy_status",
            "military": "military_status",
            "court": "court_status",
            "culture": "culture_status",
        }
        status_key = area_map.get(reform["area"], "court_status")

        # 改革有可能成功也可能引发更多问题
        if random.random() < 0.6:
            # 改革有成效
            good_statuses = {
                "economy_status": _ECONOMY_STATUS["good"],
                "military_status": _MILITARY_STATUS["good"],
                "court_status": _COURT_STATUS["good"],
                "culture_status": _CULTURE_STATUS["good"],
            }
            effects[status_key] = random.choice(good_statuses.get(status_key, _COURT_STATUS["neutral"]))
            outcome_desc = "初见成效"
        else:
            # 改革引发动荡
            effects["court_status"] = random.choice(_COURT_STATUS["bad"])
            outcome_desc = "争议颇大，朝堂因此动荡"

        return DynastyEvent(
            event_type="reform",
            title=f"新政·{reform['title']}",
            description=f"皇帝{dynasty.emperor_name}推行{reform['title']}，{reform['desc'].rstrip('。')}，{outcome_desc}。",
            severity="moderate",
            effects=effects,
            protagonist_impact=(
                f"朝廷推行{reform['title']}，{reform['desc'].rstrip('。')}。"
                f"这一变革可能影响主角的仕途发展或家族经营策略。"
            ),
            turn=turn, year=year, season=season,
        )

    def _generate_faction_event(self, dynasty, turn, year, season) -> DynastyEvent:
        """生成党争事件"""
        faction = random.choice(_FACTION_TYPES)

        effects = {
            "court_status": random.choice(_COURT_STATUS["bad"]),
        }

        return DynastyEvent(
            event_type="faction",
            title=f"朝局·{faction['title']}",
            description=f"{faction['desc'].rstrip('。')}，朝堂气氛紧张。",
            severity="moderate",
            effects=effects,
            protagonist_impact=(
                f"朝堂发生{faction['title']}，{faction['desc'].rstrip('。')}。"
                f"主角可能需要选择站队，或明哲保身以避祸。"
            ),
            turn=turn, year=year, season=season,
        )

    def _generate_economy_event(self, dynasty, turn, year, season) -> DynastyEvent:
        """生成经济波动事件"""
        eco = random.choice(_ECONOMY_EVENTS)

        effects = {}
        if eco["direction"] == "positive":
            effects["economy_status"] = random.choice(_ECONOMY_STATUS["good"])
        elif eco["direction"] == "negative":
            effects["economy_status"] = random.choice(_ECONOMY_STATUS["bad"])
        else:
            effects["economy_status"] = random.choice(_ECONOMY_STATUS["neutral"])

        silver_hint = ""
        if eco["direction"] == "positive":
            silver_hint = "商业环境向好，主角若有产业可能收入增加。"
        elif eco["direction"] == "negative":
            silver_hint = "经济萧条，主角的经营收入可能受到影响。"

        return DynastyEvent(
            event_type="economy",
            title=f"经济·{eco['title']}",
            description=f"{eco['desc']}",
            severity="moderate" if eco["direction"] == "negative" else "minor",
            effects=effects,
            protagonist_impact=f"{eco['desc'].rstrip('。')}。{silver_hint}" if silver_hint else eco['desc'],
            turn=turn, year=year, season=season,
        )

    # ─────────────────────────────────────────
    # 新皇帝/皇后生成
    # ─────────────────────────────────────────

    def _generate_new_emperor(self, old_dynasty) -> dict:
        """生成新皇帝的基本信息"""
        # 姓氏继承（同一王朝通常同姓）
        old_name = old_dynasty.emperor_name
        surname = ""
        for s in _EMPEROR_SURNAMES:
            if old_name.startswith(s):
                surname = s
                break
        if not surname:
            surname = old_name[0] if old_name else random.choice(_EMPEROR_SURNAMES)

        # 名字生成（2字名）
        name_chars = "承德宜璟瑜瑾璃曦晗暄祺琰煜铮玥珂瑛璞琬"
        given_name = random.choice(name_chars) + random.choice(name_chars)
        # 避免与旧皇帝重名
        if surname + given_name == old_name:
            given_name = random.choice(name_chars) + random.choice(name_chars)

        # 年龄：可能是壮年继位，也可能是年幼登基
        age_roll = random.random()
        if age_roll < 0.15:
            age = random.randint(8, 15)   # 幼帝
        elif age_roll < 0.6:
            age = random.randint(20, 35)  # 壮年
        elif age_roll < 0.9:
            age = random.randint(35, 50)  # 中年
        else:
            age = random.randint(50, 60)  # 晚年继位

        # 能力和性格
        if age < 16:
            ability = random.choice(["年幼懵懂，有待成长", "聪慧早熟，颇有天资"])
            personality = random.choice(["性情天真", "沉默寡言，似有城府", "温顺乖巧"])
            health = random.randint(80, 95)
        else:
            ability = random.choice(_EMPEROR_ABILITY_TEMPLATES)
            personality = random.choice(_EMPEROR_PERSONALITY_TEMPLATES)
            if age >= 50:
                health = random.randint(45, 70)
            else:
                health = random.randint(65, 90)

        return {
            "name": surname + given_name,
            "age": age,
            "ability": ability,
            "personality": personality,
            "health": health,
        }

    def _generate_new_empress(self, new_emperor: dict) -> dict:
        """生成新皇后"""
        emperor_age = new_emperor["age"]
        
        # 皇后通常比皇帝年幼几岁（男性）
        if emperor_age < 16:
            empress_age = max(12, emperor_age - random.randint(0, 2))
        else:
            empress_age = max(16, emperor_age - random.randint(2, 8))

        surname = random.choice([
            s for s in _EMPEROR_SURNAMES 
            if not new_emperor["name"].startswith(s)
        ] or _EMPEROR_SURNAMES)
        
        name_chars = "安然清远瑞祥明玉文彬书贤"
        given_name = random.choice(name_chars) + random.choice(name_chars)

        personality = random.choice([
            "温良恭谨", "端庄贤淑", "聪慧伶俐", "柔中带刚",
            "贤德大度", "寡言持重", "温柔敦厚"
        ])

        family = random.choice([
            f"{surname}氏书香门第", f"{surname}氏勋贵世家",
            f"{surname}氏望族", f"{surname}氏官宦之家"
        ])

        return {
            "name": surname + given_name,
            "age": empress_age,
            "ability": random.randint(40, 75),
            "personality": personality,
            "health": random.randint(70, 90),
            "family": family,
        }

    def _generate_era_name(self, db) -> str:
        """生成新年号（确保不与当前年号重复）"""
        meta = db.get_game_meta()
        current_era = meta.era_name

        for _ in range(20):
            era = random.choice(_ERA_NAME_PARTS_1) + random.choice(_ERA_NAME_PARTS_2)
            if era != current_era:
                return era
        return "永和"

    def _generate_heirs_info(self, emperor: dict) -> str:
        """生成新皇帝的皇嗣信息"""
        if emperor["age"] < 20:
            return "尚无皇嗣"
        
        num_heirs = random.randint(1, 4)
        heirs = []
        _ordinals = ["长", "次", "三", "四", "五"]
        for i in range(num_heirs):
            ordinal = _ordinals[min(i, len(_ordinals) - 1)]
            sex = random.choice(["女", "女", "女", "男"])  # 女尊世界，女性更受关注
            if sex == "女":
                title = f"皇{ordinal}子"
                age = random.randint(1, min(20, emperor["age"] - 16))
                heirs.append(f"{title}，{age}岁")
            else:
                title = f"皇{ordinal}男"
                age = random.randint(1, min(18, emperor["age"] - 16))
                heirs.append(f"{title}，{age}岁")
        
        return "；".join(heirs) if heirs else "尚无皇嗣"

    # ─────────────────────────────────────────
    # 事件持久化
    # ─────────────────────────────────────────

    def _record_events(self, db, events: list[DynastyEvent], turn: int, year: int, season: str):
        """将事件写入数据库并应用效果"""
        for event in events:
            event.turn = turn
            event.year = year
            event.season = season
            self._event_history.append(event)

            # 写入 dynasty_events 表
            try:
                db.conn.execute(
                    "INSERT INTO dynasty_events "
                    "(turn, year, season, event_type, title, description, severity, "
                    "effects_json, protagonist_impact, resolved) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (turn, year, season, event.event_type, event.title,
                     event.description, event.severity,
                     json.dumps(event.effects, ensure_ascii=False),
                     event.protagonist_impact, event.resolved)
                )
                db.conn.commit()
            except Exception:
                pass  # 表不存在时静默失败

            # 应用效果到 dynasty 表
            if event.effects:
                valid_fields = {
                    "court_status", "economy_status", "military_status", "culture_status",
                    "emperor_name", "emperor_age", "emperor_ability", "emperor_personality",
                    "emperor_health", "empress_name", "empress_age", "empress_ability",
                    "empress_personality", "empress_health", "empress_family",
                    "dowager_info", "heirs_info"
                }
                updates = {k: v for k, v in event.effects.items() if k in valid_fields}
                if updates:
                    db.update_dynasty(**updates)

    # ─────────────────────────────────────────
    # 查询接口
    # ─────────────────────────────────────────

    def get_recent_events(self, db, limit: int = 10) -> list[dict]:
        """获取最近的王朝事件"""
        try:
            rows = db.conn.execute(
                "SELECT * FROM dynasty_events ORDER BY turn DESC, id DESC LIMIT ?",
                (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_events_by_type(self, db, event_type: str) -> list[dict]:
        """按类型获取王朝事件"""
        try:
            rows = db.conn.execute(
                "SELECT * FROM dynasty_events WHERE event_type=? ORDER BY turn DESC",
                (event_type,)
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_emperor_history(self, db) -> list[dict]:
        """获取历代皇帝更替记录"""
        try:
            rows = db.conn.execute(
                "SELECT * FROM dynasty_events WHERE event_type IN ('emperor_death', 'emperor_succession') "
                "ORDER BY turn ASC"
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []


# ═══════════════════════════════════════════
# 便捷函数（供 turn_executor 直接调用）
# ═══════════════════════════════════════════

# 模块级单例
_generator: Optional[DynastyEventGenerator] = None

def get_dynasty_event_generator() -> DynastyEventGenerator:
    """获取王朝事件生成器的全局单例"""
    global _generator
    if _generator is None:
        _generator = DynastyEventGenerator()
    return _generator

def reset_dynasty_event_generator():
    """重置生成器（新游戏时调用）"""
    global _generator
    _generator = None

def process_dynasty_tick(db, current_turn: int, current_season: str,
                          current_year: int, is_new_year: bool) -> list[DynastyEvent]:
    """
    便捷函数：每回合调用，处理王朝状态演进。
    Returns: 本回合触发的王朝事件列表
    """
    gen = get_dynasty_event_generator()
    return gen.process_dynasty_tick(db, current_turn, current_season, current_year, is_new_year)


def build_dynasty_event_context(events: list[DynastyEvent]) -> str:
    """
    将王朝事件转化为上下文文本，注入 narrative prompt。
    
    Returns:
        供 AI 参考的王朝事件描述文本
    """
    if not events:
        return ""

    lines = ["【本季度王朝大事】"]
    for evt in events:
        icon = _get_event_icon(evt.event_type)
        lines.append(f"{icon} {evt.title}：{evt.description}")
        if evt.protagonist_impact:
            lines.append(f"  → 对主角的影响：{evt.protagonist_impact}")

    lines.append("")
    lines.append(
        "请在全国大事件(national_events)中自然地融入上述王朝大事，"
        "并在叙事中体现这些变化对主角日常生活和仕途的影响。"
        "不要生硬复述上述内容，而是用你的文笔将其融入故事。"
    )
    return "\n".join(lines)


def _get_event_icon(event_type: str) -> str:
    """获取事件类型对应的图标"""
    icons = {
        "emperor_death": "⚰️",
        "emperor_succession": "🐉",
        "emperor_ill": "🤒",
        "war": "⚔️",
        "disaster": "🌊",
        "reform": "🔄",
        "faction": "⚖️",
        "economy": "💰",
    }
    return icons.get(event_type, "📢")
