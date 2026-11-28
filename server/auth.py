"""
Invite code + user identity ASGI middleware.

Pure ASGI implementation - does NOT use BaseHTTPMiddleware,
avoiding StreamingResponse buffering that delays SSE heartbeats.
"""

import os
import re
import json as _json
from urllib.parse import unquote

from starlette.datastructures import State


def sanitize_user_id(raw: str) -> str:
    if not raw:
        return ""
    safe = re.sub(r"[^\w\-]", "", raw, flags=re.UNICODE)
    if safe.isascii():
        safe = safe.lower()
    return safe[:20]


_PUBLIC_PREFIXES = (
    "/api/health",
    "/api/auth",
    "/api/version",
    "/docs",
    "/openapi.json",
    "/redoc",
)


def _get_header(headers, name: bytes) -> str:
    for k, v in headers:
        if k == name:
            return v.decode("latin-1")
    return ""


async def _send_json(send, status: int, body: dict):
    payload = _json.dumps(body, ensure_ascii=False).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(payload)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": payload})


class InviteCodeMiddleware:

    def __init__(self, app):
        self.app = app
        self.invite_code = os.environ.get("INVITE_CODE", "").strip()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        headers = scope.get("headers", [])

        if not self.invite_code:
            raw = unquote(_get_header(headers, b"x-user-id"))
            user_id = sanitize_user_id(raw) or "default"
            if "state" not in scope:
                scope["state"] = {"user_id": user_id}
            elif isinstance(scope["state"], dict):
                scope["state"]["user_id"] = user_id
            else:
                scope["state"].user_id = user_id
            await self.app(scope, receive, send)
            return

        if not path.startswith("/api/") or any(
            path.startswith(p) for p in _PUBLIC_PREFIXES
        ):
            await self.app(scope, receive, send)
            return

        code = _get_header(headers, b"x-invite-code")
        if code != self.invite_code:
            await _send_json(send, 401, {
                "detail": "邮请码无效",
                "code": "INVALID_INVITE_CODE",
            })
            return

        raw_uid = unquote(_get_header(headers, b"x-user-id")).strip()
        user_id = sanitize_user_id(raw_uid)
        if not user_id:
            await _send_json(send, 400, {
                "detail": "请先设置昵称",
                "code": "MISSING_USER_ID",
            })
            return

        if "state" not in scope:
            scope["state"] = {"user_id": user_id}
        elif isinstance(scope["state"], dict):
            scope["state"]["user_id"] = user_id
        else:
            scope["state"].user_id = user_id
        await self.app(scope, receive, send)
