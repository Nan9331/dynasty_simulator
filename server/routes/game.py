"""
游戏控制路由 — /api/game/*

核心端点：
  POST /api/game/new          新游戏
  POST /api/game/action        提交选择
  GET  /api/game/state         完整状态
  GET  /api/game/protagonist   主角面板
  GET  /api/game/family        家族/后宅
  GET  /api/game/dynasty       王朝概况
  GET  /api/game/options       当前选项
  GET  /api/game/tree          族谱
  GET  /api/game/history       历代家主
  GET  /api/game/dynasty-events 王朝事件年表
  GET  /api/game/npcs          NPC 列表
  GET  /api/game/relationships 关系网
  GET  /api/game/cost          API 成本
  POST /api/game/heir          指定继承人
  POST /api/game/heir/revoke   取消继承人
  GET  /api/game/heir/candidates 继承人候选
  POST /api/game/succession    执行传承
  POST /api/game/succession/conflict     生成传承冲突
  POST /api/game/succession/resolve      解决传承冲突
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
import json
import asyncio
import threading

router = APIRouter(prefix="/api/game", tags=["game"])


# ── 请求体模型 ──

class ActionRequest(BaseModel):
    input: str  # 玩家输入（"A", "A+C", "拜访刘家" 等）
    expected_turn: Optional[int] = None  # 防重复执行：客户端当前回合数


class HeirRequest(BaseModel):
    child_id: int


class SuccessionRequest(BaseModel):
    heir_child_id: int
    cause: str = "abdication"  # 'death' 或 'abdication'


class ConflictRequest(BaseModel):
    heir_child_id: int


class ResolveConflictRequest(BaseModel):
    conflict: dict
    strategy: str  # 'negotiate', 'suppress', 'outsmart', 'yield'


class NarrativeHistoryRequest(BaseModel):
    history: list  # 叙事历史条目列表
    epoch: Optional[int] = None  # Gate 2.5: 客户端所属代际；过期写入会被拒绝


# ── 辅助函数 ──

def _get_session(request: Request):
    """从请求中获取游戏会话（按 user_id 隔离）"""
    session_manager = request.app.state.session_manager
    user_id = getattr(request.state, "user_id", "default")
    session = session_manager.get_or_create_user_session(user_id)
    if not session or not session.db:
        raise HTTPException(status_code=500, detail="游戏会话未初始化")
    return session


def _sync_gen_to_async_queue(sync_gen_fn):
    """
    将同步生成器桥接到 asyncio.Queue。
    
    在独立线程中运行同步生成器，通过 asyncio.Queue 传递事件到异步事件循环。
    这样 progress_queue.get(timeout=3.0) 的阻塞不会冻结 asyncio 事件循环，
    心跳能及时写入 socket，其他请求（/check, /state）也不会被挂起。
    """
    loop = asyncio.get_running_loop()
    async_queue = asyncio.Queue()

    def _worker():
        try:
            gen = sync_gen_fn()
            for event_type, data in gen:
                loop.call_soon_threadsafe(async_queue.put_nowait, (event_type, data))
        except Exception as e:
            loop.call_soon_threadsafe(
                async_queue.put_nowait, ("error", {"detail": str(e)})
            )
        finally:
            loop.call_soon_threadsafe(async_queue.put_nowait, None)  # sentinel

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return async_queue


# ═══════════════════════════════════════════
# 游戏控制
# ═══════════════════════════════════════════

@router.post("/new")
async def new_game(request: Request):
    """开始新游戏"""
    session = _get_session(request)
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中，请稍后")
    try:
        result = await asyncio.to_thread(session.new_game)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"新游戏创建失败：{str(e)}")


@router.post("/new/stream")
async def new_game_stream(request: Request):
    """流式创建新游戏 — SSE，心跳保持手机端连接"""
    session = _get_session(request)
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中，请稍后")

    # 桥接：同步生成器 → asyncio.Queue（不阻塞事件循环）
    async_queue = _sync_gen_to_async_queue(session.new_game_streaming)

    async def event_generator():
        yield "retry: 3000\n\n"
        while True:
            try:
                item = await asyncio.wait_for(async_queue.get(), timeout=120.0)
            except asyncio.TimeoutError:
                yield f"event: error\ndata: {{\"detail\":\"服务器处理超时\"}}\n\n"
                break

            if item is None:  # sentinel — 生成器结束
                break

            event_type, data = item
            payload = json.dumps(data, ensure_ascii=False) if data else "{}"
            yield f"event: {event_type}\ndata: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Content-Type": "text/event-stream; charset=utf-8",
        },
    )


@router.post("/action")
async def submit_action(body: ActionRequest, request: Request):
    """提交玩家选择/指令"""
    session = _get_session(request)
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中，请稍后")
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏，请先创建新游戏")

    current = session.db.get_current_turn()

    # ── 防重复执行（双层保护） ──
    if body.expected_turn is not None:
        # 新版客户端：显式传入 expected_turn，直接比较
        if current > body.expected_turn:
            from server.serializers import serialize_full_state
            return {
                "turn_result": None,
                "state": serialize_full_state(session.db),
                "recovered": True,
                "succession_trigger": None,
            }
    else:
        # 旧版客户端未发送 expected_turn ——
        # 检查是否已有流式请求推进了回合（浏览器缓存旧 JS 导致双请求）
        last = getattr(session, '_last_action_turn', None)
        if last is not None and current > last:
            from server.serializers import serialize_full_state
            import logging
            logging.getLogger("dynasty").warning(
                f"⚠️ 防重复拦截：非流式请求无 expected_turn，"
                f"当前回合 {current} > 上次 action 回合 {last}，返回缓存状态"
            )
            return {
                "turn_result": None,
                "state": serialize_full_state(session.db),
                "recovered": True,
                "succession_trigger": None,
            }

    try:
        result = await asyncio.to_thread(session.submit_action, body.input)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"回合执行失败：{str(e)}")


@router.post("/action/stream")
async def submit_action_stream(body: ActionRequest, request: Request):
    """
    SSE 流式提交玩家选择/指令。
    
    返回 text/event-stream，每个事件格式：
      event: stage|complete|error|heartbeat
      data: JSON
    
    前端用 fetch + ReadableStream 处理。
    """
    session = _get_session(request)
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中，请稍后")
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏，请先创建新游戏")

    # 防重复执行：如果客户端传了 expected_turn，检查是否匹配
    if body.expected_turn is not None:
        current = session.db.get_current_turn()
        if current > body.expected_turn:
            from server.serializers import serialize_full_state
            result = {
                "turn_result": None,
                "state": serialize_full_state(session.db),
                "recovered": True,
                "succession_trigger": None,
            }
            async def already_done():
                payload = json.dumps(result, ensure_ascii=False)
                yield f"event: complete\ndata: {payload}\n\n"
            return StreamingResponse(
                already_done(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
            )
    else:
        # 旧版客户端未发送 expected_turn — 用 _last_action_turn 防重复
        current = session.db.get_current_turn()
        last = getattr(session, '_last_action_turn', None)
        if last is not None and current > last:
            from server.serializers import serialize_full_state
            import logging
            logging.getLogger("dynasty").warning(
                f"⚠️ 防重复拦截（流式）：请求无 expected_turn，"
                f"当前回合 {current} > 上次 action 回合 {last}，返回缓存状态"
            )
            result = {
                "turn_result": None,
                "state": serialize_full_state(session.db),
                "recovered": True,
                "succession_trigger": None,
            }
            async def already_done_dedup():
                payload = json.dumps(result, ensure_ascii=False)
                yield f"event: complete\ndata: {payload}\n\n"
            return StreamingResponse(
                already_done_dedup(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
            )

    async def event_generator():
        # 桥接：同步生成器 → asyncio.Queue（不阻塞事件循环）
        player_input = body.input
        async_queue = _sync_gen_to_async_queue(
            lambda: session.submit_action_streaming(player_input)
        )

        # SSE 重连建议：如果连接断开，客户端可在 3 秒后重连
        yield "retry: 3000\n\n"
        
        while True:
            try:
                item = await asyncio.wait_for(async_queue.get(), timeout=180.0)
            except asyncio.TimeoutError:
                yield f"event: error\ndata: {{\"detail\":\"回合执行超时\"}}\n\n"
                break

            if item is None:
                break

            event_type, data = item
            payload = json.dumps(data, ensure_ascii=False) if data else "{}"
            yield f"event: {event_type}\ndata: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Content-Type": "text/event-stream; charset=utf-8",
        },
    )


@router.get("/state")
async def get_state(request: Request):
    """获取完整游戏状态"""
    session = _get_session(request)
    if not session.has_active_game():
        return {"has_game": False}
    return {"has_game": True, "state": session.get_state()}


@router.get("/check")
async def check_game(request: Request):
    """检查是否有进行中的游戏"""
    session = _get_session(request)
    return {"has_game": session.has_active_game(), "busy": session.is_busy}


@router.get("/init-narrative")
async def get_init_narrative(request: Request):
    """获取缓存的 init_narrative（SSE 断连恢复用）"""
    session = _get_session(request)
    narrative = session.get_init_narrative()
    return {"init_narrative": narrative}


@router.get("/turn-result")
async def get_turn_result(request: Request):
    """获取缓存的最近回合结果（SSE 断连恢复用）"""
    session = _get_session(request)
    result = session.get_turn_result()
    return result or {"turn_result": None, "state": None}


# ═══════════════════════════════════════════
# 状态查询（轻量级）
# ═══════════════════════════════════════════

@router.get("/protagonist")
async def get_protagonist(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_protagonist()


@router.get("/dynasty")
async def get_dynasty(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_dynasty()


@router.get("/family")
async def get_family(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_family()


@router.get("/options")
async def get_options(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_options()


@router.get("/npcs")
async def get_npcs(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_npcs()


@router.get("/tree")
async def get_family_tree(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_family_tree()


@router.get("/history")
async def get_generation_history(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_generation_history()


@router.get("/dynasty-events")
async def get_dynasty_events(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_dynasty_events()


@router.get("/relationships")
async def get_relationships(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.get_relationships()


@router.get("/cost")
async def get_cost(request: Request):
    session = _get_session(request)
    return session.get_cost_summary()


# ═══════════════════════════════════════════
# 叙事历史持久化（Issue 11）
# ═══════════════════════════════════════════

@router.get("/narrative-history")
async def get_narrative_history(request: Request):
    """获取叙事历史（含代际号，客户端保存时需带回）"""
    session = _get_session(request)
    return {
        "history": session.get_narrative_history(),
        "epoch": getattr(session, "narrative_epoch", 0),
    }


@router.post("/narrative-history")
async def save_narrative_history(body: NarrativeHistoryRequest, request: Request):
    """保存叙事历史；代际过期（读档/新游戏前的旧页面）时拒绝写入"""
    session = _get_session(request)
    saved = session.save_narrative_history(body.history, body.epoch)
    return {
        "success": saved,
        "stale": not saved,
        "epoch": getattr(session, "narrative_epoch", 0),
    }


# ═══════════════════════════════════════════
# 继承人 / 传承
# ═══════════════════════════════════════════

@router.get("/heir/candidates")
async def get_heir_candidates(request: Request):
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return {"candidates": session.get_heir_candidates()}


@router.post("/heir")
async def designate_heir(body: HeirRequest, request: Request):
    """指定继承人"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.designate_heir(body.child_id)


@router.post("/heir/revoke")
async def revoke_heir(request: Request):
    """取消继承人指定"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.revoke_heir()


@router.post("/succession")
async def execute_succession(body: SuccessionRequest, request: Request):
    """执行代际传承"""
    session = _get_session(request)
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中")
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    try:
        result = await asyncio.to_thread(
            session.execute_succession, body.heir_child_id, body.cause
        )
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"传承执行失败：{str(e)}")


@router.post("/succession/conflict")
async def generate_conflict(body: ConflictRequest, request: Request):
    """生成传承冲突事件"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.generate_succession_conflict(body.heir_child_id)


@router.post("/succession/resolve")
async def resolve_conflict(body: ResolveConflictRequest, request: Request):
    """解决传承冲突"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    return session.resolve_succession_conflict(body.conflict, body.strategy)
