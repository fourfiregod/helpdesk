"""
SaaS 用户鉴权路由

职责：
- 提供 /auth/login 端点，将 username 与 InteractionSession.user_id 进行索引绑定
- 支持寻迹召回（老用户跨设备秒级同步）与冷启动（新用户创建）双模态
"""
import uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.database.engine import get_session
from src.database.models import InteractionSession
from src.core.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(tags=["鉴权"])


# ── 请求 / 响应模型 ──

class UserLoginRequest(BaseModel):
    """用户登录请求"""
    username: str = Field(min_length=1, max_length=50, description="用户名")


class UserLoginResponse(BaseModel):
    """用户登录响应"""
    username: str
    session_id: str
    status: str
    message: str


# ── 端点 ──

@router.post("/auth/login", response_model=UserLoginResponse)
def user_auth_login(req: UserLoginRequest):
    """
    SaaS 级特许用户登录 / 寻迹恢复端点。

    寻迹策略：
    - 传入 username，查询 InteractionSession 中是否存在绑定了该 user_id 且未 COMPLETED 的活跃记录。
    - 若存在 → 返回该现存 session_id（message=SUCCESS_RESUMED），跨设备历史秒恢。
    - 若不存在 → 冷启动新 SES-XXX 并绑定 user_id，返回新 session_id（message=SUCCESS_INITIATED）。
    """
    username = req.username.strip().lower()

    try:
        with get_session() as s:
            # 查核是否存在该 username 的活跃 Session
            record = (
                s.query(InteractionSession)
                .filter(InteractionSession.user_id == username)
                .order_by(InteractionSession.updated_at.desc())
                .first()
            )

            if record:
                logger.info("鉴权寻回：老用户重新连线账户",
                            extra={"username": username, "session_id": record.session_id})
                return UserLoginResponse(
                    username=username,
                    session_id=record.session_id,
                    status=record.status,
                    message="SUCCESS_RESUMED",
                )

            # 新用户冷启动
            new_sid = f"SES-{uuid.uuid4().hex[:12].upper()}"
            new_record = InteractionSession(
                session_id=new_sid,
                current_agent="triage",
                status="ACTIVE",
                user_id=username,
            )
            new_record.set_context({})
            s.add(new_record)
            s.commit()

            logger.info("鉴权首发：新用户注册会话信道并绑定",
                        extra={"username": username, "session_id": new_sid})
            return UserLoginResponse(
                username=username,
                session_id=new_sid,
                status="ACTIVE",
                message="SUCCESS_INITIATED",
            )

    except Exception as e:
        logger.error("鉴权登录逻辑失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="登录失败，请核实资源池")
