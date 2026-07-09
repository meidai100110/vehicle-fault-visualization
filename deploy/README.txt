============================================================
fault_view 云主机部署包 (Ubuntu 24.04, v2.6, 2026-07-08)
============================================================

【整体结构】
  fault_data_visualization/        # 外层目录（源代码 + Docker 构建上下文）
    Dockerfile                     # 多阶段构建脚本
    docker-compose.yml             # 外层 compose（用于 docker compose up -d --build）
    DOCKER.md                      # 部署指南（详细版）
    .dockerignore
    backend/                       # 后端源代码
    frontend/                      # 前端静态文件
    CHANGELOG.md / 功能清单.md
    run.bat / start.ps1            # Windows 本地启动（容器内不用）
    deploy/                        # 部署辅助目录（本目录）
      README.txt                   # 本文件
      fault_view.env.example       # 配置模板（数据库连接等）
      users.db.empty               # 空用户库（首启自动建表 + 创建 admin/admin123）
      install.sh                   # 一键安装脚本（依赖 tar.gz，当前包未提供，见下）
      docker-compose.yml           # deploy 内 compose（同外层，备选）

  注意：本包未打包 fault_view.tar.gz 镜像文件（需要 Docker 环境构建）
        部署时直接用源代码 + docker compose up -d --build 在外层目录构建

【scp 到云主机】
  在本地：
    scp -r fault_data_visualization/ user@云主机IP:~/

【云主机部署（推荐：源码构建）】
  ssh user@云主机IP
  cd ~/fault_data_visualization

  # 1. 安装 Docker（已装可跳过）
  sudo apt update && sudo apt install -y docker.io docker-compose-v2
  sudo usermod -aG docker $USER && exit   # 重新登录使 docker 组生效
  ssh user@云主机IP
  cd ~/fault_data_visualization

  # 2. 准备配置
  mkdir -p ~/.config
  cp deploy/fault_view.env.example ~/.config/.env
  nano ~/.config/.env               # 填入 FAULT_VIEW_DB_USER / FAULT_VIEW_DB_PASSWORD 等
  chmod 600 ~/.config/.env

  # 3. 准备用户库持久化目录
  mkdir -p ~/fault_view_data
  cp deploy/users.db.empty ~/fault_view_data/users.db
  sudo chown 1000:1000 ~/fault_view_data/users.db

  # 4. 构建并启动（首次约 2~5 分钟构建镜像）
  docker compose up -d --build

  # 5. 查看启动日志（看到 "Uvicorn running on http://0.0.0.0:8888" 即成功）
  docker compose logs -f

【install.sh 用法（可选，需先自备 fault_view.tar.gz）】
  若已在本地 docker save 出 fault_view.tar.gz 并放到 deploy/ 目录，可用脚本一键：
    cd deploy
    # Windows 复制过来的脚本是 CRLF 行尾，Linux 跑前先转换：
    sudo apt install -y dos2unix && dos2unix install.sh fault_view.env.example
    bash install.sh

【完成后】
  浏览器访问： http://<云主机IP>:8888
  默认管理员账号： admin / admin123（首启自动创建，建议立即改密码）

【常用命令】
  cd ~/fault_data_visualization
  docker compose ps              # 查看状态
  docker compose logs -f         # 实时日志
  docker compose restart         # 重启
  docker compose down            # 停止
  docker compose up -d --build   # 改代码后重建启动

【更新代码】
  scp 新源码覆盖 ~/fault_data_visualization/
  cd ~/fault_data_visualization
  docker compose up -d --build

【排查】
  - 容器立刻退出： docker compose logs fault_view
  - 数据库连不上： docker exec fault_view nc -zv <DB_HOST> 9030
  - 配置未生效：   docker exec fault_view cat /run/secrets/fault_view.env
  - 用户库权限：   ls -la ~/fault_view_data/users.db （应为 1000:1000）
