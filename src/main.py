"""
Agent-Helpdesk 入口
"""
from src.core.logger import get_logger, setup_logging
from src.database.engine import init_db

logger = get_logger("main")


def main():
    """应用启动入口"""
    setup_logging()
    logger.info("Agent-Helpdesk 启动")
    init_db()
    logger.info("系统就绪，等待请求...")


if __name__ == "__main__":
    main()
