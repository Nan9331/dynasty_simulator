"""
FastAPI 应用入口 — 架空古代家族模拟器 Web 后端

用法：
    uvicorn server.app:app --reload --host 0.0.0.0 --port 8000
    
    或直接运行：
    python -m server.app
"""

import os
import sys
import asyncio
import hashlib
import time as _time
from concurrent.futures import ThreadPoolExecutor

# 确保项目根目录在 sys.path 中
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from server.game_session import SessionManager, load_config
from server.routes import game, saves, debug
from server.auth import InviteCodeMiddleware
from server.logger import setup_logging, get_logger
from engine.data_contracts import assert_data_contracts

_log = get_logger("server.app")


# ═══════════════════════════════════════════
# 应用生命周期
# ═══════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用启动/关闭时的生命周期管理"""
    # 启动：数据契约自检（数据文件缺失/契约破坏 → DataContractError → 启动失败）
    assert_data_contracts()
    config = load_config()
    app.state.config = config
    app.state.session_manager = SessionManager(config)
    
    # Expand asyncio thread pool for concurrent turn processing.
    # Default is min(32, os.cpu_count()+4) which can be as low as 5 on a VPS.
    # Each turn occupies a thread for 40-190s, so we need enough headroom.
    max_threads = max(16, (os.cpu_count() or 2) + 14)
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=max_threads))
    
    server_config = config.get("server", {})
    debug_mode = server_config.get("debug", True)
    
    import logging as _logging
    setup_logging(_logging.DEBUG if debug_mode else _logging.INFO)
    
    _log.info("=" * 50)
    _log.info("Web server started (debug=%s, threads=%d)", debug_mode, max_threads)
    _log.info("=" * 50)
    
    yield
    
    app.state.session_manager.close_all()
    _log.info("Web server stopped")


# ═══════════════════════════════════════════
# 创建 FastAPI 应用
# ═══════════════════════════════════════════

app = FastAPI(
    title="架空古代家族模拟器 API",
    description="女尊男卑·世代经营 | 基于 DeepSeek API 的文字 RPG 游戏引擎",
    version="4.0-beta",
    lifespan=lifespan,
)

# ── CORS 配置 ──
config = load_config()
server_config = config.get("server", {})

# 生产环境通过 CORS_ORIGINS 环境变量配置，逗号分隔
env_origins = os.environ.get("CORS_ORIGINS", "")
if env_origins:
    cors_origins = [o.strip() for o in env_origins.split(",") if o.strip()]
else:
    cors_origins = server_config.get("cors_origins", [
        "http://localhost:5173",   # Vite 开发服务器
        "http://localhost:3000",   # React 开发服务器
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ])

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── 邀请码验证中间件 ──
app.add_middleware(InviteCodeMiddleware)

# ── 注册路由 ──
app.include_router(game.router)
app.include_router(saves.router)

# 调试路由（仅开发模式，生产模式通过 PRODUCTION=1 禁用）
is_production = os.environ.get("PRODUCTION", "").strip() in ("1", "true", "yes")
if not is_production and server_config.get("debug", True):
    app.include_router(debug.router)


# ── 邀请码验证端点 ──
@app.post("/api/auth/verify")
async def verify_invite_code(request: Request):
    """验证邀请码是否正确"""
    invite_code = os.environ.get("INVITE_CODE", "").strip()
    if not invite_code:
        return {"valid": True, "required": False}
    body = await request.json()
    code = body.get("code", "")
    if code == invite_code:
        return {"valid": True}
    raise HTTPException(status_code=401, detail="邀请码无效")


@app.get("/api/auth/check")
async def check_auth_required():
    """检查是否需要邀请码"""
    invite_code = os.environ.get("INVITE_CODE", "").strip()
    return {"required": bool(invite_code)}


@app.post("/api/auth/login")
async def login_with_nickname(request: Request):
    """
    邀请码 + 昵称登录。
    
    请求体: {"code": "xxx", "nickname": "小明"}
    响应:   {"valid": true, "user_id": "小明", "has_existing_data": true/false}
    """
    invite_code = os.environ.get("INVITE_CODE", "").strip()
    body = await request.json()
    code = body.get("code", "")
    nickname = body.get("nickname", "").strip()

    # 验证邀请码（设置了才检查）
    if invite_code and code != invite_code:
        from fastapi import HTTPException
        raise HTTPException(status_code=401, detail="邀请码无效")

    # 验证昵称
    if not nickname or len(nickname) < 2 or len(nickname) > 8:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="昵称需要 2-8 个字符")

    from server.auth import sanitize_user_id
    user_id = sanitize_user_id(nickname)
    if not user_id or len(user_id) < 2:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="昵称包含过多无效字符，请换一个")

    # 检查该用户是否有已有数据（帮助恢复场景）
    _root = os.path.dirname(os.path.abspath(__file__))
    _config = request.app.state.config
    _web_data_dir = _config.get("server", {}).get("web_data_dir", "data")
    user_session_dir = os.path.join(_root, _web_data_dir, "sessions", user_id)
    has_game = os.path.exists(os.path.join(user_session_dir, "game.db"))

    user_saves_dir = os.path.join(_root, _web_data_dir, "saves", user_id)
    has_saves = False
    if os.path.exists(user_saves_dir):
        has_saves = any(f.endswith(".db") for f in os.listdir(user_saves_dir))

    return {
        "valid": True,
        "user_id": user_id,
        "has_existing_data": has_game or has_saves,
    }


# ── 健康检查 ──
@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "game": "架空古代家族模拟器",
        "version": "4.0-beta",
    }


# ── 前端版本检测（用于自动刷新） ──
def _compute_frontend_version() -> str:
    """
    计算前端构建版本 hash。
    基于 dist/ 目录中 JS/CSS 文件名生成，每次 build 都不同。
    """
    dist_dir = os.path.join(_project_root, "frontend", "dist", "assets")
    if not os.path.isdir(dist_dir):
        return "dev"
    filenames = sorted(os.listdir(dist_dir))
    h = hashlib.md5("|".join(filenames).encode()).hexdigest()[:12]
    return h

_frontend_version = None  # 延迟初始化

@app.get("/api/version")
async def get_frontend_version():
    """返回前端构建版本 hash，用于客户端自动刷新检测"""
    global _frontend_version
    if _frontend_version is None:
        _frontend_version = _compute_frontend_version()
    return {"version": _frontend_version}


# ── 静态文件缓存策略中间件 ──
# 策略：index.html no-cache（确保手机端加载最新 JS）, /assets/* 长期缓存（hash 文件名）

class _CacheControlASGI:
    """
    纯 ASGI 中间件：为静态文件注入 Cache-Control 头。
    不使用 BaseHTTPMiddleware，避免干扰 SSE 流式响应。
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        # API 路由不干预
        if path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        # 确定要注入的 Cache-Control 头
        inject = None
        if path == "/" or path.endswith(".html"):
            inject = [
                (b"cache-control", b"no-cache, no-store, must-revalidate"),
                (b"pragma", b"no-cache"),
            ]
        elif path.startswith("/assets/"):
            inject = [
                (b"cache-control", b"public, max-age=31536000, immutable"),
            ]

        if inject is None:
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", [])
                    if k.lower() not in (b"cache-control", b"pragma")
                ]
                headers.extend(inject)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)

app.add_middleware(_CacheControlASGI)


# ── 静态文件托管（生产模式） ──
frontend_dist = os.path.join(_project_root, "frontend", "dist")
if os.path.exists(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")


# ═══════════════════════════════════════════
# 直接运行入口
# ═══════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    
    host = server_config.get("host", "0.0.0.0")
    port = server_config.get("port", 8000)
    debug = server_config.get("debug", True)
    
    uvicorn.run(
        "server.app:app",
        host=host,
        port=port,
        reload=debug,
        log_level="info",
    )
