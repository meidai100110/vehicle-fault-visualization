import logging
from sqlalchemy import create_engine, text, event
from sqlalchemy.engine.url import URL
from sqlalchemy.pool import QueuePool
from .config import settings

logger = logging.getLogger(__name__)


def _make_engine():
    url = URL.create(
        drivername="mysql+pymysql",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(
        url,
        poolclass=QueuePool,
        pool_size=8,           # 常驻连接，足够覆盖单用户两阶段峰值(5+2=7)
        max_overflow=16,       # 突发峰值扩容（多用户并发）
        pool_timeout=20,       # 等待连接超时，< 前端超时(60s)
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 10,
            "read_timeout": 90,
            "write_timeout": 30,
        },
    )

    # 每条新连接建立后设置 Doris 会话级超时
    # query_timeout：单条 SQL 最长执行秒数，超时直接报错释放连接，防止慢查询占满连接池
    @event.listens_for(engine, "connect")
    def _set_session_vars(dbapi_conn, conn_rec):
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("SET query_timeout = 80000")  # 单位毫秒，80s < read_timeout(90s)
        except Exception as e:
            logger.warning("set query_timeout failed: %s", e)
        finally:
            cursor.close()

    return engine


engine = _make_engine()


def get_conn():
    from fastapi import HTTPException
    # MOCK 模式短路：不连 DB，路由内会通过 _use_mock() 判定返回假数据
    if settings.use_mock:
        yield None
        return
    try:
        with engine.connect() as conn:
            yield conn
    except Exception as e:
        logger.error("DB connection failed: %s", e)
        raise HTTPException(status_code=503, detail="数据库暂时不可用")


def ping_db() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
