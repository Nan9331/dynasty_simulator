"""
游戏会话管理器 — 封装引擎调用，提供 Web 友好的接口

相当于 main.py 的 Web 版本，但：
- 无终端交互（input/print）
- 返回结构化数据而非渲染输出
- 支持多会话（每会话独立 DB）
"""

import os
import sys
import shutil
import logging


_log = logging.getLogger(__name__)
import uuid
import threading
import time
import yaml
from pathlib import Path
from dataclasses import dataclass

# 确保项目根目录在 sys.path 中
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from engine.database import GameDB
from engine.turn_executor import execute_turn, init_world, handle_succession_turn
from api.deepseek_client import DeepSeekClient, build_client_kwargs
from server.serializers import (
    serialize_full_state, serialize_turn_result,
    serialize_game_meta, serialize_dynasty, serialize_protagonist,
    serialize_family, serialize_npcs, serialize_relationships,
    serialize_plotlines, serialize_options, serialize_family_tree,
    serialize_generation_history, serialize_dynasty_events,
)


def load_config() -> dict:
    """加载配置文件"""
    config_path = Path(_project_root) / "config.yaml"
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}


@dataclass
class SessionInfo:
    """会话元数据"""
    session_id: str
    db_path: str
    created_at: float
    last_active: float


class GameSession:
    """
    单个游戏会话 — 封装一个 GameDB + DeepSeekClient 实例。
    
    线程安全：所有引擎调用通过 _lock 序列化。
    """

    def __init__(self, session_id: str, db_path: str, config: dict):
        self.session_id = session_id
        self.db_path = db_path
        self.config = config
        self.db: GameDB | None = None
        self.api: DeepSeekClient | None = None
        self._lock = threading.Lock()
        self._busy = False  # 是否正在执行回合
        self.created_at = time.time()
        self.last_active = time.time()
        self._narrative_history = []  # Issue 11: 叙事历史缓存
        # Gate 2.5: 叙事历史代际号。读档/新游戏会改变"历史归属"，此时自增；
        # 前端在回合开始时捕获 epoch，完成时带上；服务端拒绝过期 epoch 的写入，
        # 避免旧页面的迟发请求覆盖新载入存档的叙事历史。
        self.narrative_epoch = 0
        self._last_init_narrative = None  # 缓存最近的 init_narrative，用于 SSE 断连恢复
        self._last_turn_result = None  # 缓存最近的回合结果，用于 SSE 断连恢复
        self._last_action_turn = None   # 防重复：最近一次 action 开始时的回合号

    def initialize(self):
        """初始化数据库连接和 API 客户端"""
        api_config = self.config.get("api", {})
        
        # 解析 API 提供商：环境变量 > config.yaml
        provider = os.environ.get("API_PROVIDER", "").strip().lower()
        if not provider:
            provider = api_config.get("provider", "deepseek").strip().lower()
        
        # 获取对应提供商的配置
        provider_config = api_config.get(provider, {})
        if not provider_config:
            _log.warning(f"  ⚠️ 未找到提供商 '{provider}' 的配置，回退到 deepseek")
            provider = "deepseek"
            provider_config = api_config.get("deepseek", {})
        
        # 解析 API Key：对应环境变量 > provider 配置
        api_key_env_map = {
            "deepseek": "DEEPSEEK_API_KEY",
            "fireworks": "FIREWORKS_API_KEY",
        }
        env_key_name = api_key_env_map.get(provider, f"{provider.upper()}_API_KEY")
        api_key = os.environ.get(env_key_name, "") or provider_config.get("api_key", "")
        # 兼容旧配置：如果 provider 配置里没有 key，尝试顶层 api_key
        if not api_key:
            api_key = api_config.get("api_key", "") or os.environ.get("DEEPSEEK_API_KEY", "")
        
        # 生成参数与重试配置统一从 config.yaml 读取（CLI/Web 共用同一构造逻辑）
        self.api = DeepSeekClient(**build_client_kwargs(
            api_config, provider, provider_config, api_key,
        ))
        self.db = GameDB(self.db_path)

    def close(self):
        """关闭数据库连接"""
        if self.db:
            self.db.close()
            self.db = None

    def _touch(self):
        """更新最后活跃时间"""
        self.last_active = time.time()

    @property
    def is_busy(self) -> bool:
        return self._busy

    # ═══════════════════════════════════════
    # 游戏控制
    # ═══════════════════════════════════════

    def new_game(self, narrative_stream_callback=None) -> dict:
        """
        开始新游戏 → 返回初始状态 + 叙事。
        
        Returns:
            {
                "state": {...完整状态快照...},
                "init_narrative": {...初始叙事...},
            }
        """
        with self._lock:
            self._busy = True
            try:
                self._touch()

                # 清理旧数据库
                if self.db:
                    self.db.close()
                for suffix in ("", "-wal", "-shm", "-journal"):
                    f = self.db_path + suffix if suffix else self.db_path
                    if os.path.exists(f):
                        os.remove(f)
                # Issue 11 + Gate 2.5: 清理旧叙事历史并推进代际
                self.reset_narrative_history()

                # 重新打开
                self.db = GameDB(self.db_path)

                # 初始化王朝事件生成器
                try:
                    from engine.dynasty_events import reset_dynasty_event_generator
                    reset_dynasty_event_generator()
                except Exception:
                    pass

                # 调用引擎初始化（传递流式回调）
                init_data = init_world(self.db, self.api,
                                       narrative_stream_callback=narrative_stream_callback)

                # 序列化返回
                state = serialize_full_state(self.db)
                init_narrative = {
                    "national_events": init_data.get("national_events", []),
                    "family_events": init_data.get("family_events", []),
                    "npc_updates": init_data.get("npc_updates", []),
                    "initial_narrative": init_data.get("initial_narrative", ""),
                }
                # 缓存 init_narrative，SSE 断连恢复时可取回
                self._last_init_narrative = init_narrative
                return {
                    "state": state,
                    "init_narrative": init_narrative,
                    "narrative_epoch": self.narrative_epoch,
                }
            finally:
                self._busy = False

    def new_game_streaming(self):
        """
        流式新游戏创建 — 生成器，yield (event_type, data) 元组。
        心跳每 3 秒发送一次，防止手机端连接被运营商代理断开。
        支持流式叙事事件推送（narrative_event）。
        """
        import queue

        progress_queue = queue.Queue()
        _stream_start = time.time()

        def on_progress(call_type):
            elapsed = time.time() - _stream_start
            label = self._STAGE_LABELS.get(call_type, f"处理中（{call_type}）…")
            progress_queue.put(("stage", {
                "stage": call_type,
                "message": label,
                "elapsed": round(elapsed, 1),
            }))

        def on_narrative_event(field, event_data):
            """流式叙事事件回调"""
            try:
                from engine.turn_executor import fix_common_terminology
                for text_key in ("title", "description", "consequences", "event"):
                    if text_key in event_data and isinstance(event_data[text_key], str):
                        event_data[text_key] = fix_common_terminology(event_data[text_key])
            except Exception:
                pass
            progress_queue.put(("narrative_event", {
                "field": field,
                "event": event_data,
            }))

        if self.api:
            self.api._progress_callback = on_progress

        result_holder = [None]
        error_holder = [None]

        def run_init():
            try:
                result_holder[0] = self.new_game(
                    narrative_stream_callback=on_narrative_event,
                )
            except Exception as e:
                error_holder[0] = str(e)
            finally:
                if self.api:
                    self.api._progress_callback = None
                progress_queue.put(("done", None))

        import threading
        t = threading.Thread(target=run_init, daemon=True)
        t.start()

        while True:
            try:
                event_type, data = progress_queue.get(timeout=3.0)
                if event_type == "done":
                    break
                yield event_type, data
            except queue.Empty:
                elapsed = time.time() - _stream_start
                yield "heartbeat", {"message": "正在生成游戏世界…", "elapsed": round(elapsed, 1)}

        if error_holder[0]:
            yield "error", {"detail": error_holder[0]}
        elif result_holder[0]:
            yield "complete", result_holder[0]
        else:
            yield "error", {"detail": "游戏创建未返回结果"}

    def submit_action(self, player_input: str, narrative_stream_callback=None,
                      pre_narrative_callback=None) -> dict:
        """
        提交玩家选择/指令 → 执行回合 → 返回结果。
        
        Args:
            player_input: 玩家输入（"A", "A+C", "拜访刘家" 等）
            narrative_stream_callback: 流式叙事事件回调（可选）
            pre_narrative_callback: 机械数据就绪回调（API 调用前触发）
        
        Returns:
            {
                "turn_result": {...回合结果...},
                "state": {...更新后的完整状态...},
            }
        """
        with self._lock:
            self._busy = True
            try:
                self._touch()

                # 加载王朝事件冷却
                try:
                    from engine.dynasty_events import get_dynasty_event_generator
                    dynasty_gen = get_dynasty_event_generator()
                    dynasty_gen.load_cooldowns_from_db(self.db)
                except Exception:
                    pass

                # 设置成本追踪
                current_turn = self.db.get_current_turn()
                self.api.set_current_turn(current_turn)

                # 防重复：记录本次 action 开始时的回合号
                self._last_action_turn = current_turn

                # 执行回合（传递流式回调）
                turn_result, narrative = execute_turn(
                    self.db, self.api, player_input,
                    narrative_stream_callback=narrative_stream_callback,
                    pre_narrative_callback=pre_narrative_callback,
                )

                # 序列化
                result = serialize_turn_result(turn_result, narrative)
                state = serialize_full_state(self.db)

                # 缓存回合结果，用于 SSE 断连恢复
                full_result = {
                    "turn_result": result,
                    "state": state,
                    "succession_trigger": turn_result.succession_trigger,
                }
                self._last_turn_result = full_result

                return full_result
            finally:
                self._busy = False

    def get_state(self) -> dict:
        """获取完整游戏状态快照"""
        self._touch()
        return serialize_full_state(self.db)

    def has_active_game(self) -> bool:
        """检查是否有进行中的游戏"""
        if not self.db:
            return False
        return not self.db.is_new_game()

    def get_init_narrative(self) -> dict | None:
        """获取缓存的 init_narrative（SSE 断连恢复用）"""
        return self._last_init_narrative

    def get_turn_result(self) -> dict | None:
        """获取缓存的最近回合结果（SSE 断连恢复用）"""
        return self._last_turn_result

    # ═══════════════════════════════════════
    # 状态查询（轻量级）
    # ═══════════════════════════════════════

    def get_meta(self) -> dict:
        self._touch()
        return serialize_game_meta(self.db)

    def get_protagonist(self) -> dict:
        self._touch()
        return serialize_protagonist(self.db)

    def get_dynasty(self) -> dict:
        self._touch()
        return serialize_dynasty(self.db)

    def get_family(self) -> dict:
        self._touch()
        return serialize_family(self.db)

    def get_options(self) -> dict:
        self._touch()
        return serialize_options(self.db)

    def get_npcs(self) -> list:
        self._touch()
        return serialize_npcs(self.db)

    def get_family_tree(self) -> list:
        self._touch()
        return serialize_family_tree(self.db)

    def get_generation_history(self) -> list:
        self._touch()
        return serialize_generation_history(self.db)

    def get_dynasty_events(self) -> list:
        self._touch()
        return serialize_dynasty_events(self.db)

    def get_relationships(self) -> list:
        self._touch()
        return serialize_relationships(self.db)

    # ═══════════════════════════════════════
    # 特殊操作
    # ═══════════════════════════════════════

    def designate_heir(self, child_id: int) -> dict:
        """指定继承人"""
        with self._lock:
            self._touch()
            from engine.succession import designate_heir
            ok, msg = designate_heir(self.db, child_id)
            return {"success": ok, "message": msg}

    def revoke_heir(self) -> dict:
        """取消继承人指定"""
        with self._lock:
            self._touch()
            from engine.succession import revoke_heir
            ok, msg = revoke_heir(self.db)
            return {"success": ok, "message": msg}

    def get_heir_candidates(self) -> list:
        """获取继承人候选列表"""
        self._touch()
        from engine.succession import get_heir_candidates
        return get_heir_candidates(self.db)

    def execute_succession(self, heir_child_id: int, cause: str) -> dict:
        """
        执行代际传承。
        
        Args:
            heir_child_id: 继承人的 child_id
            cause: 'death' 或 'abdication'
        
        Returns:
            {
                "succession_summary": {...},
                "narrative": {...},
                "state": {...新状态...},
            }
        """
        with self._lock:
            self._busy = True
            try:
                self._touch()
                succession_summary, narrative = handle_succession_turn(
                    self.db, self.api, heir_child_id, cause
                )
                
                if "error" in succession_summary:
                    return {"error": succession_summary["error"]}

                state = serialize_full_state(self.db)
                return {
                    "succession_summary": succession_summary,
                    "narrative": {
                        "national_events": narrative.get("national_events", []),
                        "family_events": narrative.get("family_events", []),
                        "npc_updates": narrative.get("npc_updates", []),
                    },
                    "state": state,
                }
            finally:
                self._busy = False

    def generate_succession_conflict(self, heir_child_id: int) -> dict:
        """生成传承冲突事件"""
        self._touch()
        from engine.succession import generate_succession_conflict, get_heir_candidates
        candidates = get_heir_candidates(self.db)
        if len(candidates) <= 1:
            return {"has_conflict": False}
        conflict = generate_succession_conflict(self.db, heir_child_id, candidates)
        return conflict or {"has_conflict": False}

    def resolve_succession_conflict(self, conflict: dict, strategy: str) -> dict:
        """解决传承冲突"""
        with self._lock:
            self._touch()
            from engine.succession import resolve_succession_conflict
            return resolve_succession_conflict(self.db, conflict, strategy)

    # ═══════════════════════════════════════
    # 成本追踪
    # ═══════════════════════════════════════

    def get_cost_summary(self) -> dict:
        """获取 API 成本摘要"""
        if self.api:
            return self.api.get_cost_summary()
        return {}

    # ═══════════════════════════════════════
    # SSE 流式回合执行
    # ═══════════════════════════════════════

    _STAGE_LABELS = {
        "narrative":   "正在生成叙事…",
        "correction":  "正在校验修正…",
        "npc_action":  "正在生成NPC行为…",
        "npc_gen":     "正在生成NPC…",
        "reasoning":   "正在推演局势…",
        "init":        "正在初始化世界…",
    }

    def submit_action_streaming(self, player_input: str):
        """
        流式执行回合 — 生成器，yield (event_type, data) 元组。
        
        event_type: "stage" | "narrative_event" | "complete" | "error" | "heartbeat"
        data: dict
        
        narrative_event: 流式叙事事件（API 生成过程中实时推送）
          data: {field: "national_events"|"family_events", event: {...}}
        
        用于 SSE 端点。
        """
        import queue
        progress_queue = queue.Queue()
        _stream_start = time.time()

        def on_progress(call_type):
            elapsed = time.time() - _stream_start
            label = self._STAGE_LABELS.get(call_type, f"处理中（{call_type}）…")
            progress_queue.put(("stage", {
                "stage": call_type,
                "message": label,
                "elapsed": round(elapsed, 1),
            }))

        def on_narrative_event(field, event_data):
            """流式叙事事件回调 — 在 API 流式输出过程中调用"""
            # 对事件文本做快速称谓修正
            try:
                from engine.turn_executor import fix_common_terminology
                for text_key in ("title", "description", "consequences", "event"):
                    if text_key in event_data and isinstance(event_data[text_key], str):
                        event_data[text_key] = fix_common_terminology(event_data[text_key])
            except Exception:
                pass
            progress_queue.put(("narrative_event", {
                "field": field,
                "event": event_data,
            }))

        def on_pre_narrative(turn_result, choice_title, categories):
            """机械数据就绪回调 — 在 API 调用前触发，立即推送给前端"""
            from server.serializers import serialize_turn_result
            # 构造预览数据（此时 narrative 尚未生成，传空 dict）
            preview = serialize_turn_result(turn_result, {})
            preview["choice_title"] = choice_title
            preview["categories"] = categories
            progress_queue.put(("turn_preview", preview))

        # 设置进度回调
        if self.api:
            self.api._progress_callback = on_progress

        # 在锁内执行（与 submit_action 互斥）
        result_holder = [None]
        error_holder = [None]

        def run_turn():
            try:
                result_holder[0] = self.submit_action(
                    player_input,
                    narrative_stream_callback=on_narrative_event,
                    pre_narrative_callback=on_pre_narrative,
                )
            except Exception as e:
                error_holder[0] = str(e)
            finally:
                if self.api:
                    self.api._progress_callback = None
                progress_queue.put(("done", None))

        import threading
        t = threading.Thread(target=run_turn, daemon=True)
        t.start()

        # Yield progress events until done
        while True:
            try:
                event_type, data = progress_queue.get(timeout=3.0)
                if event_type == "done":
                    break
                yield event_type, data
            except queue.Empty:
                # 发送心跳保持连接（含已用时间，前端可据此判断超时）
                elapsed = time.time() - _stream_start
                yield "heartbeat", {"message": "处理中…", "elapsed": round(elapsed, 1)}

        if error_holder[0]:
            yield "error", {"detail": error_holder[0]}
        elif result_holder[0]:
            yield "complete", result_holder[0]
        else:
            yield "error", {"detail": "回合执行未返回结果"}

    # ═══════════════════════════════════════
    # Issue 11: 叙事历史持久化
    # ═══════════════════════════════════════

    @property
    def _narrative_history_path(self) -> str:
        """叙事历史 JSON 文件路径（与数据库同目录）"""
        return self.db_path.replace('.db', '_narrative.json')

    def reset_narrative_history(self):
        """清空叙事历史并推进代际（新游戏 / 读档时调用）。

        代际推进后，前端旧页面携带的 epoch 会失配，其迟到的历史写入将被拒绝。
        """
        if os.path.exists(self._narrative_history_path):
            try:
                os.remove(self._narrative_history_path)
            except OSError as e:
                _log.warning(f"[WARN] Failed to remove narrative history: {e}")
        self._narrative_history = []
        self.narrative_epoch += 1

    def save_narrative_history(self, history: list, epoch: int = None) -> bool:
        """保存叙事历史到 JSON 文件。

        Args:
            history: 叙事历史条目列表
            epoch: 客户端写入时所属的代际号；为 None 时兼容旧客户端（不做校验）。
                与当前代际不一致说明该写入来自"换档前的旧页面"，直接拒绝，
                避免覆盖新载入存档的叙事历史。

        Returns:
            True 表示已写入；False 表示因代际过期被拒。
        """
        import json
        if epoch is not None and epoch != self.narrative_epoch:
            _log.info(
                f"  ⚠️ 拒绝过期的叙事历史写入：客户端 epoch={epoch}，"
                f"当前 epoch={self.narrative_epoch}（可能来自读档/新游戏前的旧页面）"
            )
            return False
        self._narrative_history = history
        try:
            with open(self._narrative_history_path, 'w', encoding='utf-8') as f:
                json.dump(history, f, ensure_ascii=False)
        except Exception as e:
            _log.warning(f"[WARN] Failed to save narrative history: {e}")
            return False
        return True

    def load_narrative_history(self) -> list:
        """从 JSON 文件加载叙事历史"""
        import json
        try:
            path = self._narrative_history_path
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    self._narrative_history = json.load(f)
                return self._narrative_history
        except Exception as e:
            _log.warning(f"[WARN] Failed to load narrative history: {e}")
        return []

    def get_narrative_history(self) -> list:
        """获取叙事历史（优先缓存，否则从文件加载）"""
        if self._narrative_history:
            return self._narrative_history
        return self.load_narrative_history()


# ═══════════════════════════════════════════
# 会话管理器（管理多个 GameSession）
# ═══════════════════════════════════════════

class SessionManager:
    """
    管理多个游戏会话。
    
    每个会话有独立的数据库文件（sessions/{id}/game.db）。
    支持会话超时清理。
    """

    def __init__(self, config: dict):
        self.config = config
        self.sessions: dict[str, GameSession] = {}
        self._lock = threading.Lock()
        
        # Web 数据根目录：config.server.web_data_dir（默认 "data"）
        server_config = config.get("server", {})
        web_data_dir = server_config.get("web_data_dir", "data")
        self.sessions_dir = os.path.join(_project_root, web_data_dir, "sessions")
        os.makedirs(self.sessions_dir, exist_ok=True)
        
        self.timeout = server_config.get("session_timeout_minutes", 120) * 60
        self.max_sessions = server_config.get("max_sessions", 10)

    def create_session(self) -> GameSession:
        """创建新会话"""
        with self._lock:
            # 清理过期会话
            self._cleanup_expired()
            
            if len(self.sessions) >= self.max_sessions:
                # 移除最旧的会话
                oldest_id = min(self.sessions, key=lambda k: self.sessions[k].last_active)
                self._remove_session(oldest_id)
            
            session_id = uuid.uuid4().hex[:12]
            session_dir = os.path.join(self.sessions_dir, session_id)
            os.makedirs(session_dir, exist_ok=True)
            db_path = os.path.join(session_dir, "game.db")

            session = GameSession(session_id, db_path, self.config)
            session.initialize()
            self.sessions[session_id] = session
            
            return session

    def get_session(self, session_id: str) -> GameSession | None:
        """获取现有会话"""
        session = self.sessions.get(session_id)
        if session:
            session.last_active = time.time()
        return session

    def get_or_create_default(self) -> GameSession:
        """
        获取默认会话（单用户模式）。
        
        开发阶段简化：只维护一个 'default' 会话。
        数据库放在 sessions/default/ 目录下，避免 narrative.json 等文件污染项目根。
        """
        session = self.sessions.get("default")
        if session:
            session.last_active = time.time()
            return session
        
        # 创建默认会话目录
        default_dir = os.path.join(self.sessions_dir, "default")
        os.makedirs(default_dir, exist_ok=True)
        db_path = os.path.join(default_dir, "game.db")
        
        # 兼容：如果旧的 game.db 在项目根，迁移过来
        game_config = self.config.get("game", {})
        old_db_path = os.path.join(_project_root, game_config.get("db_path", "game.db"))
        if os.path.exists(old_db_path) and not os.path.exists(db_path):
            import shutil
            shutil.copy2(old_db_path, db_path)
            # 同时迁移 narrative.json（如果存在）
            old_narrative = old_db_path.replace('.db', '_narrative.json')
            new_narrative = db_path.replace('.db', '_narrative.json')
            if os.path.exists(old_narrative) and not os.path.exists(new_narrative):
                shutil.copy2(old_narrative, new_narrative)
            # 清理旧文件（迁移完成后删除项目根的残留）
            try:
                if os.path.exists(old_narrative):
                    os.remove(old_narrative)
                # 不删除 old_db_path 本身，留作备份
            except OSError:
                pass
        
        # 额外清理：如果项目根有孤立的 narrative.json 但 sessions 目录已有数据
        root_narrative = os.path.join(_project_root, "game_narrative.json")
        if os.path.exists(root_narrative) and os.path.exists(db_path):
            try:
                os.remove(root_narrative)
            except OSError:
                pass
        
        session = GameSession("default", db_path, self.config)
        session.initialize()
        self.sessions["default"] = session
        return session

    def get_or_create_user_session(self, user_id: str) -> GameSession:
        """
        获取指定用户的游戏会话（用户隔离模式）。
        
        每个用户独享一个会话，数据存储在 sessions/{user_id}/ 下。
        user_id 应已通过 sanitize_user_id() 安全化处理。
        """
        # 'default' 用户走原有逻辑（兼容开发模式）
        if user_id == "default":
            return self.get_or_create_default()

        session = self.sessions.get(user_id)
        if session:
            session.last_active = time.time()
            return session

        # 清理过期会话（为新用户腾出空间）
        with self._lock:
            self._cleanup_expired()

            if len(self.sessions) >= self.max_sessions:
                # 移除最旧的非 default 会话
                candidates = {
                    k: v for k, v in self.sessions.items() if k != "default"
                }
                if candidates:
                    oldest_id = min(candidates, key=lambda k: candidates[k].last_active)
                    self._remove_session(oldest_id)

        # 创建用户专属会话目录
        user_dir = os.path.join(self.sessions_dir, user_id)
        os.makedirs(user_dir, exist_ok=True)
        db_path = os.path.join(user_dir, "game.db")

        session = GameSession(user_id, db_path, self.config)
        session.initialize()
        # Restore narrative history if user is returning after eviction
        session.load_narrative_history()
        self.sessions[user_id] = session
        return session

    def _remove_session(self, session_id: str):
        """从内存中移除会话"""
        session = self.sessions.pop(session_id, None)
        if session:
            session.close()
            for old_db in getattr(session, '_old_dbs', []):
                try:
                    old_db.close()
                except Exception:
                    pass

    def _cleanup_expired(self):
        """清理过期会话"""
        now = time.time()
        expired = [
            sid for sid, s in self.sessions.items()
            if (now - s.last_active) > self.timeout and sid != "default"
        ]
        for sid in expired:
            self._remove_session(sid)

    def close_all(self):
        """关闭所有会话"""
        for session in self.sessions.values():
            session.close()
        self.sessions.clear()
