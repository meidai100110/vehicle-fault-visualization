# 车辆故障数据 Web 可视化平台

> Vehicle fault data web visualization platform — reads from Apache Doris, serves a dashboard, detail query, CSV export, and login-based access control.

---

## ✨ 项目亮点 / Highlights

- **📊 海量数据多维可视化** — 后端直连 Apache Doris（MySQL 协议），面向亿级故障明细的即时多维聚合（模块分布、趋势、Top 车辆/故障码/园区、报错率、90 天热力图），前端 ECharts 5 本地加载优先、CDN 兜底。
- **🔒 六重安全防护** — 参数化查询防 SQL 注入 · `esc()` 全量转义防 XSS · `safe_csv()` 防 CSV 公式注入 · 5 次失败锁定 15 分钟 · 内存级滑动窗口限流（API/导出/登录三档）· 首次登录**强制**改密（后端 middleware + 前端 UI 双拦截）。
- **🐳 一键容器化部署** — 多阶段 Dockerfile（builder + runtime，基于 python:3.12-slim 精简）+ `docker-compose.yml` + `deploy/install.sh` 一键安装脚本；生产配置走 `~/.config/.env` 挂载，源码零改动即可从本地开发切换到云主机部署。
- **🧩 全自研前端组件库** — 无框架、零构建、纯原生 JS 实现：`MultiSelect`（`position:fixed` 精确定位下拉，支持搜索/服务端搜索/程序化选中）· `Heatmap Calendar`（90 天故障强度日历）· `KPI 环比 Hint`（自动色标 up/down/flat）· `Drilldown`（饼图点击弹出下钻浮窗）· `Multi-line Compare`（同环比多曲线叠加）· `Vehicle Profile`（单车画像 + 版本变更时间线）。
- **🎨 CSS 变量双主题** — 深蓝黑 / 蓝白双主题一键切换，ECharts 实例通过 `dispose + init` 无缝重建，主题切换不丢筛选状态。
- **⚡ MOCK 模式秒开发** — `.env` 里设 `FAULT_VIEW_USE_MOCK=true`，全部接口返回内置样例数据（含热力图/趋势/Top榜），前端调试无需 Doris 环境。

---

## 📸 功能展示 / Screenshots

> 所有截图均在 **MOCK 模式**（样例数据）下截取，仅用于演示界面效果。/ All screenshots below are taken in **MOCK mode** with synthetic sample data, for UI demonstration only.

### 主页仪表盘（深色主题）/ Dashboard (Dark Theme)

7 张图表并行加载：KPI 环比卡 × 4、90 天故障热力日历、故障模块饼图、报错趋势折线、故障车辆 Top10、故障名称 Top10、园区分布 Top15、报错率 Top10。

![Dashboard Dark](docs/screenshots/02_dashboard_dark.png)

### 主页仪表盘（浅色主题）/ Dashboard (Light Theme)

CSS 变量主题系统 + ECharts 实例重建，一键切换。

![Dashboard Light](docs/screenshots/03_dashboard_light.png)

### 下钻浮窗 / Drilldown

饼图点击任意模块 → 浮窗展开该模块下的故障码明细。

![Drilldown](docs/screenshots/06_dashboard_drilldown.png)

### 明细查询页 / Detail Query Page

明细表格 + 趋势图 + 多曲线同环比对比 + CSV 导出，支持 15+ 维度筛选（园区/供应商/模块/AD版本/8 类部件版本/VIN 模糊搜索等）。

![Query Page](docs/screenshots/04_query_page.png)

### 登录页 / Login Page

Cookie / Header / Query 三种 token 传递方式，首次登录强制改密。

![Login](docs/screenshots/01_login.png)

### 用户管理页（仅 admin）/ Admin User Management (admin only)

管理员可创建 / 编辑 / 禁用 / 删除账号，普通用户无权访问此页。

![Admin](docs/screenshots/05_admin.png)

---

## 中文说明

### 项目简介

一个面向车辆故障数据的 Web 可视化平台。后端通过 MySQL 协议读取 Apache Doris 中的故障明细事实表，前端提供仪表盘（KPI 卡片、趋势图、热力图等）、明细查询、CSV 导出，以及基于本地 SQLite 的用户登录 / 权限管理。新用户首次登录会被强制修改默认密码。

### 技术栈

- **后端**：Python 3.12 · FastAPI · SQLAlchemy 2.0 · Uvicorn · pymysql · passlib[bcrypt]
- **前端**：原生 HTML / CSS / JavaScript · ECharts 5 · 无构建步骤
- **数据库**：Apache Doris（业务数据，MySQL 协议兼容）+ SQLite（用户表，服务启动时自动创建）

### 目录结构

```
.
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 入口，挂载路由与静态文件
│   │   ├── config.py        # 配置（pydantic-settings，读 .env）
│   │   ├── db.py            # Doris 连接 / 引擎
│   │   ├── queries.py       # 业务查询 SQL
│   │   ├── schemas.py       # Pydantic 响应模型
│   │   ├── auth.py          # 登录 / 密码 / 会话
│   │   ├── cache.py         # 内存缓存
│   │   └── routers/
│   │       ├── auth_routes.py
│   │       └── stats.py
│   ├── tests/
│   ├── .env.example         # 配置模板
│   └── requirements.txt
├── frontend/
│   ├── login.html / index.html / query.html / admin.html
│   ├── css/  js/  lib/
├── deploy/                  # 部署辅助（install.sh、env 模板、空 users.db）
├── docs/
│   ├── DOCKER.md            # Docker 部署指南
│   ├── features.md         # 详细功能与交互清单
│   └── screenshots/         # 截图
├── scripts/
│   ├── run.bat              # Windows 双击入口
│   └── start.ps1           # Windows 一键启动脚本
├── CHANGELOG.md
├── LICENSE                  # MIT
├── .editorconfig            # 跨编辑器风格约定
├── Dockerfile
├── docker-compose.yml
├── .gitignore / .dockerignore
└── README.md
```

### 快速开始

1. **安装依赖**
   ```powershell
   cd backend
   pip install -r requirements.txt
   ```

2. **准备配置**
   ```powershell
   copy .env.example .env
   ```
   编辑 `.env`，填入真实的 Doris 连接信息（所有键需带 `FAULT_VIEW_` 前缀，如 `FAULT_VIEW_DB_HOST` / `FAULT_VIEW_DB_USER` / `FAULT_VIEW_DB_PASSWORD` / `FAULT_VIEW_DB_NAME` 等）。

3. **启动服务**
   - 命令行：
     ```powershell
     python -m uvicorn app.main:app --host 0.0.0.0 --port 8888
     ```
   - 或 Windows 直接双击 `scripts/run.bat`（会自动装依赖并启动）。

4. **访问**
   浏览器打开 `http://127.0.0.1:8888`，进入登录页。

### 默认账号

- 用户名：`admin`
- 密码：`admin123`

> **重要**：首次登录会强制弹出修改密码弹窗，无取消按钮。请第一时间修改默认密码。

### MOCK 模式（无数据库调试）

在 `.env` 里设置 `FAULT_VIEW_USE_MOCK=true`，后端会用内置样例数据响应请求，便于在没有 Doris 环境的情况下调试前端。生产环境务必设为 `false`。

### 配置项说明（`.env`，所有键需带 `FAULT_VIEW_` 前缀）

| 变量 | 说明 |
|---|---|
| `FAULT_VIEW_DB_HOST` / `FAULT_VIEW_DB_PORT` | Doris 主机与端口（默认 9030） |
| `FAULT_VIEW_DB_USER` / `FAULT_VIEW_DB_PASSWORD` | Doris 账号 |
| `FAULT_VIEW_DB_NAME` | 库名 |
| `FAULT_VIEW_USE_MOCK` | true=样例数据；false=真实 Doris |
| `FAULT_VIEW_CORS_ORIGINS` | 允许的前端来源，逗号分隔 |

## Docker 部署

本项目支持 Docker 容器化部署（目标环境：Ubuntu 24.04 云主机）。

- 镜像构建：见 `Dockerfile`（多阶段构建，python:3.12-slim）
- 编排配置：见 `docker-compose.yml`（根目录，用于 `docker compose up -d --build`）
- 部署辅助：见 `deploy/` 目录（含 install.sh 一键安装、env 模板、空 users.db）
- 详细指南：见 `docs/DOCKER.md`

配置通过环境变量 `FAULT_VIEW_*` 注入（或挂载 `~/.config/.env` 到容器 `/run/secrets/fault_view.env`）。

### 许可证

MIT License,详见 [LICENSE](./LICENSE)。

---

## English

### Overview

A web visualization platform for vehicle fault data. The backend reads a fault fact table from Apache Doris over the MySQL protocol; the frontend provides a dashboard (KPI cards, trend chart, heatmap, etc.), a detail query page, CSV export, and login-based access control backed by a local SQLite user table. New users are forced to change the default password on first login.

### Tech Stack

- **Backend**: Python 3.12 · FastAPI · SQLAlchemy 2.0 · Uvicorn · pymysql · passlib[bcrypt]
- **Frontend**: vanilla HTML / CSS / JavaScript · ECharts 5 · no build step
- **Storage**: Apache Doris (business data, MySQL-protocol compatible) + SQLite (user table, auto-created on startup)

### Directory Layout

```
.
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI entry; mounts routers & static files
│   │   ├── config.py        # Config (pydantic-settings, reads .env)
│   │   ├── db.py            # Doris connection / engine
│   │   ├── queries.py       # Business query SQL
│   │   ├── schemas.py       # Pydantic response models
│   │   ├── auth.py          # Login / password / session
│   │   ├── cache.py         # In-memory cache
│   │   └── routers/
│   │       ├── auth_routes.py
│   │       └── stats.py
│   ├── tests/
│   ├── .env.example         # Config template
│   └── requirements.txt
├── frontend/
│   ├── login.html / index.html / query.html / admin.html
│   ├── css/  js/  lib/
├── deploy/                  # Deploy helpers (install.sh, env template, empty users.db)
├── docs/
│   ├── DOCKER.md            # Docker deployment guide
│   ├── features.md         # Detailed feature & interaction list (Chinese)
│   └── screenshots/         # Screenshots
├── scripts/
│   ├── run.bat              # Windows double-click entry
│   └── start.ps1           # Windows one-click start script
├── CHANGELOG.md
├── LICENSE                  # MIT
├── .editorconfig            # Cross-editor style conventions
├── Dockerfile
├── docker-compose.yml
├── .gitignore / .dockerignore
└── README.md
```

### Quick Start

1. **Install dependencies**
   ```powershell
   cd backend
   pip install -r requirements.txt
   ```

2. **Prepare config**
   ```powershell
   copy .env.example .env
   ```
   Edit `.env` and fill in your real Doris connection info (all keys require the `FAULT_VIEW_` prefix, e.g. `FAULT_VIEW_DB_HOST` / `FAULT_VIEW_DB_USER` / `FAULT_VIEW_DB_PASSWORD` / `FAULT_VIEW_DB_NAME`, etc.).

3. **Start the server**
   - CLI:
     ```powershell
     python -m uvicorn app.main:app --host 0.0.0.0 --port 8888
     ```
   - Or just double-click `scripts/run.bat` on Windows (it installs deps and starts the server).

4. **Open**
   Visit `http://127.0.0.1:8888` in your browser.

### Default Account

- Username: `admin`
- Password: `admin123`

> **Important**: First login forces a password-change dialog with no cancel button. Change the default password immediately.

### MOCK Mode (debug without a database)

Set `FAULT_VIEW_USE_MOCK=true` in `.env`; the backend will answer with built-in sample data so you can iterate on the frontend without a Doris instance. In production, set it to `false`.

### Config Reference (`.env`, all keys require the `FAULT_VIEW_` prefix)

| Variable | Description |
|---|---|
| `FAULT_VIEW_DB_HOST` / `FAULT_VIEW_DB_PORT` | Doris host & port (default 9030) |
| `FAULT_VIEW_DB_USER` / `FAULT_VIEW_DB_PASSWORD` | Doris credentials |
| `FAULT_VIEW_DB_NAME` | Database name |
| `FAULT_VIEW_USE_MOCK` | true=sample data; false=real Doris |
| `FAULT_VIEW_CORS_ORIGINS` | Allowed frontend origins, comma-separated |

## Docker Deployment

This project supports Docker containerized deployment (target: Ubuntu 24.04 cloud host).

- Image build: see `Dockerfile` (multi-stage build, python:3.12-slim)
- Compose config: see `docker-compose.yml` (root, for `docker compose up -d --build`)
- Deploy helpers: see `deploy/` (install.sh one-shot installer, env template, empty users.db)
- Full guide: see `docs/DOCKER.md`

Configuration is injected via `FAULT_VIEW_*` environment variables (or mount `~/.config/.env` to `/run/secrets/fault_view.env` in the container).

### License

MIT License, see [LICENSE](./LICENSE) for details.
