from src.time_utils import get_local_time
"""
API 服务层 — FastAPI

对外暴露 RESTful 接口，供用户/前端调用。
内部调用 Graph 状态机引擎，不直接操作 LLM。
"""
import uuid
import uvicorn
import asyncio
import queue
import threading
import json
from datetime import timezone, timedelta
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from datetime import datetime, timezone, timedelta
from src.core.logger import get_logger
from src.auth.router import router as auth_router
from src.database.engine import init_db, get_session
from src.database.models import InteractionSession
from src.agents.state_machine import AgentState
from src.agents.graph import run_graph, _restore

logger = get_logger(__name__)

# ── 北京时间辅助函数：将 naive UTC datetime 转为北京时间 (UTC+8) ISO 字符串 ──
def _cst_iso(dt) -> str:
    """将 naive UTC datetime 加上 8 小时，返回北京时间 ISO 字符串"""
    if dt is None:
        return ""
    cst = dt + timedelta(hours=8)
    return cst.isoformat()


# ── 请求/响应模型 ──


class ChatRequest(BaseModel):
    """聊天请求"""
    session_id: str | None = Field(
        default=None,
        description="已有会话 ID，不传则创建新会话",
        examples=["SES-ABC123"],
    )
    message: str = Field(min_length=1, description="用户消息内容")


class ChatResponse(BaseModel):
    """聊天响应"""
    session_id: str
    reply: str
    agent: str
    status: str
    intent: str | None = None
    urgency: str | None = None
    is_escalated: bool = False


class SessionInfo(BaseModel):
    """会话详情"""
    session_id: str
    agent: str
    status: str
    intent: str | None = None
    urgency: str | None = None
    is_escalated: bool = False
    error_count: int = 0
    message_count: int = 0
    updated_at: str | None = None
    user_id: str | None = None
    messages: list[dict] = []


class TraceAuditInfo(BaseModel):
    """Trace审计明细载荷"""
    trace_id: str
    span_name: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    cost_usd: float
    status: str
    start_time: str
    details: dict


class TicketInfo(BaseModel):
    """工单信息"""
    ticket_id: str
    session_id: str
    ticket_type: str
    status: str
    details: dict
    created_at: str


# ── App ──

@asynccontextmanager
async def lifespan(app: FastAPI):
    """服务启动时初始化数据库"""
    logger.info("API 服务启动")
    try:
        init_db()
        logger.info("数据库初始化完成")
    except Exception as e:
        logger.error("数据库初始化失败", extra={"error": str(e)})
        raise
    yield

app = FastAPI(
    title="大嘴鸭 Agent-Helpdesk",
    description="智能客服 + 工单 Agent 协作系统",
    version="0.1.0",
    lifespan=lifespan,
)

# ── CORS（允许浏览器前端跨域调用）──
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)


# ── 端点 ──


@app.get("/", tags=["系统"])
def health():
    """健康检查"""
    return {
        "service": "大嘴鸭 Agent-Helpdesk",
        "version": "0.1.0",
        "status": "running",
    }


@app.post("/chat/stream", tags=["聊天"])
async def chat_stream(req: ChatRequest):
    """
    流式发送用户消息，利用 Server-Sent Events (SSE) 逐字推送回复，并仿真返回状态机元数据载荷。
    """
    session_id = req.session_id

    # ── Redis 限流检查 ──
    limit_user = session_id or req.message[:20]
    from src.core.cache import check_rate_limit
    if not check_rate_limit(limit_user):
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")

    # 1. 自动懒初始化创建会话 ID
    if not session_id:
        session_id = f"SES-{uuid.uuid4().hex[:12].upper()}"
        try:
            with get_session() as s:
                record = InteractionSession(
                    session_id=session_id,
                    current_agent="triage",
                    status="ACTIVE",
                )
                record.set_context({})
                s.add(record)
                s.commit()
            logger.info("流会话创建就绪", extra={"session_id": session_id})
        except Exception as e:
            logger.error("流模式创建会话异常", extra={"error": str(e)})
            raise HTTPException(status_code=500, detail="会话冷启动失败")

    async def event_generator():
        # 建立线程安全的安全中转队列
        q = queue.Queue()
        
        # 定义子线程任务：驱动同步有向图运算
        def run_state_machine_worker():
            # 引入全局共享 trace 环境并在线程级别进行上下文激活设定
            from src.core.tracer import set_trace_context, token_queue_var
            set_trace_context(session_id)
            token_queue_var.set(q)

            # 恢复会话状态
            state = _restore(session_id)
            if state is None:
                state = AgentState(
                    session_id=session_id,
                    messages=[],
                    current_agent="triage",
                    status="ACTIVE",
                )

            state.messages.append({"role": "user", "content": req.message, "timestamp": get_local_time().isoformat()})

            try:
                result = run_graph(state)
                # 流任务处理完毕，向主队列投递特殊核标记
                q.put(("[DONE]", result))
            except Exception as e:
                logger.error("子线程 Graph 运行挂起失败", extra={"error": str(e)})
                q.put(("[ERROR]", str(e)))

        # 启动后台运算子线程，保护主协程高并发处理不受阻塞
        t = threading.Thread(target=run_state_machine_worker)
        t.daemon = True
        t.start()

        # ── 异步 Event 极速轮询广播大嘴鸭 ──
        while True:
            try:
                # 使用无阻塞 get_nowait
                item = q.get_nowait()
                
                if isinstance(item, tuple) and item[0] == "[DONE]":
                    # 状态机成功运算出最终结果结构
                    res_state = item[1]
                    
                    # 同步获取下最新的时间戳
                    updated_at_str = ""
                    try:
                        with get_session() as s:
                            record = s.get(InteractionSession, session_id)
                            if record:
                                updated_at_str = str(record.updated_at)
                    except Exception:
                        pass

                    # 给前端推送一包 meta 元数据，便于状态指示灯和 traces 即刻刷写
                    meta_payload = {
                        "session_id": session_id,
                        "agent": res_state.current_agent,
                        "status": res_state.status,
                        "intent": res_state.intent,
                        "urgency": res_state.urgency,
                        "is_escalated": res_state.is_escalated,
                        "updated_at": updated_at_str,
                        "done": True
                    }
                    yield f"data: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"
                    break
                    
                elif isinstance(item, tuple) and item[0] == "[ERROR]":
                    yield f"data: {json.dumps({'error': item[1]}, ensure_ascii=False)}\n\n"
                    break
                    
                else:
                    # 投递单个流字符 Token
                    yield f"data: {json.dumps({'token': item}, ensure_ascii=False)}\n\n"
                    
            except queue.Empty:
                # 队列暂空，非阻塞极轻微睡眠 20ms 出让 CPU，大嘴鸭畅通呼吸
                await asyncio.sleep(0.015)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/chat", response_model=ChatResponse, tags=["聊天"])
def chat(req: ChatRequest):
    """
    发送用户消息，返回助手回复。

    新用户不传 session_id → 自动创建会话。
    已有会话传入 session_id → 续聊，状态机自动恢复上下文。
    """
    session_id = req.session_id

    # ── 新建会话 ──
    if not session_id:
        session_id = f"SES-{uuid.uuid4().hex[:12].upper()}"
        try:
            with get_session() as s:
                record = InteractionSession(
                    session_id=session_id,
                    current_agent="triage",
                    status="ACTIVE",
                )
                record.set_context({})
                s.add(record)
                s.commit()
            logger.info("新会话创建", extra={"session_id": session_id})
        except Exception as e:
            logger.error("创建会话失败", extra={"error": str(e)})
            raise HTTPException(status_code=500, detail="创建会话失败")

    # ── 全局 Trace 环境冷启动绑定 ──
    from src.core.tracer import set_trace_context
    set_trace_context(session_id)

    # ── 恢复或新建状态 ──
    state = _restore(session_id)
    if state is None:
        state = AgentState(
            session_id=session_id,
            messages=[],
            current_agent="triage",
            status="ACTIVE",
        )

    # ── 追加用户消息 ──
    state.messages.append({"role": "user", "content": req.message, "timestamp": get_local_time().isoformat()})

    # ── 跑状态机 ──
    try:
        result = run_graph(state)
    except Exception as e:
        logger.error("状态机执行失败", extra={
            "session_id": session_id,
            "error": str(e),
        })
        raise HTTPException(status_code=500, detail="处理消息时出错")

    # ── 提取助手回复 ──
    reply = ""
    for m in reversed(result.messages):
        if m["role"] == "assistant":
            reply = m["content"]
            break

    return ChatResponse(
        session_id=session_id,
        reply=reply,
        agent=result.current_agent,
        status=result.status,
        intent=result.intent,
        urgency=result.urgency,
        is_escalated=result.is_escalated,
    )


@app.get("/sessions/{session_id}", response_model=SessionInfo, tags=["会话"])
def read_session_info(session_id: str):
    """查看会话当前状态"""
    state = _restore(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    updated_at_str = ""
    u_id = None
    try:
        with get_session() as s:
            record = s.get(InteractionSession, session_id)
            if record:
                updated_at_str = _cst_iso(record.updated_at)
                u_id = record.user_id
    except Exception:
        pass

    return SessionInfo(
        session_id=state.session_id,
        agent=state.current_agent,
        status=state.status,
        intent=state.intent,
        urgency=state.urgency,
        is_escalated=state.is_escalated,
        error_count=state.error_count,
        message_count=len(state.messages),
        updated_at=updated_at_str,
        user_id=u_id,
        messages=state.messages,
    )


@app.get("/sessions", response_model=list[SessionInfo], tags=["会话"])
def list_sessions():
    """
    列出数据库中所有活跃会话，按照最后更新时间 (updated_at) 降序排列。
    """
    try:
        with get_session() as s:
            records = s.query(InteractionSession).order_by(InteractionSession.updated_at.desc()).all()
            # 在 with 会话内部进行 Pydantic 映射，阻断延迟加载 Detached 游离实体报错
            data = []
            for r in records:
                updated_at_utc = r.updated_at
                updated_at_str = _cst_iso(updated_at_utc)
                data.append(
                    SessionInfo(
                        session_id=r.session_id,
                        agent=r.current_agent,
                        status=r.status,
                        intent=None, # 空值保底由 /chat 自行维护气泡
                        urgency=None,
                        is_escalated=False,
                        error_count=0,
                        message_count=0,
                        updated_at=updated_at_str,
                        user_id=r.user_id,
                        messages=[],
                    )
                )
    except Exception as e:
        logger.error("列出会话失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="列出会话失败")

    return data

@app.get("/sessions/{session_id}/traces", response_model=list[TraceAuditInfo], tags=["会话"])
def read_session_traces(session_id: str):
    """
    获取指定会话下产生的全部调用链调用链审计细节与财务开销。
    """
    from src.database.models import AgentAuditLog

    try:
        with get_session() as s:
            logs = (
                s.query(AgentAuditLog)
                .filter(AgentAuditLog.session_id == session_id)
                .order_by(AgentAuditLog.start_time.asc())
                .all()
            )
            # ── 关键修复 (HITL & Observability)：在 with 块生命周期内立即加载完毕所有字段，防止游离实体 DetachedInstanceError ──
            data = [
                TraceAuditInfo(
                    trace_id=log.trace_id,
                    span_name=log.span_name,
                    latency_ms=log.latency_ms,
                    input_tokens=log.input_tokens,
                    output_tokens=log.output_tokens,
                    cost_usd=log.cost_usd,
                    status=log.status,
                    start_time=_cst_iso(log.start_time),
                    details=log.get_details(),
                )
                for log in logs
            ]
    except Exception as e:
        logger.error("获取 Trace 审计链失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="获取Trace审计失败")

    return data


@app.get("/tickets", response_model=list[TicketInfo], tags=["工单"])
def list_tickets(status: str | None = None):
    """
    查看工单列表。
    - 不传 status → 返回全部
    - status=PENDING → 只看待处理
    """
    from src.database.models import InternalTicket

    try:
        with get_session() as s:
            q = s.query(InternalTicket)
            if status:
                q = q.filter(InternalTicket.status == status)
            tickets = q.all()
            
            # ── 关键修复：必须在 with 会话存活作用域内部映射为 DTO，彻底封杀游离实体延迟加载 Detached 报错 ──
            data = [
                TicketInfo(
                    ticket_id=t.ticket_id,
                    session_id=t.session_id,
                    ticket_type=t.ticket_type,
                    status=t.status,
                    details=t.get_details(),
                    created_at=_cst_iso(t.created_at),
                )
                for t in tickets
            ]
    except Exception as e:
        logger.error("查询工单失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="查询工单失败")

    return data


@app.post("/tickets/{ticket_id}/approve", tags=["工单"])
def approve_ticket(ticket_id: str):
    """
    批准指定的工单（大额退款审批等）。
    审批通过后，会自动唤醒相应的 AgentState 会话运行完结。
    """
    from src.database.models import InternalTicket

    session_id = ""
    try:
        with get_session() as s:
            ticket = s.get(InternalTicket, ticket_id)
            if not ticket:
                raise HTTPException(status_code=404, detail="工单不存在")
            if ticket.status != "PENDING":
                raise HTTPException(status_code=400, detail=f"工单当前状态为 {ticket.status}，无法重复审批")
            
            ticket.status = "APPROVED"
            session_id = ticket.session_id
            s.add(ticket)
            s.commit()
            logger.info("工单审批通过", extra={"ticket_id": ticket_id, "session_id": session_id})
    except HTTPException:
        raise
    except Exception as e:
        logger.error("审批工单失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="审批失败")

    # ── 自动唤醒并继续运行状态机完成闭环 ──
    state = _restore(session_id)
    if state:
        logger.info("正在唤醒并驱动会话状态机...", extra={"session_id": session_id})
        # 恢复 ACTIVE 状态，并直接就地执行最终状态更新
        state.status = "ACTIVE"
        state.is_escalated = False
        state.current_ticket_id = None
        state.current_agent = "triage"
        state.stage = "hitl_approved_done"
        
        # 注入正式的主管特批通过回复
        state.messages.append({
            "role": "assistant",
            "content": f"【主管审批通过】您申请的 ${state.refund_amount or 0:.0f} 美元退款已被批准并由系统执行退还！预计 3-10 个工作日原路退回到您的支付账户。",
            "timestamp": get_local_time().isoformat(),
        })
        
        # 保存这轮闭环状态回到数据库，完成挂起解锁
        from src.agents.graph import _persist_state
        _persist_state(session_id, state.model_dump(mode="json"))

    return {"status": "SUCCESS", "message": f"工单 {ticket_id} 已成功批准流程并自动闭环唤醒。"}


@app.post("/tickets/{ticket_id}/reject", tags=["工单"])
def reject_ticket(ticket_id: str):
    """
    驳回/拒绝指定的工单。
    """
    from src.database.models import InternalTicket

    session_id = ""
    try:
        with get_session() as s:
            ticket = s.get(InternalTicket, ticket_id)
            if not ticket:
                raise HTTPException(status_code=404, detail="工单不存在")
            if ticket.status != "PENDING":
                raise HTTPException(status_code=400, detail=f"工单当前状态为 {ticket.status}，无法重复审批")
            
            ticket.status = "REJECTED"
            session_id = ticket.session_id
            s.add(ticket)
            s.commit()
            logger.info("工单审批拒绝", extra={"ticket_id": ticket_id, "session_id": session_id})
    except HTTPException:
        raise
    except Exception as e:
        logger.error("驳回工单失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="操作失败")

    # ── 自动唤醒 ──
    state = _restore(session_id)
    if state:
        logger.info("正在唤醒并驱动会话状态机...", extra={"session_id": session_id})
        state.status = "ACTIVE"
        state.is_escalated = False
        state.current_ticket_id = None
        state.current_agent = "triage"
        state.stage = "hitl_rejected_done"
        state.messages.append({
            "role": "assistant",
            "content": "【审批未通过】抱歉，您的退款申请由于未能满足退款政策要求已被主管驳回。如需修改退款金额或提供补充照片凭证可以继续告诉我。",
            "timestamp": get_local_time().isoformat(),
        })
        
        from src.agents.graph import _persist_state
        _persist_state(session_id, state.model_dump(mode="json"))

    return {"status": "SUCCESS", "message": f"工单 {ticket_id} 已驳回，会话已自动恢复。"}


@app.post("/feedback", tags=["评估"])
def submit_feedback(session_id: str, message_idx: int, feedback: str):
    """
    用户对某条 assistant 回复提交反馈 (up/down)
    message_idx 是 messages 数组中的索引
    """
    if feedback not in ("up", "down"):
        raise HTTPException(status_code=400, detail="feedback 必须为 up 或 down")

    from src.database.models import ConversationMetrics

    try:
        with get_session() as s:
            # 更新最新一条与该 session 匹配的记录
            record = (
                s.query(ConversationMetrics)
                .filter(ConversationMetrics.session_id == session_id)
                .order_by(ConversationMetrics.id.desc())
                .first()
            )
            if record:
                record.user_feedback = feedback
                from src.time_utils import get_local_time
                record.user_feedback_at = get_local_time().isoformat()
                s.add(record)
                s.commit()
                logger.info("用户反馈提交", extra={"session": session_id, "feedback": feedback})
                return {"status": "ok", "feedback": feedback}
            else:
                # 没有评估记录，创建一个简单记录
                metric = ConversationMetrics(
                    session_id=session_id,
                    user_feedback=feedback,
                    user_feedback_at=get_local_time().isoformat(),
                    created_at=get_local_time().isoformat(),
                )
                s.add(metric)
                s.commit()
                return {"status": "ok", "feedback": feedback}
    except Exception as e:
        logger.error("提交反馈失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="提交反馈失败")


@app.get("/metrics", tags=["评估"])
def get_metrics():
    """获取对话质量统计数据"""
    from src.database.models import ConversationMetrics

    try:
        with get_session() as s:
            records = s.query(ConversationMetrics).all()
    except Exception as e:
        logger.error("查询评估数据失败", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="查询失败")

    if not records:
        return {
            "total_evals": 0,
            "avg_overall": 0,
            "avg_accuracy": 0,
            "avg_helpfulness": 0,
            "avg_friendliness": 0,
            "total_cost": 0,
            "feedback_up": 0,
            "feedback_down": 0,
            "by_intent": {},
        }

    scored = [r for r in records if r.score_overall is not None]
    feedbacks = [r for r in records if r.user_feedback is not None]

    # 按意图分组
    by_intent: dict = {}
    for r in scored:
        intent = r.intent or "unknown"
        if intent not in by_intent:
            by_intent[intent] = {"count": 0, "total_score": 0.0}
        by_intent[intent]["count"] += 1
        by_intent[intent]["total_score"] += (r.score_overall or 0)

    for k, v in by_intent.items():
        v["avg"] = round(v["total_score"] / v["count"], 2)

    return {
        "total_evals": len(scored),
        "avg_overall": round(sum(r.score_overall or 0 for r in scored) / len(scored), 2) if scored else 0,
        "avg_accuracy": round(sum(r.score_accuracy or 0 for r in scored) / len(scored), 2) if scored else 0,
        "avg_helpfulness": round(sum(r.score_helpfulness or 0 for r in scored) / len(scored), 2) if scored else 0,
        "avg_friendliness": round(sum(r.score_friendliness or 0 for r in scored) / len(scored), 2) if scored else 0,
        "total_cost": round(sum(r.token_cost_usd or 0 for r in records), 6),
        "feedback_up": sum(1 for r in feedbacks if r.user_feedback == "up"),
        "feedback_down": sum(1 for r in feedbacks if r.user_feedback == "down"),
        "by_intent": by_intent,
    }


# ── 启动入口 ──

def start(host: str = "0.0.0.0", port: int = 8000):
    """启动开发服务器"""
    logger.info(f"API 服务启动 → http://{host}:{port}")
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    start()
