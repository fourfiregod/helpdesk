"""
MCP Server — 大嘴鸭 DarkDuck 智能客服系统外部工具接口

基于 Model Context Protocol (MCP) 标准协议，将客服系统核心能力
（知识库检索、会话管理、工单处理、质量监控）暴露为标准工具，
供任意 MCP Client（Claude Desktop、Cline、VS Code 等）调用。

启动方式:
    python -m src.mcp.server
    # 或
    python run_mcp.py

传输模式: HTTP SSE (Server-Sent Events)
默认地址: http://127.0.0.1:8100/sse
"""
import json

from mcp.server.fastmcp import FastMCP

from src.core.logger import get_logger

logger = get_logger(__name__)

mcp = FastMCP(
    "DarkDuck-Helpdesk",
)


# ═══════════════════════════════════════════════════════════════
#  1. 知识库检索 (Knowledge Base)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def search_knowledge(query: str, top_k: int = 3) -> str:
    """搜索客服知识库，返回最相关文档片段。

    用于回答用户关于物流时效、退款政策、投诉流程、商品信息等问题。
    知识库包含 5 份业务文档：物流政策、退款政策、FAQ、投诉流程、商品说明。

    Args:
        query: 用户的问题或搜索关键词（中文）
        top_k: 返回最相关的结果数量（默认 3，最大 5）
    """
    if top_k < 1 or top_k > 5:
        top_k = 3
    try:
        from src.rag.retriever import get_retriever
        results = get_retriever().retrieve(query, top_k=top_k)
        if not results:
            return "知识库中未找到相关内容。"
        parts = []
        for i, r in enumerate(results, 1):
            parts.append(
                f"[{i}] 来源: {r['source']} | 章节: {r['title']}\n"
                f"    置信度: {r['score']}\n"
                f"    内容: {r['content'][:500]}"
            )
        return "\n\n".join(parts)
    except Exception as e:
        logger.error("MCP search_knowledge 失败", extra={"error": str(e)})
        return f"查询失败: {e}"


@mcp.tool()
def list_knowledge_sources() -> str:
    """列出知识库中包含的所有文档及其切片数量。

    用于了解当前客服系统覆盖的业务范围。
    """
    try:
        from src.rag.knowledge_base import get_knowledge_base
        kb = get_knowledge_base()
        if not kb.chunks:
            return "知识库为空。"
        sources = {}
        for c in kb.chunks:
            source = c["source"]
            if source not in sources:
                sources[source] = {"count": 0, "titles": []}
            sources[source]["count"] += 1
            if c["title"] not in sources[source]["titles"]:
                sources[source]["titles"].append(c["title"])
        parts = [f"知识库共 {len(kb.chunks)} 个切片，覆盖 {len(sources)} 个文档:"]
        for src, info in sources.items():
            parts.append(f"\n  📄 {src} ({info['count']} 切片)")
            for t in info["titles"][:5]:
                parts.append(f"     └ {t}")
            if len(info["titles"]) > 5:
                parts.append(f"     └ ... 及其他 {len(info['titles']) - 5} 章节")
        return "\n".join(parts)
    except Exception as e:
        logger.error("MCP list_knowledge_sources 失败", extra={"error": str(e)})
        return f"查询失败: {e}"


# ═══════════════════════════════════════════════════════════════
#  2. 会话管理 (Session Management)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_session_info(session_id: str) -> str:
    """查询指定客服会话的详细信息。

    包括：当前 agent、状态（ACTIVE/AWAITING_HUMAN/COMPLETED）、
    意图分类、紧急程度、是否转人工、消息数量。

    Args:
        session_id: 会话 ID（格式 SES-XXXXXXXXXXXX）
    """
    try:
        from src.agents.graph import _restore
        state = _restore(session_id)
        if state is None:
            return f"会话 {session_id} 不存在。"
        info = {
            "session_id": state.session_id,
            "current_agent": state.current_agent,
            "status": state.status,
            "stage": state.stage,
            "intent": state.intent,
            "urgency": state.urgency,
            "order_id": state.order_id,
            "refund_amount": state.refund_amount,
            "is_escalated": state.is_escalated,
            "error_count": state.error_count,
            "current_ticket_id": state.current_ticket_id,
            "message_count": len(state.messages),
            "turns": len(state.messages) // 2,
        }
        return json.dumps(info, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"查询失败: {e}"


@mcp.tool()
def get_session_messages(session_id: str, limit: int = 10) -> str:
    """获取指定会话的完整对话历史消息。

    用于查看用户与客服之间的具体对话内容，理解上下文。

    Args:
        session_id: 会话 ID
        limit: 返回最近的消息条数（默认 10）
    """
    if limit < 1 or limit > 50:
        limit = 10
    try:
        from src.agents.graph import _restore
        state = _restore(session_id)
        if state is None:
            return f"会话 {session_id} 不存在。"
        msgs = state.messages[-limit:]
        lines = [f"会话 {session_id} 最近 {len(msgs)} 条消息:"]
        for i, m in enumerate(msgs, 1):
            role = m.get("role", "?")
            content = m.get("content", "")[:300]
            ts = m.get("timestamp", "")
            ts_str = f" [{ts}]" if ts else ""
            lines.append(f"\n  [{i}] {role}{ts_str}:")
            lines.append(f"      {content}")
        return "\n".join(lines)
    except Exception as e:
        return f"查询失败: {e}"


@mcp.tool()
def list_active_sessions() -> str:
    """列出当前系统中的活跃客服会话。

    返回每个会话的 ID、用户名、状态、当前 Agent、最后更新时间。
    """
    try:
        from src.database.engine import get_session as db_session
        from src.database.models import InteractionSession
        with db_session() as s:
            records = (
                s.query(InteractionSession)
                .order_by(InteractionSession.updated_at.desc())
                .limit(20)
                .all()
            )
        if not records:
            return "暂无活跃会话。"
        sessions = []
        for r in records:
            sessions.append({
                "session_id": r.session_id,
                "user_id": r.user_id or "(anonymous)",
                "status": r.status,
                "agent": r.current_agent,
                "updated_at": str(r.updated_at),
            })
        return json.dumps(sessions, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"查询失败: {e}"


# ═══════════════════════════════════════════════════════════════
#  3. 工单管理 (Ticket Management)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_ticket_status(ticket_id: str) -> str:
    """查询工单的当前处理状态和详细信息。

    工单类型包括：
    - refund_approval: 大额退款审批（> $50）
    - human_escalation: 投诉/问题升级

    Args:
        ticket_id: 工单 ID（格式 REF-XXXXXXXXXXXX 或 ESC-XXXXXXXXXXXX）
    """
    try:
        from src.database.engine import get_session as db_session
        from src.database.models import InternalTicket
        with db_session() as s:
            ticket = s.get(InternalTicket, ticket_id)
            if not ticket:
                return f"工单 {ticket_id} 不存在。"
            details = ticket.get_details()
            return json.dumps(
                {
                    "ticket_id": ticket.ticket_id,
                    "session_id": ticket.session_id,
                    "type": ticket.ticket_type,
                    "status": ticket.status,
                    "details": details,
                    "created_at": str(ticket.created_at),
                },
                ensure_ascii=False,
                indent=2,
            )
    except Exception as e:
        return f"查询失败: {e}"


@mcp.tool()
def list_pending_tickets() -> str:
    """列出所有待审批（PENDING）的人工工单。

    主管可以通过此工具查看当前积压的待审批退款和投诉工单。
    """
    try:
        from src.database.engine import get_session as db_session
        from src.database.models import InternalTicket
        with db_session() as s:
            records = (
                s.query(InternalTicket)
                .filter(InternalTicket.status == "PENDING")
                .order_by(InternalTicket.created_at.desc())
                .all()
            )
        if not records:
            return "当前没有待审批的工单。"
        tickets = []
        for t in records:
            info = {
                "ticket_id": t.ticket_id,
                "session_id": t.session_id,
                "type": t.ticket_type,
                "created_at": str(t.created_at),
            }
            details = t.get_details()
            if details.get("refund_amount"):
                info["refund_amount"] = details["refund_amount"]
            if details.get("order_id"):
                info["order_id"] = details["order_id"]
            tickets.append(info)
        return json.dumps(tickets, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"查询失败: {e}"


# ═══════════════════════════════════════════════════════════════
#  4. 质量监控 (Quality Metrics)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_quality_metrics() -> str:
    """获取客服系统质量统计数据。

    包括：
    - 自动评分均值（综合/准确度/有用度/友好度）
    - 用户反馈统计（👍 up / 👎 down）
    - 各意图维度评分
    - 累计 Token 花费
    """
    try:
        from src.database.engine import get_session as db_session
        from src.database.models import ConversationMetrics
        with db_session() as s:
            records = s.query(ConversationMetrics).all()
        if not records:
            return "暂无评估数据。系统运行对话后会自动产生。"
        scored = [r for r in records if r.score_overall is not None]
        feedbacks = [r for r in records if r.user_feedback is not None]

        by_intent = {}
        for r in scored:
            intent = r.intent or "unknown"
            if intent not in by_intent:
                by_intent[intent] = {"count": 0, "total": 0.0}
            by_intent[intent]["count"] += 1
            by_intent[intent]["total"] += r.score_overall or 0

        metrics = {
            "total_evaluations": len(scored),
            "avg_overall": round(sum(r.score_overall or 0 for r in scored) / len(scored), 2) if scored else 0,
            "avg_accuracy": round(sum(r.score_accuracy or 0 for r in scored) / len(scored), 2) if scored else 0,
            "avg_helpfulness": round(sum(r.score_helpfulness or 0 for r in scored) / len(scored), 2) if scored else 0,
            "avg_friendliness": round(sum(r.score_friendliness or 0 for r in scored) / len(scored), 2) if scored else 0,
            "feedback": {
                "up": sum(1 for r in feedbacks if r.user_feedback == "up"),
                "down": sum(1 for r in feedbacks if r.user_feedback == "down"),
                "satisfaction_ratio": (
                    round(
                        sum(1 for r in feedbacks if r.user_feedback == "up")
                        / len(feedbacks) * 100,
                        1,
                    )
                    if feedbacks
                    else 0
                ),
            },
            "total_token_cost_usd": round(sum(r.token_cost_usd or 0 for r in records), 6),
            "by_intent": {k: {"count": v["count"], "avg_score": round(v["total"] / v["count"], 2)} for k, v in by_intent.items()},
        }
        return json.dumps(metrics, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"查询失败: {e}"


@mcp.tool()
def get_session_traces(session_id: str) -> str:
    """获取指定会话的调用链审计细节与财务开销。

    包括每次 LLM 调用的 token 数、延迟、花费等，用于排查问题和成本分析。

    Args:
        session_id: 会话 ID
    """
    try:
        from src.database.engine import get_session as db_session
        from src.database.models import AgentAuditLog
        with db_session() as s:
            records = (
                s.query(AgentAuditLog)
                .filter(AgentAuditLog.session_id == session_id)
                .order_by(AgentAuditLog.start_time.desc())
                .all()
            )
        if not records:
            return f"会话 {session_id} 暂无审计记录。"
        traces = []
        for t in records:
            traces.append({
                "span_name": t.span_name,
                "status": t.status,
                "latency_ms": round(t.latency_ms, 1),
                "input_tokens": t.input_tokens,
                "output_tokens": t.output_tokens,
                "cost_usd": round(t.cost_usd, 6),
                "start_time": str(t.start_time),
                "error": t.error_message,
            })
        total_cost = sum(t["cost_usd"] for t in traces)
        result = {
            "session_id": session_id,
            "total_spans": len(traces),
            "total_cost_usd": round(total_cost, 6),
            "failed_spans": sum(1 for t in traces if t["status"] == "FAILED"),
            "traces": traces,
        }
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"查询失败: {e}"


# ═══════════════════════════════════════════════════════════════
#  Resources（MCP 资源端点）
# ═══════════════════════════════════════════════════════════════

@mcp.resource("system://status")
def system_status() -> str:
    """系统健康状态与配置概览"""
    try:
        from src.config import settings
        from src.database.engine import get_session as db_session
        from src.database.models import InteractionSession, ConversationMetrics

        with db_session() as s:
            session_count = s.query(InteractionSession).count()
            eval_count = s.query(ConversationMetrics).count()

        status = {
            "service": "DarkDuck Helpdesk",
            "version": "0.3.0",
            "status": "running",
            "llm_provider": "DeepSeek Chat",
            "embedding": "BAAI/bge-small-zh (local)",
            "database": settings.DB_TYPE,
            "redis": "configured" if settings.REDIS_URL else "not configured",
            "mcp": "active",
            "stats": {
                "total_sessions": session_count,
                "total_evaluations": eval_count,
            },
        }
        return json.dumps(status, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"status": "error", "message": str(e)})


# ═══════════════════════════════════════════════════════════════
#  入口
# ═══════════════════════════════════════════════════════════════

def start(host: str = "127.0.0.1", port: int = 8100):
    """启动 MCP Server（HTTP SSE 传输模式）

    使用 uvicorn 运行 MCP 的 SSE 应用。

    Args:
        host: 监听地址（默认 127.0.0.1）
        port: 监听端口（默认 8100）
    """
    import uvicorn
    logger.info(f"MCP Server 启动 → http://{host}:{port}/sse")
    print(f"\n  🦆 DarkDuck MCP Server 已就绪")
    print(f"  ─────────────────────────────")
    print(f"  地址: http://{host}:{port}/sse")
    print(f"  工具: search_knowledge, get_session_info, get_session_messages,")
    print(f"        list_active_sessions, get_ticket_status, list_pending_tickets,")
    print(f"        get_quality_metrics, get_session_traces, list_knowledge_sources")
    print(f"  资源: system://status\n")
    uvicorn.run(mcp.sse_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    start()
