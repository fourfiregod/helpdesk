"""
数据库引擎管理与初始化

支持 SQLite（默认）和 PostgreSQL 双模式。
通过 .env 的 DB_TYPE 一键切换：
  DB_TYPE=sqlite       → SQLite 文件数据库
  DB_TYPE=postgresql   → PostgreSQL（需配置 DB_DSN）
"""
from contextlib import contextmanager
from sqlmodel import SQLModel, create_engine, Session
from src.config import settings
from src.core.logger import get_logger

logger = get_logger("database.engine")


def _build_engine():
    """根据配置构建数据库引擎"""
    url = settings.DB_URL
    kwargs = {"echo": settings.DB_ECHO}

    if settings.DB_TYPE == "postgresql":
        # PostgreSQL: 连接池
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
        kwargs["pool_pre_ping"] = True  # 自动检测失效连接
        logger.info("数据库引擎: PostgreSQL", extra={"pool_size": 10, "max_overflow": 20})
    else:
        # SQLite: 允许多线程访问
        kwargs["connect_args"] = {"check_same_thread": False}
        logger.info("数据库引擎: SQLite", extra={"path": url.replace("sqlite:///", "")})

    return create_engine(url, **kwargs)


engine = _build_engine()


@contextmanager
def get_session():
    """获取数据库会话的上下文管理器（自动 commit / rollback）"""
    session = Session(engine)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db():
    """初始化创建表（幂等，已存在的表不会重复创建）"""
    logger.info("初始化数据库表结构", extra={"type": settings.DB_TYPE, "url": settings.DB_URL})
    SQLModel.metadata.create_all(engine)
    logger.info("数据库表结构初始化完成")


def reset_db():
    """删除全部表并重建（仅开发/测试用）"""
    logger.warning("重置数据库: 删除全部表并重建")
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    logger.info("数据库重置完成")


if __name__ == "__main__":
    from src.core.logger import setup_logging
    setup_logging()
    init_db()
