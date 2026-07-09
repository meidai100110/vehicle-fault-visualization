import logging
import time
from collections import defaultdict
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response
from pathlib import Path

from .routers.stats import router as stats_router
from .routers.auth_routes import router as auth_router
from .config import settings
from .auth import init_db, verify_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="车辆报错可视化", version="2.0", docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(',') if o.strip()],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
    allow_credentials=True,
)

# ── 限流器（内存级，单进程）── 多 worker 时各进程独立计数，生产须换 Redis ──
_rate_limit = defaultdict(list)
_rate_limit_export = defaultdict(list)   # 专门记录 export 请求
_rate_limit_login = defaultdict(list)
RATE_LIMIT_PER_MINUTE = 60
RATE_LIMIT_EXPORT_PER_MINUTE = 5
RATE_LIMIT_LOGIN_PER_MINUTE = 10  # 每 IP 每分钟最多 10 次登录尝试

# ── 白名单路径（无需登录） ──
NO_AUTH_PATHS = {"/auth/login", "/auth/logout", "/", "/login", "/admin", "/query", "/favicon.ico", "/api/health"}


def _prune_stale(d, now):
    """清理限流字典里超过 60 秒没请求的冷 IP，防字典无限增长。"""
    stale = [ip for ip, ts in d.items() if not any(t > now - 60 for t in ts)]
    for ip in stale:
        d.pop(ip, None)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    client_ip = request.client.host if request.client else "unknown"

    # 静态资源直接放行
    if path.startswith("/static/"):
        return await call_next(request)

    # 顺手清理三个限流字典里的冷 IP（任何请求都触发，防字典无限增长）
    now = time.time()
    _prune_stale(_rate_limit, now)
    _prune_stale(_rate_limit_login, now)
    _prune_stale(_rate_limit_export, now)

    # 登录端点独立限流（在认证检查之前执行）
    if path == "/auth/login":
        login_window = [t for t in _rate_limit_login.get(client_ip, []) if t > now - 60]
        _rate_limit_login[client_ip] = login_window
        if not login_window:
            _rate_limit_login.pop(client_ip, None)
        if len(login_window) >= RATE_LIMIT_LOGIN_PER_MINUTE:
            return JSONResponse(status_code=429, content={"code": 429, "msg": "登录尝试过于频繁，请稍后再试"})
        _rate_limit_login[client_ip].append(now)

    # 白名单放行
    if path in NO_AUTH_PATHS:
        return await call_next(request)

    # 登录检查
    token = request.cookies.get("token") or request.headers.get("X-Token")
    user = verify_token(token)
    if not user:
        if path.startswith("/api/") or path.startswith("/auth/"):
            return JSONResponse(status_code=401, content={"code": 401, "msg": "未登录或登录已过期"})
        return await call_next(request)

    # 首次登录未改密：除白名单端点外，所有需登录的 API 端点一律 403
    # stats 路由不调 get_current_user，所以必须在中间件层拦截才能覆盖
    # 白名单：/auth/change-password（改密）、/auth/me（拿用户信息触发弹窗）、/auth/logout（退出）
    if user.get("must_change_password") and path not in ("/auth/change-password", "/auth/me", "/auth/logout"):
        if path.startswith("/api/") or path.startswith("/auth/"):
            return JSONResponse(
                status_code=403,
                content={"code": 403, "msg": "请先修改初始密码"},
                headers={"X-Must-Change-Password": "1"},
            )
        # 页面请求放行，让前端弹改密弹窗
        return await call_next(request)

    # 限流检查
    window = [t for t in _rate_limit[client_ip] if t > now - 60]
    if window:
        _rate_limit[client_ip] = window
    else:
        _rate_limit.pop(client_ip, None)

    if "/export/" in path:
        export_window = [t for t in _rate_limit_export[client_ip] if t > now - 60]
        if export_window:
            _rate_limit_export[client_ip] = export_window
        else:
            _rate_limit_export.pop(client_ip, None)
        if len(export_window) >= RATE_LIMIT_EXPORT_PER_MINUTE:
            return JSONResponse(status_code=429, content={"code": 429, "msg": "导出频率过高，请稍后再试"})
        _rate_limit_export[client_ip].append(now)
    elif len(window) >= RATE_LIMIT_PER_MINUTE:
        return JSONResponse(status_code=429, content={"code": 429, "msg": "请求过于频繁，请稍后再试"})

    _rate_limit[client_ip].append(now)
    return await call_next(request)


init_db()

app.include_router(auth_router)
app.include_router(stats_router)

_frontend = Path(__file__).parent.parent.parent / "frontend"
if _frontend.exists():
    app.mount("/static", StaticFiles(directory=str(_frontend)), name="static")

    def _html(path: str) -> FileResponse:
        r = FileResponse(str(_frontend / path))
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        token = request.cookies.get("token") or request.headers.get("X-Token")
        user = verify_token(token)
        if not user:
            return _html("login.html")
        return _html("index.html")

    @app.get("/login", include_in_schema=False)
    def login_page():
        return _html("login.html")

    @app.get("/query", include_in_schema=False)
    def query_page(request: Request):
        token = request.cookies.get("token") or request.headers.get("X-Token")
        user = verify_token(token)
        if not user:
            return _html("login.html")
        return _html("query.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page(request: Request):
        token = request.cookies.get("token") or request.headers.get("X-Token")
        user = verify_token(token)
        if not user or user["role"] != "admin":
            return _html("login.html")
        return _html("admin.html")
