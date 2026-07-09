import re
from pydantic_settings import BaseSettings


_IDENTIFIER_RE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]{0,63}$')


class Settings(BaseSettings):
    db_host: str = ""
    db_port: int = 9030
    db_user: str = ""
    db_password: str = ""
    db_name: str = ""
    use_mock: bool = False
    cors_origins: str = "http://localhost:8888,http://127.0.0.1:8888,http://your-lan-ip:8888"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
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
