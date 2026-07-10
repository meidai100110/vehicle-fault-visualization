# Docker 部署指南（Ubuntu 24.04 云主机）

## 一、前置依赖

云主机一次性安装：
```bash
# Docker Engine + Compose plugin
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
# 重新登录使 docker 用户组生效
```

## 二、首次部署

```bash
# 1. 拷贝整个 fault_data_visualization 目录到云主机，例如 ~/fault_view/
cd ~/fault_view/fault_data_visualization

# 2. 准备配置文件（核心：FAULT_VIEW_DB_* 等）
mkdir -p ~/.config
# 把本地开发机上 ~/.config/.env 中以 FAULT_VIEW_ 开头的几行
# 追加到云主机 ~/.config/.env。最小必需内容如下（请填入真实账号密码）：
cat >> ~/.config/.env <<'EOF'
FAULT_VIEW_DB_HOST=your-doris-host
FAULT_VIEW_DB_PORT=9030
FAULT_VIEW_DB_USER=
FAULT_VIEW_DB_PASSWORD=
FAULT_VIEW_DB_NAME=dwd
FAULT_VIEW_USE_MOCK=false
FAULT_VIEW_CORS_ORIGINS=http://localhost:8888,http://127.0.0.1:8888
EOF
chmod 600 ~/.config/.env

# 3. 准备用户库持久化目录（保留已有账号）
mkdir -p ~/fault_view_data
cp deploy/users.db.empty ~/fault_view_data/users.db 2>/dev/null || touch ~/fault_view_data/users.db

# 4. 构建并启动
docker compose up -d --build

# 5. 查看启动日志（看到 "Uvicorn running on http://0.0.0.0:8888" 即成功）
docker compose logs -f
```

访问：`http://<云主机IP>:8888`

## 三、常用运维命令

| 操作 | 命令 |
|---|---|
| 查看状态 | `docker compose ps` |
| 实时日志 | `docker compose logs -f` |
| 重启 | `docker compose restart` |
| 停止 | `docker compose down` |
| 更新代码后重建 | `docker compose up -d --build` |
| 进入容器调试 | `docker compose exec fault_view bash` |
| 查看健康状态 | `docker inspect fault_view --format '{{.State.Health.Status}}'` |

## 四、修改配置后生效方式

- 改 `~/.config/.env`：`docker compose restart`
- 改后端代码：`docker compose up -d --build`
- 改前端静态文件：因 mount 的是镜像内副本，需 `docker compose up -d --build`
  （若希望前端热更新，可在 compose.yml 加 `- ./frontend:/app/frontend:ro` 挂载，调试用）

## 五、防火墙 / 反向代理

云主机开放 8888 端口：
```bash
sudo ufw allow 8888/tcp
```

如挂在 Nginx 后面（推荐生产用 HTTPS）：
```nginx
location / {
    proxy_pass http://127.0.0.1:8888;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```
同时把 compose.yml 的 ports 改为 `"127.0.0.1:8888:8888"`，禁止外网直接访问。

## 六、故障排查

**启动后立刻退出 / health 一直 unhealthy：**
- `docker compose logs fault_view` 看具体错误
- 大概率是 `.env` 没挂载或字段缺失：进容器 `cat /run/secrets/fault_view.env` 验证
- 数据库连接失败：从云主机 `nc -zv your-doris-host 9030` 测试连通性

**users.db 权限错误：**
- 文件权限必须 `app` 用户（容器内 uid=1000）可读写
- `sudo chown 1000:1000 ~/fault_view_data/users.db`

**端口被占用：**
- `sudo lsof -i :8888` 看谁占用
- 改 compose.yml 端口映射为 `"8889:8888"` 之类
