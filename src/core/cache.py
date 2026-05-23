"""
Redis 缓存层

- 会话状态缓存（加速 _restore / _persist_state）
- FAQ 热点问答缓存（LM 回复去重）
- 限流计数器

Redis 不可用时静默降级，不影响核心功能。
"""
import json
from typing import Optional
from src.core.logger import get_logger

logger = get_logger(__name__)

_redis = None


def get_redis():
    """惰性初始化 Redis 连接，返回 None 表示不可用"""
    global _redis
    if _redis is not None:
        return _redis

    from src.config import settings
    url = settings.REDIS_URL
    if not url:
        logger.info("REDIS_URL 未配置，Redis 缓存禁用")
        _redis = False
        return None

    try:
        import redis as redis_mod
        _redis = redis_mod.from_url(url, decode_responses=True, socket_timeout=2)
        _redis.ping()
        logger.info("Redis 连接成功", extra={"url": url})
        return _redis
    except Exception as e:
        logger.warning(f"Redis 连接失败，静默降级: {e}")
        _redis = False
        return None


# ── 会话缓存（TTL = 300s）──

SESSION_CACHE_TTL = 300  # 5 分钟


def cache_session(session_id: str, state_dict: dict):
    """将会话状态写入 Redis 缓存"""
    r = get_redis()
    if not r:
        return
    try:
        r.setex(f"session:{session_id}", SESSION_CACHE_TTL, json.dumps(state_dict, ensure_ascii=False))
    except Exception as e:
        logger.debug("Redis 会话缓存写入失败", extra={"error": str(e)})


def get_cached_session(session_id: str) -> Optional[dict]:
    """从 Redis 读取缓存的会话状态"""
    r = get_redis()
    if not r:
        return None
    try:
        data = r.get(f"session:{session_id}")
        if data:
            return json.loads(data)
    except Exception as e:
        logger.debug("Redis 会话缓存读取失败", extra={"error": str(e)})
    return None


def invalidate_session_cache(session_id: str):
    """清除会话缓存"""
    r = get_redis()
    if not r:
        return
    try:
        r.delete(f"session:{session_id}")
    except Exception:
        pass


# ── FAQ 热点缓存（TTL = 3600s）──

FAQ_CACHE_TTL = 3600  # 1 小时


def get_faq_cache(query: str) -> Optional[str]:
    """获取缓存的 FAQ 回复"""
    r = get_redis()
    if not r:
        return None
    try:
        key = f"faq:{query.strip().lower()[:100]}"
        return r.get(key)
    except Exception:
        return None


def set_faq_cache(query: str, answer: str):
    """缓存 FAQ 回复"""
    r = get_redis()
    if not r:
        return
    try:
        key = f"faq:{query.strip().lower()[:100]}"
        r.setex(key, FAQ_CACHE_TTL, answer)
    except Exception:
        pass


# ── 限流计数器（TTL = 60s）──

RATE_LIMIT_WINDOW = 60
RATE_LIMIT_MAX = 10  # 每分钟最多 10 次


def check_rate_limit(user_id: str) -> bool:
    """
    检查用户是否超出限流。
    返回 True = 允许通过，False = 被限流。
    """
    r = get_redis()
    if not r:
        return True  # Redis 不可用时不拦截
    try:
        key = f"ratelimit:{user_id}"
        count = r.incr(key)
        if count == 1:
            r.expire(key, RATE_LIMIT_WINDOW)
        return count <= RATE_LIMIT_MAX
    except Exception:
        return True
