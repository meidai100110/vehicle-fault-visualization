# 车辆故障数据 Web 可视化平台

> Vehicle fault data web visualization platform — reads from Apache Doris, serves a dashboard, detail query, CSV export, and login-based access control.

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
├── start.ps1                # Windows 一键启动脚本
├── run.bat                  # Windows 双击入口
├── CHANGELOG.md
├── 功能清单.md              # 详细功能与交互清单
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
   编辑 `.env`，填入真实的 Doris 连接信息（`DB_HOST` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` 等）。

3. **启动服务**
   - 命令行：
     ```powershell
     python -m uvicorn app.main:app --host 0.0.0.0 --port 8888
     ```
   - 或 Windows 直接双击 `run.bat`（会自动装依赖并启动）。

4. **访问**
   浏览器打开 `http://127.0.0.1:8888`，进入登录页。

### 默认账号

- 用户名：`admin`
- 密码：`admin123`

> **重要**：首次登录会强制弹出修改密码弹窗，无取消按钮。请第一时间修改默认密码。

### MOCK 模式（无数据库调试）

在 `.env` 里设置 `USE_MOCK=true`，后端会用内置样例数据响应请求，便于在没有 Doris 环境的情况下调试前端。生产环境务必设为 `false`。

### 配置项说明（`.env`）

| 变量 | 说明 |
|---|---|
| `DB_HOST` / `DB_PORT` | Doris 主机与端口（默认 9030） |
| `DB_USER` / `DB_PASSWORD` | Doris 账号 |
| `DB_NAME` | 库名 |
| `USE_MOCK` | true=样例数据；false=真实 Doris |
| `CORS_ORIGINS` | 允许的前端来源，逗号分隔 |

### 许可证

License: TBD（暂未确定）。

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
├── start.ps1                # Windows one-click start script
├── run.bat                  # Windows double-click entry
├── CHANGELOG.md
├── 功能清单.md              # Detailed feature & interaction list (Chinese)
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
   Edit `.env` and fill in your real Doris connection info (`DB_HOST` / `DB_USER` / `DB_PASSWORD` / `DB_NAME`, etc.).

3. **Start the server**
   - CLI:
     ```powershell
     python -m uvicorn app.main:app --host 0.0.0.0 --port 8888
     ```
   - Or just double-click `run.bat` on Windows (it installs deps and starts the server).

4. **Open**
   Visit `http://127.0.0.1:8888` in your browser.

### Default Account

- Username: `admin`
- Password: `admin123`

> **Important**: First login forces a password-change dialog with no cancel button. Change the default password immediately.

### MOCK Mode (debug without a database)

Set `USE_MOCK=true` in `.env`; the backend will answer with built-in sample data so you can iterate on the frontend without a Doris instance. In production, set it to `false`.

### Config Reference (`.env`)

| Variable | Description |
|---|---|
| `DB_HOST` / `DB_PORT` | Doris host & port (default 9030) |
| `DB_USER` / `DB_PASSWORD` | Doris credentials |
| `DB_NAME` | Database name |
| `USE_MOCK` | true=sample data; false=real Doris |
| `CORS_ORIGINS` | Allowed frontend origins, comma-separated |

### License

License: TBD (not yet decided).
