"""
结构化日志：统一日志配置，替代 print()。
"""
import logging
import sys
from pathlib import Path

from src.config import settings




class StructuredFormatter(logging.Formatter):
    """带结构化字段的日志格式化器"""

    def format(self, record: logging.LogRecord) -> str:
        # 基础格式
        timestamp = self.formatTime(record, datefmt="%H:%M:%S")
        level = record.levelname.ljust(5)
        module = record.name
        msg = record.getMessage()

        # 附加的 extra 字段
        extra = ""
        extra_keys = [k for k in dir(record) if k.startswith("_extra_")]
        if extra_keys:
            pairs = []
            for k in sorted(extra_keys):
                key = k.replace("_extra_", "")
                val = getattr(record, k)
                pairs.append(f"{key}={val}")
            extra = "  {" + ", ".join(pairs) + "}"

        return f"[{timestamp}] {level} {module} → {msg}{extra}"




_initialized = False


def setup_logging():
    """配置全局日志（应用启动时调用一次）"""
    global _initialized
    if _initialized:
        return

    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    formatter = StructuredFormatter()

    # 控制台输出
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    # 根 logger 配置
    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(console_handler)

    # 文件输出（如果配置了 LOG_FILE）
    if settings.LOG_FILE:
        log_path = Path(settings.LOG_FILE)
        if not log_path.is_absolute():
            log_path = Path(settings.project_root) / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = logging.FileHandler(str(log_path), encoding="utf-8")
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    _initialized = True




def get_logger(name: str) -> logging.Logger:
    """获取一个带 extra 便捷方法的日志器。"""
    logger = logging.getLogger(name)

    # 注入便捷方法，让 extra 自动带上 _extra_ 前缀
    original_info = logger.info
    original_error = logger.error
    original_warning = logger.warning
    original_debug = logger.debug

    def _log_with_extra(level_func, msg, extra=None, **kwargs):
        if extra:
            # 把级别名转成数字，如 "INFO" → 20
            level_name = level_func.__name__.upper()
            numeric_level = getattr(logging, level_name, logging.INFO)
            record = logging.LogRecord(
                name=name, level=numeric_level,
                pathname="", lineno=0, msg=msg, args=(), exc_info=None
            )
            for k, v in extra.items():
                setattr(record, f"_extra_{k}", v)
            logger.handle(record)
        else:
            level_func(msg, **kwargs)

    logger.info = lambda msg, extra=None, **kw: _log_with_extra(original_info, msg, extra, **kw)  # type: ignore
    logger.error = lambda msg, extra=None, **kw: _log_with_extra(original_error, msg, extra, **kw)  # type: ignore
    logger.warning = lambda msg, extra=None, **kw: _log_with_extra(original_warning, msg, extra, **kw)  # type: ignore
    logger.debug = lambda msg, extra=None, **kw: _log_with_extra(original_debug, msg, extra, **kw)  # type: ignore

    return logger
