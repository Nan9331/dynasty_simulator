"""
存档管理路由 — /api/saves/*

  GET    /api/saves              存档列表
  POST   /api/saves              创建存档
  POST   /api/saves/{name}/load  读取存档
  POST   /api/saves/{name}/rename 重命名存档
  DELETE /api/saves/{name}       删除存档
"""

import glob
import os
import shutil
import time
import logging


_log = logging.getLogger(__name__)

from pathlib import Path
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/saves", tags=["saves"])


class SaveRequest(BaseModel):
    name: Optional[str] = None  # 存档名（不含 .db 后缀），默认自动生成


class RenameRequest(BaseModel):
    new_name: str


def _format_year_cn(year: int) -> str:
    """将年份数字转为中文：1→元年，26→二十六年"""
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
    return f"{year}年"


def _get_saves_dir(request: Request) -> str:
    config = request.app.state.config
    # __file__ = server/routes/saves.py → 往上3级到项目根目录
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    user_id = getattr(request.state, "user_id", "default")
    # Web 存档使用 web_data_dir/saves/{user_id}/（与 CLI 的 saves/ 分离）
    web_data_dir = config.get("server", {}).get("web_data_dir", "data")
    saves_dir = os.path.join(project_root, web_data_dir, "saves", user_id)
    os.makedirs(saves_dir, exist_ok=True)
    return saves_dir


def _get_session(request: Request):
    session_manager = request.app.state.session_manager
    user_id = getattr(request.state, "user_id", "default")
    session = session_manager.get_or_create_user_session(user_id)
    if not session or not session.db:
        raise HTTPException(status_code=500, detail="游戏会话未初始化")
    return session


# ═══════════════════════════════════════════
# 存档 / 读档竞态处理（Gate 2，恢复 b289a3d 的设计）
# ═══════════════════════════════════════════
# 问题：回合执行中读档若直接 close(db) 并删除 WAL，会让回合线程操作已关闭的连接/不存在的文件，
# 触发 SIGSEGV；回合中存档若做 WAL checkpoint，会与回合线程的并发写入冲突。
# 方案：忙碌时用 rename（inode 语义）切换数据库文件——旧回合线程继续写旧 inode，
# 新连接访问新文件；空闲时才 close + 删除旧文件。

_DB_SIDECARS = ("-wal", "-shm", "-journal")
_OLD_DB_TAG = ".old_"
_NARRATIVE_SUFFIX = "_narrative.json"


def _narrative_path(db_path: str) -> str:
    """由 .db 路径推导叙事历史 JSON 路径。"""
    return db_path.replace(".db", _NARRATIVE_SUFFIX)


def _cleanup_old_db_files(db_path: str) -> None:
    """清理此前忙碌读档留下的 .old_* 孤儿文件。"""
    parent = os.path.dirname(db_path) or "."
    pattern = os.path.join(parent, os.path.basename(db_path) + _OLD_DB_TAG + "*")
    for old_file in glob.glob(pattern):
        try:
            os.remove(old_file)
        except OSError:
            pass


def _wal_checkpoint_if_idle(session) -> None:
    """空闲时 checkpoint WAL，保证存档包含已提交数据；忙碌时跳过，避免并发写冲突。"""
    if session.is_busy:
        _log.info("  ℹ️ 回合进行中，跳过 WAL checkpoint（存档可能不含本回合结果）")
        return
    try:
        session.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception as e:
        _log.info(f"  ℹ️ WAL checkpoint 跳过：{e}")


def _copy_db_with_sidecars(src_db: str, dst_db: str) -> None:
    """复制数据库主文件及 WAL/SHM 附属文件。"""
    shutil.copy2(src_db, dst_db)
    for suffix in ("-wal", "-shm"):
        src = src_db + suffix
        if os.path.exists(src):
            shutil.copy2(src, dst_db + suffix)


def _snapshot_session_db(session, dest_db: str) -> None:
    """把当前会话数据库（含叙事历史）快照到存档路径。"""
    _wal_checkpoint_if_idle(session)
    shutil.copy2(session.db_path, dest_db)
    narrative_src = _narrative_path(session.db_path)
    if os.path.exists(narrative_src):
        shutil.copy2(narrative_src, _narrative_path(dest_db))


def _replace_session_db(session, save_db: str) -> None:
    """用存档替换会话数据库（竞态安全）。

    实现分两步，先暂存后替换——复制失败（如磁盘满）时不会破坏当前会话：
    1. 把存档复制到 `<db>.incoming` 暂存路径；
    2. 忙碌（回合线程正在使用旧连接）时 rename 旧文件再替换（旧连接继续指向旧 inode）；
       空闲时先关闭旧连接，再删除旧文件并替换。

    忙碌路径保留旧 db 对象到 `session._old_dbs`，防止回合线程仍在使用时被 GC。
    """
    from engine.database import GameDB

    _cleanup_old_db_files(session.db_path)
    was_busy = session.is_busy

    incoming = session.db_path + ".incoming"
    incoming_narrative = _narrative_path(incoming)
    incoming_sidecars = [incoming + suffix for suffix in ("-wal", "-shm")]

    # Step 1: 暂存（失败则直接抛出，现有会话保持原样）
    _copy_db_with_sidecars(save_db, incoming)
    save_narrative = _narrative_path(save_db)
    if os.path.exists(save_narrative):
        shutil.copy2(save_narrative, incoming_narrative)

    try:
        # Step 2: 切换
        old_db = None
        if was_busy:
            old_tag = f"{_OLD_DB_TAG}{int(time.time() * 1000)}"
            for suffix in ("",) + _DB_SIDECARS:
                src = session.db_path + suffix
                if os.path.exists(src):
                    os.rename(src, session.db_path + old_tag + suffix)
            old_narrative = _narrative_path(session.db_path)
            if os.path.exists(old_narrative):
                os.rename(old_narrative, _narrative_path(session.db_path + old_tag))
            old_db = session.db
        else:
            if session.db:
                session.db.close()
                session.db = None
            for suffix in _DB_SIDECARS:
                stale = session.db_path + suffix
                if os.path.exists(stale):
                    os.remove(stale)

        os.replace(incoming, session.db_path)
        for suffix in ("-wal", "-shm"):
            staged, target = incoming + suffix, session.db_path + suffix
            if os.path.exists(staged):
                os.replace(staged, target)
            elif os.path.exists(target):
                os.remove(target)

        session.db = GameDB(session.db_path)

        if was_busy:
            if not hasattr(session, "_old_dbs") or session._old_dbs is None:
                session._old_dbs = []
            session._old_dbs.append(old_db)
            session._busy = False  # 新档立即可用；旧回合线程在旧文件上继续收尾
            _log.info("  🔄 忙碌中读档：已用 rename 语义切换数据库（旧回合继续写旧文件）")
        else:
            _log.info("  💾 空闲读档：已关闭旧连接并替换数据库文件")

        # 叙事历史同步
        dest_narrative = _narrative_path(session.db_path)
        if os.path.exists(incoming_narrative):
            os.replace(incoming_narrative, dest_narrative)
            session.load_narrative_history()
        else:
            if os.path.exists(dest_narrative):
                os.remove(dest_narrative)
            session._narrative_history = []

        # Gate 2.5: 读档改变了"叙事历史归属"，推进代际；
        # 旧页面携带旧 epoch 的迟发写入会被 GameSession.save_narrative_history 拒绝
        session.narrative_epoch = getattr(session, "narrative_epoch", 0) + 1
    finally:
        # 清理可能残留的暂存文件
        for path in [incoming] + incoming_sidecars + [incoming_narrative]:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


@router.get("")
async def list_saves(request: Request):
    """列出所有存档"""
    saves_dir = _get_saves_dir(request)
    saves = sorted(Path(saves_dir).glob("*.db"))
    
    result = []
    for save in saves:
        stat = save.stat()
        result.append({
            "name": save.stem,
            "filename": save.name,
            "size_kb": round(stat.st_size / 1024, 1),
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        })
    
    return {"saves": result}


@router.post("")
async def create_save(body: SaveRequest, request: Request):
    """创建存档"""
    session = _get_session(request)
    if not session.has_active_game():
        raise HTTPException(status_code=400, detail="没有进行中的游戏")
    
    saves_dir = _get_saves_dir(request)
    
    if body.name:
        save_name = body.name
    else:
        # P4-B fix#7: 智能默认名称 — 国号_年号中文年_主角名_时间戳
        save_name = None
        try:
            meta = session.db.get_game_meta()
            protag = session.db.get_protagonist()
            parts = []
            if meta and meta.dynasty_name:
                parts.append(meta.dynasty_name)
            if meta and meta.era_name and meta.current_year:
                parts.append(f"{meta.era_name}{_format_year_cn(meta.current_year)}")
            if protag and protag.name:
                parts.append(protag.name)
            if parts:
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                save_name = "_".join(parts) + f"_{ts}"
        except Exception as e:
            _log.warning(f"  ⚠️ 智能存档命名失败，回退默认：{e}")
        if not save_name:
            save_name = datetime.now().strftime("save_%Y%m%d_%H%M%S")
    
    # 安全文件名
    safe_name = "".join(c for c in save_name if c.isalnum() or c in "_-")
    if not safe_name:
        safe_name = "save"
    
    dest = os.path.join(saves_dir, f"{safe_name}.db")
    
    try:
        _snapshot_session_db(session, dest)
        return {
            "success": True,
            "message": f"已存档：{safe_name}",
            "name": safe_name,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"存档失败：{str(e)}")


@router.post("/{name}/load")
async def load_save(name: str, request: Request):
    """读取存档"""
    session = _get_session(request)
    saves_dir = _get_saves_dir(request)
    
    save_path = os.path.join(saves_dir, f"{name}.db")
    if not os.path.exists(save_path):
        raise HTTPException(status_code=404, detail=f"存档 {name} 不存在")
    
    try:
        # 竞态安全地替换会话数据库（忙碌时用 rename 语义，不 close 旧连接）
        _replace_session_db(session, save_path)

        # 重新加载王朝事件
        try:
            from engine.dynasty_events import get_dynasty_event_generator
            gen = get_dynasty_event_generator()
            gen.load_cooldowns_from_db(session.db)
        except Exception:
            pass
        
        from server.serializers import serialize_full_state
        state = serialize_full_state(session.db)
        
        return {
            "success": True,
            "message": f"已加载存档 {name}",
            "state": state,
            "narrative_epoch": getattr(session, "narrative_epoch", 0),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取存档失败：{str(e)}")


@router.delete("/{name}")
async def delete_save(name: str, request: Request):
    """删除存档"""
    saves_dir = _get_saves_dir(request)
    save_path = os.path.join(saves_dir, f"{name}.db")
    
    if not os.path.exists(save_path):
        raise HTTPException(status_code=404, detail=f"存档 {name} 不存在")
    
    try:
        os.remove(save_path)
        # 删除附属文件
        for suffix in ("-wal", "-shm", "-journal"):
            f = save_path + suffix
            if os.path.exists(f):
                os.remove(f)
        # Issue 11: 删除叙事历史 JSON
        narrative_path = save_path.replace('.db', '_narrative.json')
        if os.path.exists(narrative_path):
            os.remove(narrative_path)
        
        return {"success": True, "message": f"已删除存档 {name}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除失败：{str(e)}")


@router.post("/{name}/rename")
async def rename_save(name: str, body: RenameRequest, request: Request):
    """重命名存档"""
    saves_dir = _get_saves_dir(request)
    
    old_path = os.path.join(saves_dir, f"{name}.db")
    if not os.path.exists(old_path):
        raise HTTPException(status_code=404, detail=f"存档 {name} 不存在")
    
    new_name = body.new_name.strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="新名称不能为空")
    
    safe_new = "".join(c for c in new_name if c.isalnum() or c in "_-")
    if not safe_new:
        safe_new = "save"
    
    new_path = os.path.join(saves_dir, f"{safe_new}.db")
    if os.path.exists(new_path) and os.path.abspath(new_path) != os.path.abspath(old_path):
        raise HTTPException(status_code=409, detail=f"存档名 {safe_new} 已存在")
    
    try:
        os.rename(old_path, new_path)
        # 同步重命名附属文件
        for suffix in ("-wal", "-shm", "-journal"):
            old_f = old_path + suffix
            if os.path.exists(old_f):
                os.rename(old_f, new_path + suffix)
        # 重命名叙事历史 JSON
        old_json = old_path.replace('.db', '_narrative.json')
        new_json = new_path.replace('.db', '_narrative.json')
        if os.path.exists(old_json):
            os.rename(old_json, new_json)
        
        return {"success": True, "message": f"已重命名为 {safe_new}", "name": safe_new}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"重命名失败：{str(e)}")
