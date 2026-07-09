#!/usr/bin/env bash
# ============================================================
# fault_view 云主机一键安装脚本 (Ubuntu 24.04)
#
# 使用前：
#   1. 已 scp 整个 deploy/ 目录到云主机（含 fault_view.tar.gz, docker-compose.yml,
#      fault_view.env.example, users.db.empty）
#   2. cd deploy && bash install.sh
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
say() { echo -e "${GREEN}[+]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
err() { echo -e "${RED}[x]${NC} $*" >&2; }

# ── 1. Docker 检查 ────────────────────────────────────────
if ! command -v docker >/dev/null 2>&1; then
  err "未检测到 docker，请先执行： sudo apt update && sudo apt install -y docker.io docker-compose-v2"
  err "然后： sudo usermod -aG docker \$USER 并重新登录"
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  err "未检测到 docker compose 插件，请安装： sudo apt install -y docker-compose-v2"
  exit 1
fi

# ── 2. 加载镜像 ──────────────────────────────────────────
if [ ! -f fault_view.tar.gz ]; then
  err "找不到 fault_view.tar.gz，请确认与 install.sh 在同一目录"
  exit 1
fi

say "加载镜像 fault_view.tar.gz ..."
docker load -i fault_view.tar.gz

# ── 3. 配置文件 ──────────────────────────────────────────
mkdir -p "$HOME/.config"
ENV_FILE="$HOME/.config/.env"

if [ ! -f "$ENV_FILE" ]; then
  say "初始化 $ENV_FILE （从模板复制）"
  cp fault_view.env.example "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  warn "请立即编辑 $ENV_FILE 填入数据库账号密码后再继续！"
  warn "    nano $ENV_FILE"
  read -p "编辑完成后按回车继续... " _
elif ! grep -q "^FAULT_VIEW_DB_HOST=" "$ENV_FILE"; then
  say "向已有 $ENV_FILE 追加 FAULT_VIEW_* 配置模板"
  echo "" >> "$ENV_FILE"
  cat fault_view.env.example >> "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  warn "请编辑 $ENV_FILE 填入数据库账号密码后再继续！"
  warn "    nano $ENV_FILE"
  read -p "编辑完成后按回车继续... " _
else
  say "$ENV_FILE 已存在且包含 FAULT_VIEW_ 配置，跳过初始化"
fi

# ── 4. 用户数据目录 ───────────────────────────────────────
DATA_DIR="$HOME/fault_view_data"
mkdir -p "$DATA_DIR"

if [ ! -f "$DATA_DIR/users.db" ]; then
  if [ -f users.db.empty ]; then
    say "初始化空 users.db (首次启动会自动建表，并创建默认 admin 账号)"
    cp users.db.empty "$DATA_DIR/users.db"
  else
    say "创建空 users.db （首次启动后由后端自动初始化）"
    touch "$DATA_DIR/users.db"
  fi
  chown 1000:1000 "$DATA_DIR/users.db" 2>/dev/null || sudo chown 1000:1000 "$DATA_DIR/users.db" || true
else
  say "users.db 已存在，保留现有数据"
fi

# ── 5. 启动 ──────────────────────────────────────────────
say "启动容器 ..."
docker compose up -d

sleep 5
say "容器状态："
docker compose ps

echo ""
say "完成！访问： http://<云主机IP>:8888"
say "查看日志： docker compose logs -f"
say "停止：    docker compose down"
