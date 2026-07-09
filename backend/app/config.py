import os
import re
from pydantic_settings import BaseSettings


_IDENTIFIER_RE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]{0,63}$')

# 从环境变量读取 .env 文件路径，支持容器挂载：
# docker-compose 把宿主机 ~/.config/.env 挂到 /run/secrets/fault_view.env，
# Dockerfile 设 ENV FAULT_VIEW_ENV_FILE=/run/secrets/fault_view.env。
# 若 env_file 用相对路径 ".env"，pydantic-settings 会去容器 CWD /app/backend/ 找 .env，
# 读不到挂载点，导致容器连不上 Doris。这里改为动态读环境变量指定的路径，
# 本地开发时不设该环境变量，默认相对路径 ".env"。
_ENV_FILE_PATH = os.environ.get("FAULT_VIEW_ENV_FILE", ".env")


class Settings(BaseSettings):
    db_host: str = ""
    db_port: int = 9030
    db_user: str = ""
    db_password: str = ""
    db_name: str = ""
    use_mock: bool = False
    cors_origins: str = "http://localhost:8888,http://127.0.0.1:8888,http://your-lan-ip:8888"

    class Config:
        env_file = _ENV_FILE_PATH
        env_file_encoding = "utf-8"
        # 容器部署时通过环境变量注入配置（如 FAULT_VIEW_DB_HOST），
        # 同时保留 .env 文件用于本地开发；二者均需带 FAULT_VIEW_ 前缀
        env_prefix = "FAULT_VIEW_"
        # 容忍 .env 中残留的已废弃字段（如 db_table/col_*/refresh_interval/api_token），
        # 避免老 .env 文件因 extra_forbidden 而启动失败
        extra = "ignore"

    def validate_identifiers(self):
        # db_name 仍用于连接 Doris，需校验合法标识符
        for field in ('db_name',):
            val = getattr(self, field)
            if val and not _IDENTIFIER_RE.match(val):
                raise ValueError(f"配置项 {field}='{val}' 不是合法的SQL标识符")


settings = Settings()
settings.validate_identifiers()
