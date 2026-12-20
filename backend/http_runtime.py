"""Shared request context, error translation and static web entry points."""

import mimetypes
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from .db import (
    REQUEST_ID,
)
from .health import UI_DIR
from .http_compression import BuildAssets
from .settings import BASE_PATH


async def guards(request, call_next):
    rid = uuid.uuid4().hex[:12]
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin:
            from urllib.parse import urlparse

            if urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "不允许跨站请求"}, 403)
    length = request.headers.get("content-length")
    if length:
        if not length.isdigit():
            return JSONResponse({"detail": "请求长度无效"}, 400)
        limit = 33 if request.url.path.endswith("/imports") else 21
        if request.url.path.endswith(("/dms/preview", "/dms/publish")):
            limit = 65
        if int(length) > limit * 1024 * 1024:
            return JSONResponse({"detail": "请求超过文件大小限制"}, 413)
    token = REQUEST_ID.set(rid)
    try:
        from .capacity import gate
        response = await gate(request, call_next)
    except Exception as exc:
        import logging

        logging.getLogger("uvicorn.error").error(
            "request=%s method=%s path=%s failure=%s",
            rid,
            request.method,
            request.url.path,
            type(exc).__name__,
        )
        response = JSONResponse({"detail": "服务处理失败，请联系管理员并提供请求编号 " + rid}, 500)
    finally:
        REQUEST_ID.reset(token)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    )
    if "/api/" in request.url.path:
        response.headers["Cache-Control"] = "no-store"
    elif response.status_code in (200, 206, 304) and request.url.path.startswith(BASE_PATH + "/assets/"):
        # Vite fingerprints every file mounted under this path.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


async def stale(request, exc):
    return JSONResponse({"detail": "内容已被其他操作更新，请刷新后重试"}, 409)


async def conflict(request, exc):
    return JSONResponse({"detail": "该记录或操作已存在，请刷新后核对"}, 409)


async def business_error(request, exc):
    import logging

    detail = exc.detail
    reason = (
        detail
        if isinstance(detail, str)
        else detail.get("message", "业务校验未通过")
        if isinstance(detail, dict)
        else "请求参数校验失败"
    )
    logging.getLogger("uvicorn.error").warning(
        "request=%s path=%s status=%s reason=%s",
        REQUEST_ID.get(),
        request.url.path,
        exc.status_code,
        str(reason)[:240],
    )
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=exc.headers)


def install_http(app: FastAPI):
    app.middleware("http")(guards)
    app.add_exception_handler(StaleDataError, stale)
    app.add_exception_handler(IntegrityError, conflict)
    app.add_exception_handler(HTTPException, business_error)


def mount_ui(app: FastAPI):
    @app.get("/")
    @app.get(BASE_PATH)
    def root(request: Request):
        query = request.scope.get("query_string", b"").decode("latin-1")
        return RedirectResponse(BASE_PATH + "/" + ("?" + query if query else ""), status_code=307)

    # Windows may register .svg as image/svg, which browsers reject with nosniff.
    mimetypes.add_type("image/svg+xml", ".svg")
    mimetypes.add_type("font/woff2", ".woff2")
    dist = UI_DIR
    if (dist / "assets").exists():
        app.mount(BASE_PATH + "/assets", BuildAssets(directory=dist / "assets"), name="assets")
    @app.get(BASE_PATH + "/favicon.svg")
    def favicon():
        return FileResponse(dist / "favicon.svg", media_type="image/svg+xml")

    @app.get(BASE_PATH + "/{path:path}")
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        if not (dist / "index.html").exists():
            raise HTTPException(503, "前端尚未构建，请运行初始化脚本")
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
