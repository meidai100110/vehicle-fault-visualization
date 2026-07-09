# syntax=docker/dockerfile:1.6
# ============================================================
# 车辆故障数据可视化 (fault_view) - 多阶段构建
# 基础镜像: python:3.12-slim (Debian 12，与 Ubuntu 24.04 完全兼容)
# ============================================================

# -------- 1. 构建阶段：编译 Python 依赖 --------
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

# bcrypt/pymysql 等可能需要的编译工具（仅 builder 阶段使用）
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libffi-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

COPY backend/requirements.txt .

# 把依赖装到独立目录，便于复制到 runtime 镜像
RUN pip install --prefix=/install -r requirements.txt


# -------- 2. 运行阶段：精简镜像 --------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# tini 用于正确处理 PID 1 信号；ca-certs 用于 HTTPS 出站
RUN apt-get update && apt-get install -y --no-install-recommends \
    tini \
    ca-certificates \
    tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone

# 复制已安装的 Python 包
COPY --from=builder /install /usr/local

# 非 root 用户（与挂载的 ~/.config/.env 权限友好，宿主机 1000:1000 通常对应 ubuntu 用户）
RUN groupadd -r -g 1000 app && useradd -r -u 1000 -g app -m -d /home/app app

WORKDIR /app

# 复制应用代码（.dockerignore 会排除 .env / __pycache__ / users.db 等）
# 保持与原项目相同的目录结构：/app/backend、/app/frontend
# main.py 用 Path(__file__).parent.parent.parent 定位 frontend，必须保留此层级
COPY --chown=app:app backend /app/backend
COPY --chown=app:app frontend /app/frontend

RUN chown -R app:app /app

USER app

# 容器内默认读取的 .env 路径（由 config.py 的 FAULT_VIEW_ENV_FILE 解析）
# 由 docker-compose 通过 -v 挂载宿主机 ~/.config/.env 到此路径
ENV FAULT_VIEW_ENV_FILE=/run/secrets/fault_view.env

# 与本地 start.ps1 一致：从 backend 目录运行，模块名为 app.main:app
WORKDIR /app/backend

EXPOSE 8888

# 健康检查：访问根路径（无需登录，始终返回 200，足以判定进程存活）
# 不用 /api/health 是因为它被认证中间件拦截，未登录会返回 401
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; \
        sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8888/', timeout=3).status==200 else 1)" \
    || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]

CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8888", \
     "--proxy-headers", "--forwarded-allow-ips=*"]
