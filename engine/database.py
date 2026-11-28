"""
数据库操作封装 — 所有游戏状态的持久化存储

替代原方案中「靠上下文窗口记住所有状态」的做法。
所有角色、NPC、事件、关系都持久化在 SQLite 中，永不丢失。
"""

import sqlite3
import json
import os
from dataclasses import dataclass, field, asdict
from typing import Optional

from engine.game_data import SPOUSE_RANK_LEVEL, DataContractError


# ═══════════════════════════════════════════
# 数据类定义
# ═══════════════════════════════════════════

@dataclass
class GameMeta:
    current_turn: int = 1
    current_season: str = "春"
    current_year: int = 1
    era_name: str = ""
    dynasty_name: str = ""
    options_context: str = ""  # P5-A fix8: AI 生成的选项引导语

@dataclass
class Dynasty:
    court_status: str = ""
    economy_status: str = ""
    military_status: str = ""
    culture_status: str = ""
    emperor_name: str = ""
    emperor_age: int = 0
    emperor_ability: str = ""
    emperor_ability_score: int = 0
    emperor_personality: str = ""
    emperor_health: int = 85
    empress_name: str = ""
    empress_age: int = 0
    empress_ability: int = 0
    empress_personality: str = ""
    empress_health: int = 0
    empress_family: str = ""
    dowager_info: str = ""
    heirs_info: str = ""
    dowager_status: str = ""  # fix#5: 太后近况（与属性分离）
    heirs_status: str = ""    # fix#5: 皇嗣近况（与属性分离）
    emperor_status: str = ""  # fix#5: 皇帝近况
    empress_status: str = ""  # fix#5: 皇后近况

@dataclass
class Protagonist:
    name: str = ""
    generation: int = 1
    age: int = 16
    sex: str = "女"
    origin: str = ""
    career_path: str = ""
    career_rank: str = "无功名"
    appearance: int = 50
    intelligence: int = 50
    leadership: int = 50
    martial: int = 50
    martial_base: int = -1        # P4-4: 武力基准值（健康联动前的真实武力，-1表示未初始化，等于martial）
    worldliness: int = 50
    health: int = 90
    trait_1: str = ""
    trait_2: str = ""
    appearance_desc: str = ""
    intelligence_desc: str = ""
    leadership_desc: str = ""
    martial_desc: str = ""
    worldliness_desc: str = ""
    reputation: int = 50
    reputation_desc: str = ""
    power: int = 10
    power_desc: str = ""
    silver: float = 150.0
    monthly_income: float = 0
    monthly_expense: float = 0
    is_alive: bool = True
    father_name: str = ""           # P1-3.5: 主角父亲名字（第一代为空或已故）
    father_alive: bool = False      # P1-3.5: 主角父亲是否在世
    father_age: int = 0             # P1-3.5: 主角父亲年龄
    father_health: int = 0          # P1-3.5: 主角父亲健康
    origin_level: int = 0            # P2-1.1: 出身等级（勋贵6→农家1）
    # Phase 3: 代际传承
    death_turn: int = 0              # P3-A: 去世回合（0=在世）
    cause_of_death: str = ""         # P3-A: 死因
    heir_designated_id: int = 0      # P3-A: 指定继承人child_id（0=未指定）
    tree_id: int = 0                 # P3-A: 在family_tree中的ID
    reign_start_turn: int = 1        # P3-A: 就任家主的回合

@dataclass
class Spouse:
    id: int = 0
    name: str = ""
    age: int = 0
    rank: str = ""
    rank_level: int = 1
    origin: str = ""
    ability: int = 50
    ability_desc: str = ""            # P2-2.1: 能力评价文字（如"持家勤勉，男红精湛"）
    appearance: int = 50          # P0-3.2: 外貌值（从候选人继承，用于子女遗传）
    personality: str = ""
    health: int = 80
    affection: int = 75
    blackening: int = 0
    family_info: str = ""
    family_career: str = ""       # P1-2.3: 母家仕途/营生（如"周母为本地商户老板"）
    family_wealth: str = ""       # P1-2.4: 母家经济状况（殷实/小康/拮据）
    origin_level: int = 0         # P2-1.1: 出身等级（勋贵6→农家1）
    is_alive: bool = True
    is_pregnant: bool = False
    pregnancy_months: int = 0
    joined_turn: int = 1
    notes: str = ""
    last_visited_turn: int = 0       # P5-6: 上次被宠幸/陪伴的回合
    favor_status: str = "平常"       # P5-6: 受宠状态（受宠/平常/冷落）

@dataclass
class SpouseCandidate:
    """夫郎候选人 — 独立于 turn_options 的结构化存储"""
    id: int = 0
    name: str = ""
    age: int = 0
    origin: str = ""
    ability: int = 50
    personality: str = ""
    appearance: int = 50
    health: int = 80
    family_brief: str = ""
    source: str = ""                  # fix#4v2: 引荐渠道/来源（如"张婶引荐"、"集市偶遇"）
    talent: str = ""                  # fix#3: 特长技能（如"擅长烹饪和针线"、"略通药理"）
    bride_price: int = 0              # fix#3: 聘礼花费预估（银两）
    dowry: str = ""                   # fix#3: 陪嫁内容描述（如"薄田2亩，银10两"）
    dowry_value: int = 0              # fix#3: 陪嫁估值（银两）
    alliance_pro: str = ""            # fix#3: 联姻优势（如"母家为县学教谕，可助仕途"）
    alliance_con: str = ""            # fix#3: 联姻劣势（如"家境贫寒，无力帮衬"）
    intended_rank: str = "正夫"       # 预定位份（数据驱动，非硬编码）
    candidate_type: str = "initial"   # 候选人来源：initial=开局, mid_game=中途纳夫, npc_proposal=NPC提亲
    generated_turn: int = 1           # 哪个回合生成的
    is_selected: bool = False         # 是否已被选中
    selected_turn: int = 0            # 第几回合被选中（0=未选中）
    spouse_id: int = 0                # 写入 spouses 表后的 ID（0=未入库）
    notes: str = ""


@dataclass
class SpouseFamilyMember:
    """夫郎母家家族成员 — 结构化存储（P1-2.2）"""
    id: int = 0
    spouse_id: int = 0             # 关联的 spouses 表 ID
    name: str = ""                 # 成员姓名
    relation: str = ""             # 与夫郎的关系（如"母亲"、"嫡姊"、"庶弟"）
    sex: str = ""                  # 性别
    role: str = ""                 # 身份/职业（如"县学教谕"、"商户老板"）
    status: str = "在世"           # 状态：在世/已故/不详
    age: int = 0                   # 年龄（0=不详）
    notes: str = ""                # 备注


@dataclass
class Child:
    id: int = 0
    name: str = ""
    sex: str = ""
    age: int = 0
    father_id: int = 0
    father_name: str = ""
    is_legitimate: bool = True
    health: int = 95
    appearance: int = 50
    intelligence: int = 50
    leadership: int = 50
    martial: int = 50
    worldliness: int = 50
    trait: str = ""               # P3-3.3: 秉性/性格（遗传自母父）
    heir_rank: int = 0
    current_status: str = ""
    is_alive: bool = True
    is_married: bool = False
    spouse_info: str = ""
    birth_turn: int = 0
    raised_by_id: int = 0         # P1-3.5: 实际抚养人ID（0=生父自行抚养）
    raised_by_type: str = "birth_father"  # P1-3.5: 抚养人类型：'birth_father'/'spouse'/'grandfather'
    # Phase 3: 成长与传承
    career_path: str = ""         # P3-A: 发展路线（女性子女成年后）
    career_rank: str = ""         # P3-A: 当前功名/官职
    reputation: int = 0           # P3-A: 名声
    power: int = 0                # P3-A: 权势
    worldliness: int = 50         # P3-A: 世故（出生时遗传，成长中变化）
    trait_2: str = ""             # P3-A: 第二秉性
    silver: float = 0             # P3-A: 个人银两
    is_heir: bool = False         # P3-A: 是否被指定为继承人
    tree_id: int = 0              # P3-A: 在family_tree中的ID
    education_type: str = ""      # P3-A: 教育类型（私塾/习武/无/经商学徒）
    growth_stage: str = ""        # P3-A: 成长阶段（幼年/童年/少年/成年）
    naming_candidates: str = ""   # P0-A: 取名候选（JSON数组）

@dataclass
class NPC:
    id: int = 0
    name: str = ""
    sex: str = ""
    age: int = 0
    role: str = ""
    position: str = ""
    relation_to_protagonist: str = ""
    affinity: int = 50
    personality: str = ""
    ability: str = ""
    health: int = 80
    family_info: str = ""
    is_alive: bool = True
    first_met_turn: int = 0
    last_active_turn: int = 0
    life_events: str = "[]"
    notes: str = ""

@dataclass
class Servant:
    id: int = 0
    name: str = ""
    sex: str = ""
    role: str = ""
    age: int = 0
    master_name: str = ""
    ability: str = ""
    personality: str = ""
    loyalty: int = 60
    health: int = 80
    is_alive: bool = True
    monthly_cost: float = 1.0
    appearance: int = 50        # 外貌（0-100）
    discretion: int = 50        # 慎密（0-100）：越高越口风紧、不易被收买
    notes: str = ""

@dataclass
class Property:
    id: int = 0
    type: str = ""
    name: str = ""
    location: str = ""
    monthly_income: float = 0
    status: str = "正常"
    acquired_turn: int = 0
    notes: str = ""

@dataclass
class ExpenseItem:
    """经济系统v2.1：支出明细项"""
    id: int = 0
    category: str = ""          # household/servant/spouse/child/education/facade/social/study/business/special
    label: str = ""             # 显示名称（如"家用"、"奴仆·孙秋月"）
    amount: float = 0           # 当前月支出
    base_amount: float = 0      # 基准值（系统计算）
    min_amount: float = 0       # 可调下限
    max_amount: float = 0       # 可调上限
    source: str = "system"      # system/ai/player
    duration: int = 0           # 持续回合数（0=永久）
    created_turn: int = 0       # 创建回合
    notes: str = ""

@dataclass
class Household:
    stability: int = 100
    heir_status: str = "暂无"
    generation_chars: str = ""
    family_summary: str = ""  # P5-A fix7a: AI 生成的家族总体评价
    notes: str = ""

@dataclass
class FamilyTreeMember:
    """族谱永久记录 — 记录家族所有成员（跨代不删除）"""
    id: int = 0
    name: str = ""
    sex: str = ""
    generation: int = 1             # 第几代（主角所在辈分）
    birth_year: int = 0             # 出生年（游戏内年份）
    death_year: int = 0             # 去世年（0=在世）
    birth_turn: int = 0
    death_turn: int = 0
    father_tree_id: int = 0         # 生父在本表的ID（0=无/不详）
    mother_tree_id: int = 0         # 母亲在本表的ID（0=无/不详）
    spouse_tree_ids: str = "[]"     # 配偶们在本表的ID列表（JSON）
    is_protagonist: bool = False    # 是否曾为家主
    protagonist_gen: int = 0        # 担任第几代家主（0=从未担任）
    career_peak: str = ""           # 最高官职/成就
    cause_of_death: str = ""        # 死因
    trait: str = ""                 # 秉性
    origin: str = ""                # 出身/来源（如"正夫入门"、"寒门出身"）
    notes: str = ""

@dataclass
class GenerationArchive:
    """代际存档快照 — 记录每代家主的统治概要"""
    id: int = 0
    generation: int = 0             # 第几代
    protagonist_name: str = ""
    reign_start_turn: int = 0       # 就任回合
    reign_end_turn: int = 0         # 卸任/去世回合
    reign_start_year: int = 0
    reign_end_year: int = 0
    career_peak: str = ""           # 最高官职
    family_size: int = 0            # 卸任时家族人数
    peak_silver: float = 0          # 鼎盛时期银两
    peak_power: int = 0             # 鼎盛时期权势
    peak_reputation: int = 0        # 鼎盛时期名声
    key_events: str = "[]"          # 重大事件摘要（JSON数组）
    heir_name: str = ""             # 继任者姓名
    cause_of_end: str = ""          # 卸任原因（death/abdication）
    notes: str = ""

@dataclass
class EventLog:
    id: int = 0
    turn: int = 0
    season: str = ""
    year: int = 0
    event_type: str = ""
    title: str = ""
    description: str = ""
    involved_characters: str = "[]"
    consequences: str = ""

@dataclass
class ActivePlotline:
    id: int = 0
    title: str = ""
    description: str = ""
    started_turn: int = 0
    status: str = "active"
    involved_characters: str = "[]"
    priority: int = 5
    next_trigger_turn: int = 0
    notes: str = ""


# ═══════════════════════════════════════════
# 数据库操作类
# ═══════════════════════════════════════════

class GameDB:
    """游戏数据库封装 — 所有状态的唯一真实来源"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_tables()

    def _create_tables(self):
        """创建所有表（如果不存在）"""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS game_meta (
                id INTEGER PRIMARY KEY DEFAULT 1,
                current_turn INTEGER DEFAULT 1,
                current_season TEXT DEFAULT '春',
                current_year INTEGER DEFAULT 1,
                era_name TEXT DEFAULT '',
                dynasty_name TEXT DEFAULT '',
                options_context TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS dynasty (
                id INTEGER PRIMARY KEY DEFAULT 1,
                court_status TEXT DEFAULT '',
                economy_status TEXT DEFAULT '',
                military_status TEXT DEFAULT '',
                culture_status TEXT DEFAULT '',
                emperor_name TEXT DEFAULT '',
                emperor_age INTEGER DEFAULT 0,
                emperor_ability TEXT DEFAULT '',
                emperor_ability_score INTEGER DEFAULT 0,
                emperor_personality TEXT DEFAULT '',
                emperor_health INTEGER DEFAULT 85,
                empress_name TEXT DEFAULT '',
                empress_age INTEGER DEFAULT 0,
                empress_ability INTEGER DEFAULT 0,
                empress_personality TEXT DEFAULT '',
                empress_health INTEGER DEFAULT 0,
                empress_family TEXT DEFAULT '',
                dowager_info TEXT DEFAULT '',
                heirs_info TEXT DEFAULT '',
                dowager_status TEXT DEFAULT '',
                heirs_status TEXT DEFAULT '',
                emperor_status TEXT DEFAULT '',
                empress_status TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS protagonist (
                id INTEGER PRIMARY KEY DEFAULT 1,
                name TEXT NOT NULL DEFAULT '',
                generation INTEGER DEFAULT 1,
                age INTEGER DEFAULT 16,
                sex TEXT DEFAULT '女',
                origin TEXT DEFAULT '',
                career_path TEXT DEFAULT '',
                career_rank TEXT DEFAULT '无功名',
                appearance INTEGER DEFAULT 50,
                intelligence INTEGER DEFAULT 50,
                leadership INTEGER DEFAULT 50,
                martial INTEGER DEFAULT 50,
                martial_base INTEGER DEFAULT -1,
                worldliness INTEGER DEFAULT 50,
                health INTEGER DEFAULT 90,
                trait_1 TEXT DEFAULT '',
                trait_2 TEXT DEFAULT '',
                appearance_desc TEXT DEFAULT '',
                intelligence_desc TEXT DEFAULT '',
                leadership_desc TEXT DEFAULT '',
                martial_desc TEXT DEFAULT '',
                worldliness_desc TEXT DEFAULT '',
                reputation INTEGER DEFAULT 50,
                reputation_desc TEXT DEFAULT '',
                power INTEGER DEFAULT 10,
                power_desc TEXT DEFAULT '',
                silver REAL DEFAULT 150.0,
                monthly_income REAL DEFAULT 0,
                monthly_expense REAL DEFAULT 0,
                is_alive BOOLEAN DEFAULT TRUE,
                father_name TEXT DEFAULT '',
                father_alive BOOLEAN DEFAULT FALSE,
                father_age INTEGER DEFAULT 0,
                father_health INTEGER DEFAULT 0,
                origin_level INTEGER DEFAULT 0,
                death_turn INTEGER DEFAULT 0,
                cause_of_death TEXT DEFAULT '',
                heir_designated_id INTEGER DEFAULT 0,
                tree_id INTEGER DEFAULT 0,
                reign_start_turn INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS spouses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                age INTEGER DEFAULT 0,
                rank TEXT DEFAULT '',
                rank_level INTEGER DEFAULT 1,
                origin TEXT DEFAULT '',
                ability INTEGER DEFAULT 50,
                ability_desc TEXT DEFAULT '',
                appearance INTEGER DEFAULT 50,
                personality TEXT DEFAULT '',
                health INTEGER DEFAULT 80,
                affection INTEGER DEFAULT 75,
                blackening INTEGER DEFAULT 0,
                family_info TEXT DEFAULT '',
                family_career TEXT DEFAULT '',
                family_wealth TEXT DEFAULT '',
                origin_level INTEGER DEFAULT 0,
                is_alive BOOLEAN DEFAULT TRUE,
                is_pregnant BOOLEAN DEFAULT FALSE,
                pregnancy_months INTEGER DEFAULT 0,
                joined_turn INTEGER DEFAULT 1,
                notes TEXT DEFAULT '',
                last_visited_turn INTEGER DEFAULT 0,
                favor_status TEXT DEFAULT '平常'
            );

            CREATE TABLE IF NOT EXISTS spouse_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                age INTEGER DEFAULT 0,
                origin TEXT DEFAULT '',
                ability INTEGER DEFAULT 50,
                personality TEXT DEFAULT '',
                appearance INTEGER DEFAULT 50,
                health INTEGER DEFAULT 80,
                family_brief TEXT DEFAULT '',
                source TEXT DEFAULT '',
                talent TEXT DEFAULT '',
                bride_price INTEGER DEFAULT 0,
                dowry TEXT DEFAULT '',
                dowry_value INTEGER DEFAULT 0,
                alliance_pro TEXT DEFAULT '',
                alliance_con TEXT DEFAULT '',
                intended_rank TEXT DEFAULT '正夫',
                candidate_type TEXT DEFAULT 'initial',
                generated_turn INTEGER DEFAULT 1,
                is_selected BOOLEAN DEFAULT FALSE,
                selected_turn INTEGER DEFAULT 0,
                spouse_id INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS spouse_family_members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                spouse_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                relation TEXT DEFAULT '',
                sex TEXT DEFAULT '',
                role TEXT DEFAULT '',
                status TEXT DEFAULT '在世',
                age INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                FOREIGN KEY (spouse_id) REFERENCES spouses(id)
            );

            CREATE TABLE IF NOT EXISTS children (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sex TEXT DEFAULT '',
                age INTEGER DEFAULT 0,
                father_id INTEGER DEFAULT 0,
                father_name TEXT DEFAULT '',
                is_legitimate BOOLEAN DEFAULT TRUE,
                health INTEGER DEFAULT 95,
                appearance INTEGER DEFAULT 50,
                intelligence INTEGER DEFAULT 50,
                leadership INTEGER DEFAULT 50,
                martial INTEGER DEFAULT 50,
                worldliness INTEGER DEFAULT 50,
                trait TEXT DEFAULT '',
                trait_2 TEXT DEFAULT '',
                heir_rank INTEGER DEFAULT 0,
                current_status TEXT DEFAULT '',
                is_alive BOOLEAN DEFAULT TRUE,
                is_married BOOLEAN DEFAULT FALSE,
                spouse_info TEXT DEFAULT '',
                birth_turn INTEGER DEFAULT 0,
                raised_by_id INTEGER DEFAULT 0,
                raised_by_type TEXT DEFAULT 'birth_father',
                career_path TEXT DEFAULT '',
                career_rank TEXT DEFAULT '',
                reputation INTEGER DEFAULT 0,
                power INTEGER DEFAULT 0,
                silver REAL DEFAULT 0,
                is_heir BOOLEAN DEFAULT FALSE,
                tree_id INTEGER DEFAULT 0,
                education_type TEXT DEFAULT '',
                growth_stage TEXT DEFAULT '',
                naming_candidates TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS npcs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sex TEXT DEFAULT '',
                age INTEGER DEFAULT 0,
                role TEXT DEFAULT '',
                position TEXT DEFAULT '',
                relation_to_protagonist TEXT DEFAULT '',
                affinity INTEGER DEFAULT 50,
                personality TEXT DEFAULT '',
                ability TEXT DEFAULT '',
                health INTEGER DEFAULT 80,
                family_info TEXT DEFAULT '',
                is_alive BOOLEAN DEFAULT TRUE,
                first_met_turn INTEGER DEFAULT 0,
                last_active_turn INTEGER DEFAULT 0,
                life_events TEXT DEFAULT '[]',
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS servants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sex TEXT DEFAULT '',
                role TEXT DEFAULT '',
                age INTEGER DEFAULT 0,
                master_name TEXT DEFAULT '',
                ability TEXT DEFAULT '',
                personality TEXT DEFAULT '',
                loyalty INTEGER DEFAULT 60,
                health INTEGER DEFAULT 80,
                is_alive BOOLEAN DEFAULT TRUE,
                monthly_cost REAL DEFAULT 1.0,
                appearance INTEGER DEFAULT 50,
                discretion INTEGER DEFAULT 50,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS properties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT DEFAULT '',
                name TEXT DEFAULT '',
                location TEXT DEFAULT '',
                monthly_income REAL DEFAULT 0,
                status TEXT DEFAULT '正常',
                acquired_turn INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS household (
                id INTEGER PRIMARY KEY DEFAULT 1,
                stability INTEGER DEFAULT 100,
                heir_status TEXT DEFAULT '暂无',
                generation_chars TEXT DEFAULT '',
                family_summary TEXT DEFAULT '',
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS event_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                turn INTEGER DEFAULT 0,
                season TEXT DEFAULT '',
                year INTEGER DEFAULT 0,
                event_type TEXT DEFAULT '',
                title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                involved_characters TEXT DEFAULT '[]',
                consequences TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS active_plotlines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                started_turn INTEGER DEFAULT 0,
                status TEXT DEFAULT 'active',
                involved_characters TEXT DEFAULT '[]',
                priority INTEGER DEFAULT 5,
                next_trigger_turn INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS relationships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_a TEXT DEFAULT '',
                person_b TEXT DEFAULT '',
                relation_type TEXT DEFAULT '',
                affinity INTEGER DEFAULT 50,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS family_tree (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sex TEXT DEFAULT '',
                generation INTEGER DEFAULT 1,
                birth_year INTEGER DEFAULT 0,
                death_year INTEGER DEFAULT 0,
                birth_turn INTEGER DEFAULT 0,
                death_turn INTEGER DEFAULT 0,
                father_tree_id INTEGER DEFAULT 0,
                mother_tree_id INTEGER DEFAULT 0,
                spouse_tree_ids TEXT DEFAULT '[]',
                is_protagonist BOOLEAN DEFAULT FALSE,
                protagonist_gen INTEGER DEFAULT 0,
                career_peak TEXT DEFAULT '',
                cause_of_death TEXT DEFAULT '',
                trait TEXT DEFAULT '',
                origin TEXT DEFAULT '',
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS dynasty_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                turn INTEGER DEFAULT 0,
                year INTEGER DEFAULT 0,
                season TEXT DEFAULT '',
                event_type TEXT DEFAULT '',
                title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                severity TEXT DEFAULT 'moderate',
                effects_json TEXT DEFAULT '{}',
                protagonist_impact TEXT DEFAULT '',
                resolved BOOLEAN DEFAULT FALSE,
                resolution_turn INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS generation_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                generation INTEGER NOT NULL,
                protagonist_name TEXT NOT NULL,
                reign_start_turn INTEGER DEFAULT 0,
                reign_end_turn INTEGER DEFAULT 0,
                reign_start_year INTEGER DEFAULT 0,
                reign_end_year INTEGER DEFAULT 0,
                career_peak TEXT DEFAULT '',
                family_size INTEGER DEFAULT 0,
                peak_silver REAL DEFAULT 0,
                peak_power INTEGER DEFAULT 0,
                peak_reputation INTEGER DEFAULT 0,
                key_events TEXT DEFAULT '[]',
                heir_name TEXT DEFAULT '',
                cause_of_end TEXT DEFAULT '',
                notes TEXT DEFAULT ''
            );

            -- 经济系统v2.1：支出明细表
            CREATE TABLE IF NOT EXISTS expense_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL DEFAULT '',
                label TEXT NOT NULL DEFAULT '',
                amount REAL DEFAULT 0,
                base_amount REAL DEFAULT 0,
                min_amount REAL DEFAULT 0,
                max_amount REAL DEFAULT 0,
                source TEXT DEFAULT 'system',
                duration INTEGER DEFAULT 0,
                created_turn INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            -- 选项记录表（记录每回合 AI 生成的选项，供下回合解析）
            CREATE TABLE IF NOT EXISTS turn_options (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                turn INTEGER,
                label TEXT,
                title TEXT,
                description TEXT,
                risk TEXT DEFAULT '',
                reward TEXT DEFAULT '',
                category TEXT DEFAULT '',
                is_sub_option INTEGER DEFAULT 0,
                parent_label TEXT DEFAULT ''
            );
        """)
        self.conn.commit()
        
        # P5-A fix7a: 兼容旧存档——为已有的 household 表添加 family_summary 列
        try:
            self.conn.execute("ALTER TABLE household ADD COLUMN family_summary TEXT DEFAULT ''")
            self.conn.commit()
        except Exception:
            pass  # 列已存在则忽略
        
        # P5-A fix8: 兼容旧存档——为已有的 game_meta 表添加 options_context 列
        try:
            self.conn.execute("ALTER TABLE game_meta ADD COLUMN options_context TEXT DEFAULT ''")
            self.conn.commit()
        except Exception:
            pass  # 列已存在则忽略

        # fix#5: 兼容旧存档——为已有的 dynasty 表添加近况字段
        for col in ("dowager_status", "heirs_status", "emperor_status", "empress_status"):
            try:
                self.conn.execute(f"ALTER TABLE dynasty ADD COLUMN {col} TEXT DEFAULT ''")
                self.conn.commit()
            except Exception:
                pass  # 列已存在则忽略

        # fix#4v2: 兼容旧存档——为 spouse_candidates 表添加 source 列
        try:
            self.conn.execute("ALTER TABLE spouse_candidates ADD COLUMN source TEXT DEFAULT ''")
            self.conn.commit()
        except Exception:
            pass  # 列已存在则忽略

        # fix#3: 兼容旧存档——为 spouse_candidates 表添加丰富信息列
        for col, col_type, default in (
            ("talent", "TEXT", "''"),
            ("bride_price", "INTEGER", "0"),
            ("dowry", "TEXT", "''"),
            ("dowry_value", "INTEGER", "0"),
            ("alliance_pro", "TEXT", "''"),
            ("alliance_con", "TEXT", "''"),
        ):
            try:
                self.conn.execute(f"ALTER TABLE spouse_candidates ADD COLUMN {col} {col_type} DEFAULT {default}")
                self.conn.commit()
            except Exception:
                pass

        # P0-A: 兼容旧存档——为 children 表添加 naming_candidates 列
        try:
            self.conn.execute("ALTER TABLE children ADD COLUMN naming_candidates TEXT DEFAULT ''")
            self.conn.commit()
        except Exception:
            pass  # 列已存在则忽略

    # ─── 辅助方法 ───

    def _row_to_dataclass(self, row, cls):
        if row is None:
            return None
        d = dict(row)
        # 过滤掉 dataclass 中不存在的字段
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in valid_fields}
        return cls(**filtered)

    # ─── 游戏元数据 ───

    def is_new_game(self) -> bool:
        row = self.conn.execute("SELECT COUNT(*) as cnt FROM game_meta").fetchone()
        return row["cnt"] == 0

    def init_game_meta(self, meta: GameMeta):
        self.conn.execute(
            "INSERT OR REPLACE INTO game_meta (id, current_turn, current_season, current_year, era_name, dynasty_name, options_context) VALUES (1,?,?,?,?,?,?)",
            (meta.current_turn, meta.current_season, meta.current_year, meta.era_name, meta.dynasty_name, meta.options_context)
        )
        self.conn.commit()

    def get_game_meta(self) -> GameMeta:
        row = self.conn.execute("SELECT * FROM game_meta WHERE id=1").fetchone()
        return self._row_to_dataclass(row, GameMeta) if row else GameMeta()

    def advance_turn(self):
        """推进一回合（一季度）"""
        meta = self.get_game_meta()
        seasons = ["春", "夏", "秋", "冬"]
        idx = seasons.index(meta.current_season)
        new_idx = (idx + 1) % 4
        meta.current_season = seasons[new_idx]
        meta.current_turn += 1
        if new_idx == 0:  # 春 → 新年
            meta.current_year += 1
        self.conn.execute(
            "UPDATE game_meta SET current_turn=?, current_season=?, current_year=? WHERE id=1",
            (meta.current_turn, meta.current_season, meta.current_year)
        )
        self.conn.commit()
        return meta.current_season == "春"  # 返回是否跨年

    def get_current_turn(self) -> int:
        meta = self.get_game_meta()
        return meta.current_turn

    def update_options_context(self, context: str):
        """P5-A fix8: 更新选项引导语"""
        self.conn.execute("UPDATE game_meta SET options_context=? WHERE id=1", (context,))
        self.conn.commit()

    # ─── 王朝 ───

    def init_dynasty(self, data: dict):
        d = Dynasty(**{k: v for k, v in data.items() if hasattr(Dynasty, k)})
        self.conn.execute(
            "INSERT OR REPLACE INTO dynasty (id, court_status, economy_status, military_status, culture_status, "
            "emperor_name, emperor_age, emperor_ability, emperor_ability_score, emperor_personality, emperor_health, "
            "empress_name, empress_age, empress_ability, empress_personality, empress_health, empress_family, "
            "dowager_info, heirs_info, dowager_status, heirs_status, emperor_status, empress_status) "
            "VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d.court_status, d.economy_status, d.military_status, d.culture_status,
             d.emperor_name, d.emperor_age, d.emperor_ability, d.emperor_ability_score, d.emperor_personality, d.emperor_health,
             d.empress_name, d.empress_age, d.empress_ability, d.empress_personality, d.empress_health, d.empress_family,
             d.dowager_info, d.heirs_info, d.dowager_status, d.heirs_status, d.emperor_status, d.empress_status)
        )
        self.conn.commit()

    def get_dynasty(self) -> Dynasty:
        row = self.conn.execute("SELECT * FROM dynasty WHERE id=1").fetchone()
        return self._row_to_dataclass(row, Dynasty) if row else Dynasty()

    def update_dynasty(self, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values())
        self.conn.execute(f"UPDATE dynasty SET {sets} WHERE id=1", vals)
        self.conn.commit()

    # ─── 主角 ───

    def init_protagonist(self, data: dict):
        p = Protagonist(**{k: v for k, v in data.items() if hasattr(Protagonist, k)})
        # P4-4: 如果 martial_base 未设置（-1），初始化为 martial 值
        if p.martial_base < 0:
            p.martial_base = p.martial
        self.conn.execute(
            "INSERT OR REPLACE INTO protagonist (id, name, generation, age, sex, origin, career_path, career_rank, "
            "appearance, intelligence, leadership, martial, martial_base, worldliness, health, "
            "appearance_desc, intelligence_desc, leadership_desc, martial_desc, worldliness_desc, "
            "trait_1, trait_2, reputation, reputation_desc, power, power_desc, "
            "silver, monthly_income, monthly_expense, is_alive, "
            "father_name, father_alive, father_age, father_health, origin_level) "
            "VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (p.name, p.generation, p.age, p.sex, p.origin, p.career_path, p.career_rank,
             p.appearance, p.intelligence, p.leadership, p.martial, p.martial_base, p.worldliness, p.health,
             p.appearance_desc, p.intelligence_desc, p.leadership_desc, p.martial_desc, p.worldliness_desc,
             p.trait_1, p.trait_2, p.reputation, p.reputation_desc, p.power, p.power_desc,
             p.silver, p.monthly_income, p.monthly_expense,
             p.is_alive,
             p.father_name, p.father_alive, p.father_age, p.father_health, p.origin_level)
        )
        self.conn.commit()

    def get_protagonist(self) -> Protagonist:
        row = self.conn.execute("SELECT * FROM protagonist WHERE id=1").fetchone()
        return self._row_to_dataclass(row, Protagonist) if row else Protagonist()

    def update_protagonist(self, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values())
        self.conn.execute(f"UPDATE protagonist SET {sets} WHERE id=1", vals)
        self.conn.commit()

    # ─── 夫侍 ───

    def add_spouse(self, data: dict) -> int:
        s = Spouse(**{k: v for k, v in data.items() if hasattr(Spouse, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO spouses (name, age, rank, rank_level, origin, ability, ability_desc, appearance, personality, health, "
            "affection, blackening, family_info, family_career, family_wealth, origin_level, "
            "is_alive, is_pregnant, pregnancy_months, joined_turn, notes, "
            "last_visited_turn, favor_status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.name, s.age, s.rank, s.rank_level, s.origin, s.ability, s.ability_desc, s.appearance, s.personality, s.health,
             s.affection, s.blackening, s.family_info, s.family_career, s.family_wealth, s.origin_level,
             s.is_alive, s.is_pregnant, s.pregnancy_months,
             s.joined_turn, s.notes,
             s.last_visited_turn, s.favor_status)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_spouses(self, alive: bool = True) -> list[Spouse]:
        if alive:
            rows = self.conn.execute("SELECT * FROM spouses WHERE is_alive=TRUE ORDER BY rank_level ASC").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM spouses ORDER BY rank_level ASC").fetchall()
        return [self._row_to_dataclass(r, Spouse) for r in rows]

    def update_spouse(self, spouse_id: int, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values()) + [spouse_id]
        self.conn.execute(f"UPDATE spouses SET {sets} WHERE id=?", vals)
        self.conn.commit()

    def find_spouse_by_name(self, name: str) -> Spouse | None:
        """按姓名查找存活夫侍（R9-fix#10: 供怀孕初始化使用）"""
        row = self.conn.execute(
            "SELECT * FROM spouses WHERE name=? AND is_alive=TRUE LIMIT 1",
            (name,)
        ).fetchone()
        return self._row_to_dataclass(row, Spouse) if row else None

    # ─── 夫郎候选人 ───

    def add_spouse_candidate(self, data: dict) -> int:
        """将一个夫郎候选人写入 spouse_candidates 表"""
        c = SpouseCandidate(**{k: v for k, v in data.items() if hasattr(SpouseCandidate, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO spouse_candidates (name, age, origin, ability, personality, appearance, health, "
            "family_brief, source, talent, bride_price, dowry, dowry_value, alliance_pro, alliance_con, "
            "intended_rank, candidate_type, generated_turn, is_selected, selected_turn, spouse_id, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c.name, c.age, c.origin, c.ability, c.personality, c.appearance, c.health,
             c.family_brief, c.source, c.talent, c.bride_price, c.dowry, c.dowry_value,
             c.alliance_pro, c.alliance_con,
             c.intended_rank, c.candidate_type, c.generated_turn,
             c.is_selected, c.selected_turn, c.spouse_id, c.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_spouse_candidates(self, selected: bool = None, candidate_type: str = None) -> list[SpouseCandidate]:
        """
        获取夫郎候选人列表
        
        Args:
            selected: None=全部, True=已选中, False=未选中
            candidate_type: None=全部, "initial"=开局, "mid_game"=中途等
        """
        query = "SELECT * FROM spouse_candidates WHERE 1=1"
        params = []
        if selected is not None:
            query += " AND is_selected=?"
            params.append(selected)
        if candidate_type is not None:
            query += " AND candidate_type=?"
            params.append(candidate_type)
        query += " ORDER BY generated_turn DESC, id ASC"
        rows = self.conn.execute(query, params).fetchall()
        return [self._row_to_dataclass(r, SpouseCandidate) for r in rows]

    def select_spouse_candidate(self, candidate_id: int, turn: int, spouse_id: int):
        """
        标记候选人为已选中，并记录对应的 spouses 表 ID
        
        Args:
            candidate_id: spouse_candidates 表的 ID
            turn: 选中时的回合数
            spouse_id: 写入 spouses 表后返回的 ID
        """
        self.conn.execute(
            "UPDATE spouse_candidates SET is_selected=TRUE, selected_turn=?, spouse_id=? WHERE id=?",
            (turn, spouse_id, candidate_id)
        )
        self.conn.commit()

    def get_candidate_by_name(self, name: str) -> SpouseCandidate:
        """按名字查找候选人（用于玩家选择后的匹配）"""
        row = self.conn.execute(
            "SELECT * FROM spouse_candidates WHERE name=? AND is_selected=FALSE ORDER BY id DESC LIMIT 1",
            (name,)
        ).fetchone()
        return self._row_to_dataclass(row, SpouseCandidate) if row else None

    def determine_intended_rank(self) -> str:
        """
        根据当前后宅状态，自动判断新夫侍应有的位份
        
        规则：
        - 无正夫 → 正夫
        - 已有正夫，无侧夫 → 侧夫
        - 已有侧夫 → 庶夫
        - 依此递推
        """
        spouses = self.get_spouses(alive=True)
        if not spouses:
            return "正夫"
        
        existing_ranks = {s.rank for s in spouses}
        # 位份顺序的唯一来源：data/spouse_allowance.json（经 engine.game_data 加载）
        rank_order = sorted(SPOUSE_RANK_LEVEL, key=SPOUSE_RANK_LEVEL.get)
        if not rank_order:
            raise DataContractError("spouse_rank_level 为空，无法推断新夫侍位份")
        for rank in rank_order:
            if rank not in existing_ranks:
                return rank
        return "外室"  # 全满了就只能是外室

    # ─── 夫郎母家家族成员（P1-2.2） ───

    def add_spouse_family_member(self, data: dict) -> int:
        """添加单个母家成员"""
        m = SpouseFamilyMember(**{k: v for k, v in data.items() if hasattr(SpouseFamilyMember, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO spouse_family_members (spouse_id, name, relation, sex, role, status, age, notes) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (m.spouse_id, m.name, m.relation, m.sex, m.role, m.status, m.age, m.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def add_spouse_family_members_batch(self, spouse_id: int, members: list[dict]):
        """批量添加母家成员（入府时一次性写入）"""
        for mem in members:
            mem["spouse_id"] = spouse_id
            self.add_spouse_family_member(mem)

    def get_spouse_family_members(self, spouse_id: int) -> list[SpouseFamilyMember]:
        """获取某夫郎的所有母家成员"""
        rows = self.conn.execute(
            "SELECT * FROM spouse_family_members WHERE spouse_id=? ORDER BY id",
            (spouse_id,)
        ).fetchall()
        return [self._row_to_dataclass(r, SpouseFamilyMember) for r in rows]

    def get_all_spouse_family_members(self) -> dict[int, list[SpouseFamilyMember]]:
        """获取所有夫郎的母家成员（按 spouse_id 分组）"""
        rows = self.conn.execute(
            "SELECT * FROM spouse_family_members ORDER BY spouse_id, id"
        ).fetchall()
        result = {}
        for r in rows:
            m = self._row_to_dataclass(r, SpouseFamilyMember)
            result.setdefault(m.spouse_id, []).append(m)
        return result

    def update_spouse_family_member(self, member_id: int, **kwargs):
        """更新母家成员信息（如状态变化：在世→已故）"""
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values()) + [member_id]
        self.conn.execute(f"UPDATE spouse_family_members SET {sets} WHERE id=?", vals)
        self.conn.commit()

    # ─── 子嗣 ───

    def add_child(self, data: dict) -> int:
        c = Child(**{k: v for k, v in data.items() if hasattr(Child, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO children (name, sex, age, father_id, father_name, is_legitimate, health, "
            "appearance, intelligence, leadership, martial, worldliness, trait, "
            "heir_rank, current_status, is_alive, is_married, spouse_info, birth_turn, "
            "raised_by_id, raised_by_type) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c.name, c.sex, c.age, c.father_id, c.father_name, c.is_legitimate, c.health,
             c.appearance, c.intelligence, c.leadership, c.martial, c.worldliness, c.trait,
             c.heir_rank, c.current_status, c.is_alive, c.is_married, c.spouse_info, c.birth_turn,
             c.raised_by_id, c.raised_by_type)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_children(self, alive: bool = True) -> list[Child]:
        if alive:
            rows = self.conn.execute("SELECT * FROM children WHERE is_alive=TRUE ORDER BY heir_rank ASC, age DESC").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM children ORDER BY age DESC").fetchall()
        return [self._row_to_dataclass(r, Child) for r in rows]

    def update_child(self, child_id: int, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values()) + [child_id]
        self.conn.execute(f"UPDATE children SET {sets} WHERE id=?", vals)
        self.conn.commit()

    # ─── NPC ───

    def add_npc(self, data: dict) -> int:
        n = NPC(**{k: v for k, v in data.items() if hasattr(NPC, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO npcs (name, sex, age, role, position, relation_to_protagonist, affinity, "
            "personality, ability, health, family_info, is_alive, first_met_turn, last_active_turn, life_events, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n.name, n.sex, n.age, n.role, n.position, n.relation_to_protagonist, n.affinity,
             n.personality, n.ability, n.health, n.family_info, n.is_alive,
             n.first_met_turn, n.last_active_turn, n.life_events, n.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_npcs(self, alive: bool = True) -> list[NPC]:
        if alive:
            rows = self.conn.execute("SELECT * FROM npcs WHERE is_alive=TRUE ORDER BY last_active_turn DESC").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM npcs ORDER BY last_active_turn DESC").fetchall()
        return [self._row_to_dataclass(r, NPC) for r in rows]

    def get_npc_by_name(self, name: str, alive: bool = True) -> NPC | None:
        """按名字查找 NPC（精确匹配）"""
        if alive:
            row = self.conn.execute(
                "SELECT * FROM npcs WHERE name=? AND is_alive=TRUE ORDER BY last_active_turn DESC LIMIT 1",
                (name,)
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM npcs WHERE name=? ORDER BY last_active_turn DESC LIMIT 1",
                (name,)
            ).fetchone()
        return self._row_to_dataclass(row, NPC) if row else None

    def update_npc_activity(self, npc_name: str, turn: int = None):
        if turn is None:
            turn = self.get_current_turn()
        self.conn.execute("UPDATE npcs SET last_active_turn=? WHERE name=?", (turn, npc_name))
        self.conn.commit()

    def update_npc(self, npc_id: int, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values()) + [npc_id]
        self.conn.execute(f"UPDATE npcs SET {sets} WHERE id=?", vals)
        self.conn.commit()

    # ─── 奴仆 ───

    def add_servant(self, data: dict) -> int:
        s = Servant(**{k: v for k, v in data.items() if hasattr(Servant, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO servants (name, sex, role, age, master_name, ability, personality, "
            "loyalty, health, is_alive, monthly_cost, appearance, discretion, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.name, s.sex, s.role, s.age, s.master_name, s.ability, s.personality,
             s.loyalty, s.health, s.is_alive, s.monthly_cost, s.appearance, s.discretion, s.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_servants(self, alive: bool = True) -> list[Servant]:
        if alive:
            rows = self.conn.execute("SELECT * FROM servants WHERE is_alive=TRUE").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM servants").fetchall()
        return [self._row_to_dataclass(r, Servant) for r in rows]

    # ─── 产业 ───

    def add_property(self, data: dict) -> int:
        p = Property(**{k: v for k, v in data.items() if hasattr(Property, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO properties (type, name, location, monthly_income, status, acquired_turn, notes) "
            "VALUES (?,?,?,?,?,?,?)",
            (p.type, p.name, p.location, p.monthly_income, p.status, p.acquired_turn, p.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_properties(self) -> list[Property]:
        rows = self.conn.execute("SELECT * FROM properties WHERE status != '已废弃'").fetchall()
        return [self._row_to_dataclass(r, Property) for r in rows]

    def update_property(self, name: str, **kwargs) -> bool:
        """按名称更新产业属性（如 monthly_income, notes, status 等）"""
        prop_row = self.conn.execute(
            "SELECT id FROM properties WHERE name=? AND status != '已废弃'", (name,)
        ).fetchone()
        if not prop_row:
            return False
        valid_fields = {"type", "name", "location", "monthly_income", "status", "notes"}
        sets = []
        vals = []
        for k, v in kwargs.items():
            if k in valid_fields:
                sets.append(f"{k}=?")
                vals.append(v)
        if not sets:
            return False
        vals.append(prop_row["id"])
        self.conn.execute(f"UPDATE properties SET {', '.join(sets)} WHERE id=?", vals)
        self.conn.commit()
        return True

    def remove_property(self, name: str) -> bool:
        """将产业标记为废弃（不物理删除）"""
        return self.update_property(name, status="已废弃")

    # ─── 后宅 ───

    # ─── 经济系统v2.1：expense_items CRUD ───

    def upsert_expense_item(self, category: str, label: str, amount: float,
                            base_amount: float = None, min_amount: float = None,
                            max_amount: float = None, source: str = "system",
                            duration: int = 0, notes: str = ""):
        """插入或更新支出项（按 category+label 唯一匹配）"""
        if base_amount is None:
            base_amount = amount
        if min_amount is None:
            min_amount = amount
        if max_amount is None:
            max_amount = amount
        current_turn = self.get_current_turn()
        existing = self.conn.execute(
            "SELECT id, amount FROM expense_items WHERE category=? AND label=?",
            (category, label)
        ).fetchone()
        if existing:
            # 更新：base/min/max由系统刷新，但保留AI/玩家调整过的amount
            old_amount = existing[1]
            # 如果source是system，更新base但保留当前amount（除非超出新范围）
            new_amount = old_amount
            if source == "system":
                # 如果当前amount超出新范围，钳制
                new_amount = max(min_amount, min(max_amount, old_amount))
            else:
                new_amount = max(min_amount, min(max_amount, amount))
            self.conn.execute(
                "UPDATE expense_items SET amount=?, base_amount=?, min_amount=?, max_amount=?, "
                "source=?, duration=?, notes=? WHERE id=?",
                (round(new_amount, 1), round(base_amount, 1), round(min_amount, 1),
                 round(max_amount, 1), source, duration, notes, existing[0])
            )
        else:
            self.conn.execute(
                "INSERT INTO expense_items (category, label, amount, base_amount, min_amount, "
                "max_amount, source, duration, created_turn, notes) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (category, label, round(amount, 1), round(base_amount, 1), round(min_amount, 1),
                 round(max_amount, 1), source, duration, current_turn, notes)
            )
        self.conn.commit()

    def get_expense_items(self, category: str = None) -> list:
        """获取支出项列表（可按类别过滤）"""
        if category:
            rows = self.conn.execute(
                "SELECT * FROM expense_items WHERE category=?", (category,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM expense_items").fetchall()
        return [self._row_to_dataclass(r, ExpenseItem) for r in rows]

    def remove_expense_item(self, category: str, label: str):
        """删除指定支出项"""
        self.conn.execute(
            "DELETE FROM expense_items WHERE category=? AND label=?", (category, label)
        )
        self.conn.commit()

    def remove_stale_expense_items(self, category: str, valid_labels: list):
        """删除指定类别中不在有效列表内的支出项"""
        if not valid_labels:
            self.conn.execute("DELETE FROM expense_items WHERE category=?", (category,))
        else:
            placeholders = ",".join(["?"] * len(valid_labels))
            self.conn.execute(
                f"DELETE FROM expense_items WHERE category=? AND label NOT IN ({placeholders})",
                [category] + valid_labels
            )
        self.conn.commit()

    def expire_duration_items(self):
        """将到期的临时支出项移除（duration>0 且已过期）
        
        R11-fix: 修正过期条件为严格小于（<），确保 duration=1 的项目
        能存活1个完整回合。例如：turn 2创建、duration=1 → turn 3显示 → turn 4删除。
        旧逻辑（<=）导致 turn 3 开始时就被删除，从未生效。
        """
        current_turn = self.get_current_turn()
        self.conn.execute(
            "DELETE FROM expense_items WHERE duration > 0 AND (created_turn + duration) < ?",
            (current_turn,)
        )
        self.conn.commit()

    def update_expense_item_amount(self, category: str, label: str, new_amount: float) -> bool:
        """AI/玩家调整支出金额（需在min/max范围内）"""
        row = self.conn.execute(
            "SELECT min_amount, max_amount FROM expense_items WHERE category=? AND label=?",
            (category, label)
        ).fetchone()
        if not row:
            return False
        clamped = max(row[0], min(row[1], round(new_amount, 1)))
        self.conn.execute(
            "UPDATE expense_items SET amount=?, source='ai' WHERE category=? AND label=?",
            (clamped, category, label)
        )
        self.conn.commit()
        return True

    def init_household(self, data: dict = None):
        if data is None:
            data = {}
        h = Household(**{k: v for k, v in data.items() if hasattr(Household, k)})
        self.conn.execute(
            "INSERT OR REPLACE INTO household (id, stability, heir_status, generation_chars, family_summary, notes) "
            "VALUES (1,?,?,?,?,?)",
            (h.stability, h.heir_status, h.generation_chars, h.family_summary, h.notes)
        )
        self.conn.commit()

    def get_household(self) -> Household:
        row = self.conn.execute("SELECT * FROM household WHERE id=1").fetchone()
        return self._row_to_dataclass(row, Household) if row else Household()

    def update_household(self, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values())
        self.conn.execute(f"UPDATE household SET {sets} WHERE id=1", vals)
        self.conn.commit()

    # ─── 事件日志 ───

    def insert_event(self, event_type: str, title: str, description: str,
                     involved_characters: str = "[]", consequences: str = ""):
        meta = self.get_game_meta()
        self.conn.execute(
            "INSERT INTO event_log (turn, season, year, event_type, title, description, involved_characters, consequences) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (meta.current_turn, meta.current_season, meta.current_year,
             event_type, title, description, involved_characters, consequences)
        )
        self.conn.commit()

    def get_recent_events(self, last_n_turns: int = 3) -> list[EventLog]:
        current = self.get_current_turn()
        rows = self.conn.execute(
            "SELECT * FROM event_log WHERE turn >= ? ORDER BY turn DESC, id DESC",
            (max(1, current - last_n_turns),)
        ).fetchall()
        return [self._row_to_dataclass(r, EventLog) for r in rows]

    def search_events(self, keyword: str, limit: int = 5) -> list[EventLog]:
        rows = self.conn.execute(
            "SELECT * FROM event_log WHERE description LIKE ? OR title LIKE ? ORDER BY turn DESC LIMIT ?",
            (f"%{keyword}%", f"%{keyword}%", limit)
        ).fetchall()
        return [self._row_to_dataclass(r, EventLog) for r in rows]

    # ─── 剧情线 ───

    def add_plotline(self, data: dict) -> int:
        # fix#11: 统一去除title中的方括号，由显示层统一添加
        if "title" in data and isinstance(data["title"], str):
            data["title"] = data["title"].strip().strip("【】")
        p = ActivePlotline(**{k: v for k, v in data.items() if hasattr(ActivePlotline, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO active_plotlines (title, description, started_turn, status, involved_characters, priority, next_trigger_turn, notes) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (p.title, p.description, p.started_turn, p.status, p.involved_characters, p.priority, p.next_trigger_turn, p.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_active_plotlines(self) -> list[ActivePlotline]:
        rows = self.conn.execute(
            "SELECT * FROM active_plotlines WHERE status='active' ORDER BY priority DESC"
        ).fetchall()
        return [self._row_to_dataclass(r, ActivePlotline) for r in rows]

    def resolve_plotline(self, plotline_id: int, status: str = "resolved"):
        self.conn.execute(
            "UPDATE active_plotlines SET status=? WHERE id=?", (status, plotline_id)
        )
        self.conn.commit()

    def get_plotline_by_title(self, title: str) -> ActivePlotline | None:
        """按标题模糊匹配活跃剧情线（用于 AI 输出的标题与数据库比对）"""
        # fix#11: 去除方括号再匹配
        title = title.strip().strip("【】")
        # 先精确匹配
        row = self.conn.execute(
            "SELECT * FROM active_plotlines WHERE status='active' AND title=?", (title,)
        ).fetchone()
        if row:
            return self._row_to_dataclass(row, ActivePlotline)
        # 再模糊匹配（标题互相包含）
        rows = self.conn.execute(
            "SELECT * FROM active_plotlines WHERE status='active'"
        ).fetchall()
        for r in rows:
            pl = self._row_to_dataclass(r, ActivePlotline)
            if title in pl.title or pl.title in title:
                return pl
        return None

    def update_plotline(self, plotline_id: int, **kwargs):
        """更新剧情线字段（description, notes, next_trigger_turn, priority 等）"""
        valid_fields = {"description", "notes", "next_trigger_turn", "priority",
                        "status", "involved_characters"}
        updates = {k: v for k, v in kwargs.items() if k in valid_fields}
        if not updates:
            return
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [plotline_id]
        self.conn.execute(
            f"UPDATE active_plotlines SET {set_clause} WHERE id=?", values
        )
        self.conn.commit()

    def get_all_plotlines(self, limit: int = 20) -> list[ActivePlotline]:
        """获取所有剧情线（含已解决的），按开始时间倒序"""
        rows = self.conn.execute(
            "SELECT * FROM active_plotlines ORDER BY started_turn DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [self._row_to_dataclass(r, ActivePlotline) for r in rows]

    # ─── 选项记录 ───

    def save_turn_options(self, turn: int, options: list[dict]):
        """保存 AI 生成的选项，供下次玩家选择时解析"""
        self.conn.execute("DELETE FROM turn_options WHERE turn=?", (turn,))
        for opt in options:
            self.conn.execute(
                "INSERT INTO turn_options (turn, label, title, description, risk, reward, category, is_sub_option, parent_label) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (turn, opt.get("label", ""), opt.get("title", ""), opt.get("description", ""),
                 opt.get("risk", ""), opt.get("reward", ""), opt.get("category", ""),
                 1 if opt.get("is_sub_option", False) else 0,
                 opt.get("parent_label", ""))
            )
        self.conn.commit()

    def get_turn_options(self, turn: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM turn_options WHERE turn=? ORDER BY label", (turn,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ─── 关系 ───

    def add_relationship(self, person_a: str, person_b: str, relation_type: str, affinity: int = 50):
        """添加关系（如已存在则更新好感度）"""
        # 检查是否已存在
        existing = self.conn.execute(
            "SELECT id FROM relationships WHERE "
            "(person_a=? AND person_b=?) OR (person_a=? AND person_b=?)",
            (person_a, person_b, person_b, person_a)
        ).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE relationships SET affinity=?, relation_type=? WHERE id=?",
                (affinity, relation_type, existing["id"])
            )
        else:
            self.conn.execute(
                "INSERT INTO relationships (person_a, person_b, relation_type, affinity) VALUES (?,?,?,?)",
                (person_a, person_b, relation_type, affinity)
            )
        self.conn.commit()

    def update_relationship_affinity(self, person_a: str, person_b: str, delta: int):
        """更新两人之间的好感度（增量）"""
        row = self.conn.execute(
            "SELECT id, affinity FROM relationships WHERE "
            "(person_a=? AND person_b=?) OR (person_a=? AND person_b=?)",
            (person_a, person_b, person_b, person_a)
        ).fetchone()
        if row:
            new_aff = max(0, min(100, row["affinity"] + delta))
            self.conn.execute("UPDATE relationships SET affinity=? WHERE id=?", (new_aff, row["id"]))
            self.conn.commit()

    def get_relationships(self, person: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM relationships WHERE person_a=? OR person_b=?", (person, person)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_all_family_relationships(self) -> list[dict]:
        """获取所有家庭内部关系（用于状态快照）"""
        rows = self.conn.execute(
            "SELECT * FROM relationships ORDER BY affinity DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # ─── 角色年龄增长 ───

    def age_all_characters(self, is_new_year: bool):
        """跨年时所有角色年龄 +1"""
        if not is_new_year:
            return
        self.conn.execute("UPDATE protagonist SET age = age + 1 WHERE is_alive=TRUE")
        self.conn.execute("UPDATE spouses SET age = age + 1 WHERE is_alive=TRUE")
        self.conn.execute("UPDATE children SET age = age + 1 WHERE is_alive=TRUE")
        self.conn.execute("UPDATE npcs SET age = age + 1 WHERE is_alive=TRUE")
        self.conn.execute("UPDATE servants SET age = age + 1 WHERE is_alive=TRUE")
        
        # R2-04: 王朝角色老化（皇帝/皇后年龄+1）
        self.conn.execute(
            "UPDATE dynasty SET emperor_age = emperor_age + 1, empress_age = empress_age + 1 WHERE id=1"
        )
        # P4A-fix7: 皇后年老体衰（自然健康下降，仅皇后）
        # ⚠ 皇帝健康衰减由 dynasty_events._decay_emperor_health() 每季度处理，
        #   此处不再重复扣减，避免跨年回合双重衰减。
        import random as _rand
        import re as _re
        dynasty = self.get_dynasty()  # 此时年龄已在上面SQL中+1
        empress_age = dynasty.empress_age  # 已是+1后的新年龄
        empress_health = dynasty.empress_health
        if empress_health > 0 and empress_age >= 45:
            if empress_age >= 65:
                empress_health -= _rand.randint(2, 6)
            elif empress_age >= 55:
                empress_health -= _rand.randint(1, 4)
            else:  # 45-54
                empress_health -= _rand.randint(0, 2)
            empress_health = max(0, min(100, empress_health))
            self.update_dynasty(empress_health=empress_health)
        
        # P4A-fix7: 太后/太皇太后/皇嗣年龄自动+1
        # dowager_info / heirs_info 是文本字段，AI可能忘记更新年龄，
        # 这里自动将其中的年龄数字+1，确保年龄一致性。
        # 注意两种格式：dowager用"(XX岁)"带括号，heirs用"XX岁"不带括号
        def _age_text_field(text: str) -> str:
            """将文本中所有年龄数字+1，支持 (XX岁) 和 XX岁 两种格式"""
            if not text:
                return text
            def _inc_paren(m):
                return f"({int(m.group(1)) + 1}岁)"
            def _inc_bare(m):
                return f"{int(m.group(1)) + 1}岁"
            # 先处理带括号的 (XX岁)
            result = _re.sub(r'\((\d+)岁\)', _inc_paren, text)
            # 再处理不带括号的 XX岁（但不匹配已被上一步处理过的括号内的）
            # 使用负向前瞻确保不在括号内重复匹配
            result = _re.sub(r'(?<!\()(\d+)岁(?!\))', lambda m: f"{int(m.group(1)) + 1}岁", result)
            return result
        
        dynasty_text_updates = {}
        if dynasty.dowager_info and '岁' in dynasty.dowager_info:
            new_dowager = _age_text_field(dynasty.dowager_info)
            if new_dowager != dynasty.dowager_info:
                dynasty_text_updates["dowager_info"] = new_dowager
        if dynasty.heirs_info and '岁' in dynasty.heirs_info:
            new_heirs = _age_text_field(dynasty.heirs_info)
            if new_heirs != dynasty.heirs_info:
                dynasty_text_updates["heirs_info"] = new_heirs
        if dynasty_text_updates:
            self.update_dynasty(**dynasty_text_updates)
        
        # P1-3.5: 主角父亲老化与自然死亡判定
        row = self.conn.execute(
            "SELECT father_alive, father_age, father_health FROM protagonist WHERE id=1"
        ).fetchone()
        if row and row["father_alive"]:
            new_age = row["father_age"] + 1
            new_health = row["father_health"]
            # 年老体衰：每年健康自然下降
            import random as _rand
            if new_age >= 70:
                new_health -= _rand.randint(3, 8)
            elif new_age >= 60:
                new_health -= _rand.randint(1, 5)
            elif new_age >= 50:
                new_health -= _rand.randint(0, 3)
            new_health = max(0, new_health)
            
            if new_health <= 0:
                # 父亲去世
                self.conn.execute(
                    "UPDATE protagonist SET father_age=?, father_health=0, father_alive=FALSE WHERE id=1",
                    (new_age,)
                )
            else:
                self.conn.execute(
                    "UPDATE protagonist SET father_age=?, father_health=? WHERE id=1",
                    (new_age, new_health)
                )
        
        self.conn.commit()

    def advance_pregnancy(self):
        """推进怀孕月份（每回合 3 个月）"""
        self.conn.execute(
            "UPDATE spouses SET pregnancy_months = pregnancy_months + 3 WHERE is_pregnant=TRUE"
        )
        self.conn.commit()

    # ─── 族谱（Phase 3） ───

    def add_family_tree_member(self, data: dict) -> int:
        """添加族谱成员，返回新记录ID"""
        m = FamilyTreeMember(**{k: v for k, v in data.items()
                                if hasattr(FamilyTreeMember, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO family_tree (name, sex, generation, birth_year, death_year, "
            "birth_turn, death_turn, father_tree_id, mother_tree_id, spouse_tree_ids, "
            "is_protagonist, protagonist_gen, career_peak, cause_of_death, trait, origin, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (m.name, m.sex, m.generation, m.birth_year, m.death_year,
             m.birth_turn, m.death_turn, m.father_tree_id, m.mother_tree_id, m.spouse_tree_ids,
             m.is_protagonist, m.protagonist_gen, m.career_peak, m.cause_of_death,
             m.trait, m.origin, m.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_family_tree_member(self, tree_id: int) -> FamilyTreeMember | None:
        row = self.conn.execute("SELECT * FROM family_tree WHERE id=?", (tree_id,)).fetchone()
        return self._row_to_dataclass(row, FamilyTreeMember) if row else None

    def get_family_tree_by_name(self, name: str) -> FamilyTreeMember | None:
        row = self.conn.execute(
            "SELECT * FROM family_tree WHERE name=? ORDER BY id DESC LIMIT 1", (name,)
        ).fetchone()
        return self._row_to_dataclass(row, FamilyTreeMember) if row else None

    def get_family_tree_all(self) -> list[FamilyTreeMember]:
        rows = self.conn.execute(
            "SELECT * FROM family_tree ORDER BY generation, birth_year, id"
        ).fetchall()
        return [self._row_to_dataclass(r, FamilyTreeMember) for r in rows]

    def get_family_tree_by_generation(self, generation: int) -> list[FamilyTreeMember]:
        rows = self.conn.execute(
            "SELECT * FROM family_tree WHERE generation=? ORDER BY birth_year, id",
            (generation,)
        ).fetchall()
        return [self._row_to_dataclass(r, FamilyTreeMember) for r in rows]

    def get_family_tree_protagonists(self) -> list[FamilyTreeMember]:
        """获取所有曾为家主的成员"""
        rows = self.conn.execute(
            "SELECT * FROM family_tree WHERE is_protagonist=TRUE ORDER BY protagonist_gen"
        ).fetchall()
        return [self._row_to_dataclass(r, FamilyTreeMember) for r in rows]

    def update_family_tree_member(self, tree_id: int, **kwargs):
        valid_fields = {f.name for f in FamilyTreeMember.__dataclass_fields__.values()} - {'id'}
        updates = {k: v for k, v in kwargs.items() if k in valid_fields}
        if not updates:
            return
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [tree_id]
        self.conn.execute(f"UPDATE family_tree SET {set_clause} WHERE id=?", values)
        self.conn.commit()

    # ─── 代际存档（Phase 3） ───

    def add_generation_archive(self, data: dict) -> int:
        a = GenerationArchive(**{k: v for k, v in data.items()
                                 if hasattr(GenerationArchive, k) and k != 'id'})
        cursor = self.conn.execute(
            "INSERT INTO generation_archive (generation, protagonist_name, "
            "reign_start_turn, reign_end_turn, reign_start_year, reign_end_year, "
            "career_peak, family_size, peak_silver, peak_power, peak_reputation, "
            "key_events, heir_name, cause_of_end, notes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (a.generation, a.protagonist_name,
             a.reign_start_turn, a.reign_end_turn, a.reign_start_year, a.reign_end_year,
             a.career_peak, a.family_size, a.peak_silver, a.peak_power, a.peak_reputation,
             a.key_events, a.heir_name, a.cause_of_end, a.notes)
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_generation_archive(self, generation: int) -> GenerationArchive | None:
        row = self.conn.execute(
            "SELECT * FROM generation_archive WHERE generation=?", (generation,)
        ).fetchone()
        return self._row_to_dataclass(row, GenerationArchive) if row else None

    def get_all_generation_archives(self) -> list[GenerationArchive]:
        rows = self.conn.execute(
            "SELECT * FROM generation_archive ORDER BY generation"
        ).fetchall()
        return [self._row_to_dataclass(r, GenerationArchive) for r in rows]

    def get_latest_generation_archive(self) -> GenerationArchive | None:
        row = self.conn.execute(
            "SELECT * FROM generation_archive ORDER BY generation DESC LIMIT 1"
        ).fetchone()
        return self._row_to_dataclass(row, GenerationArchive) if row else None

    # ─── 子女批量查询扩展（Phase 3） ───

    def get_female_children(self, alive: bool = True) -> list[Child]:
        """获取所有女性子女（继承人候选范围）"""
        if alive:
            rows = self.conn.execute(
                "SELECT * FROM children WHERE sex='女' AND is_alive=TRUE ORDER BY age DESC"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM children WHERE sex='女' ORDER BY age DESC"
            ).fetchall()
        return [self._row_to_dataclass(r, Child) for r in rows]

    def get_child_by_id(self, child_id: int) -> Child | None:
        row = self.conn.execute("SELECT * FROM children WHERE id=?", (child_id,)).fetchone()
        return self._row_to_dataclass(row, Child) if row else None

    # ─── 王朝事件（Phase 3-C） ───

    def get_dynasty_events(self, limit: int = 20) -> list[dict]:
        """获取最近的王朝事件"""
        try:
            rows = self.conn.execute(
                "SELECT * FROM dynasty_events ORDER BY turn DESC, id DESC LIMIT ?",
                (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_dynasty_events_by_turn(self, turn: int) -> list[dict]:
        """获取指定回合的王朝事件"""
        try:
            rows = self.conn.execute(
                "SELECT * FROM dynasty_events WHERE turn=? ORDER BY id",
                (turn,)
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_dynasty_event_count(self) -> int:
        """获取王朝事件总数"""
        try:
            row = self.conn.execute("SELECT COUNT(*) as cnt FROM dynasty_events").fetchone()
            return row["cnt"] if row else 0
        except Exception:
            return 0

    # ─── 通用 ───

    def close(self):
        self.conn.close()