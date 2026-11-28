"""
调试路由 — /api/debug/*（仅开发模式）

  POST /api/debug/advance-turns   快进N回合
  POST /api/debug/set-stat        修改属性
  POST /api/debug/trigger-event   强制触发事件
  GET  /api/debug/db-dump         导出数据库
"""

import json
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/debug", tags=["debug"])


class AdvanceTurnsRequest(BaseModel):
    count: int = 5
    auto_choice: str = "A"  # 每回合自动选择


class SetStatRequest(BaseModel):
    target: str = "protagonist"  # 'protagonist' | 'spouse:{id}' | 'child:{id}'
    field: str = ""              # 字段名（如 'health', 'silver', 'intelligence'）
    value: float = 0


class TriggerEventRequest(BaseModel):
    event_type: str = ""  # 'death', 'war', 'disaster', 'succession' 等


def _get_session(request: Request):
    session_manager = request.app.state.session_manager
    session = session_manager.get_or_create_default()
    if not session or not session.db:
        raise HTTPException(status_code=500, detail="游戏会话未初始化")
    return session


@router.post("/advance-turns")
async def advance_turns(body: AdvanceTurnsRequest, request: Request):
    """
    快进 N 回合（每回合自动选择指定选项）。
    用于快速推进到传承阶段进行测试。
    """
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    if session.is_busy:
        raise HTTPException(status_code=409, detail="游戏正在处理中")
    
    results = []
    for i in range(body.count):
        try:
            result = session.submit_action(body.auto_choice)
            meta = session.get_meta()
            summary = {
                "turn": meta["current_turn"] - 1,  # submit_action 已推进
                "season": meta["current_season"],
                "year_display": meta["current_year_display"],
                "silver": session.get_protagonist().get("silver", 0),
                "health": session.get_protagonist().get("health", 0),
                "succession_trigger": result.get("succession_trigger", ""),
            }
            results.append(summary)
            
            # 如果触发传承，提前终止
            if result.get("succession_trigger") == "death":
                results.append({"message": "⚠ 主角死亡，传承触发，快进终止"})
                break
        except Exception as e:
            results.append({"error": f"第{i+1}回合失败：{str(e)}"})
            break
    
    from server.serializers import serialize_full_state
    state = serialize_full_state(session.db)
    
    return {
        "turns_completed": len(results),
        "results": results,
        "state": state,
    }


@router.post("/set-stat")
async def set_stat(body: SetStatRequest, request: Request):
    """直接修改数值（调试用）"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    
    db = session.db
    
    if body.target == "protagonist":
        # 允许修改的字段白名单
        allowed = {
            "health", "silver", "age",
            "appearance", "intelligence", "leadership", "martial", "worldliness",
            "reputation", "power",
        }
        if body.field not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"不允许修改字段 '{body.field}'，允许的字段：{', '.join(sorted(allowed))}"
            )
        
        if body.field in ("health", "age"):
            db.update_protagonist(**{body.field: int(body.value)})
        elif body.field == "silver":
            db.update_protagonist(silver=body.value)
        else:
            db.update_protagonist(**{body.field: int(body.value)})
        
        db.conn.commit()
        return {
            "success": True,
            "message": f"主角 {body.field} 已设置为 {body.value}",
            "protagonist": session.get_protagonist(),
        }
    
    elif body.target.startswith("spouse:"):
        spouse_id = int(body.target.split(":")[1])
        allowed = {"affection", "blackening", "health"}
        if body.field not in allowed:
            raise HTTPException(status_code=400, detail=f"不允许修改字段 '{body.field}'")
        db.update_spouse(spouse_id, **{body.field: int(body.value)})
        db.conn.commit()
        return {"success": True, "message": f"夫侍#{spouse_id} {body.field} = {body.value}"}
    
    else:
        raise HTTPException(status_code=400, detail=f"不支持的目标：{body.target}")


@router.post("/trigger-event")
async def trigger_event(body: TriggerEventRequest, request: Request):
    """强制触发特定事件（调试用）"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    
    db = session.db
    
    if body.event_type == "death":
        # 将主角健康设为0，下次执行回合时会触发传承
        db.update_protagonist(health=0)
        db.conn.commit()
        return {"success": True, "message": "主角健康已设为0，下次提交选择时将触发传承"}
    
    elif body.event_type == "low_health":
        db.update_protagonist(health=15)
        db.conn.commit()
        return {"success": True, "message": "主角健康已设为15（健康危机）"}
    
    elif body.event_type == "rich":
        db.update_protagonist(silver=5000)
        db.conn.commit()
        return {"success": True, "message": "主角银两已设为5000"}
    
    elif body.event_type == "poor":
        db.update_protagonist(silver=0)
        db.conn.commit()
        return {"success": True, "message": "主角银两已设为0（经济危机）"}
    
    elif body.event_type == "old_age":
        db.update_protagonist(age=65)
        db.conn.commit()
        return {"success": True, "message": "主角年龄已设为65（退位年龄）"}
    
    elif body.event_type == "harem_crisis":
        db.update_household(stability=20)
        db.conn.commit()
        return {"success": True, "message": "后宅稳定度已设为20（后宅危机）"}
    
    else:
        return {
            "success": False,
            "message": f"未知事件类型：{body.event_type}",
            "available": ["death", "low_health", "rich", "poor", "old_age", "harem_crisis"],
        }


@router.get("/db-dump")
async def db_dump(request: Request):
    """导出当前数据库关键表为 JSON"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    
    from server.serializers import serialize_full_state
    state = serialize_full_state(session.db)
    
    # 补充事件日志
    db = session.db
    events = db.get_recent_events(last_n_turns=10)
    state["recent_events"] = [
        {
            "turn": e.turn,
            "type": e.event_type,
            "title": e.title,
            "description": e.description[:200],
        }
        for e in events
    ]
    
    # 补充剧情线
    all_plotlines = db.get_all_plotlines(limit=20)
    state["all_plotlines"] = [
        {
            "id": p.id,
            "title": p.title,
            "status": p.status,
            "priority": p.priority,
            "description": p.description[:100],
        }
        for p in all_plotlines
    ]
    
    return state
