"""
Agent 状态机引擎 — LangGraph StateGraph

真正的 LangGraph：节点只做分内事，路由由条件边（Conditional Edge）在外面声明。
每次 Node 执行后自动持久化到 SQLite。
"""
from langgraph.graph import StateGraph, END, START
from langgraph.checkpoint.memory import MemorySaver

from src.agents.state_machine import AgentState
from src.agents.nodes import triage_node, rag_node, action_node, human_node
from src.agents.compressor import compress_context, extract_memory
from src.database.engine import get_session
from src.database.models import InteractionSession
from src.core.logger import get_logger

logger = get_logger(__name__)


# ════════════════════════════════════════════════════
#  定义节点函数 — 适配 LangGraph 的 StateGraph
#  每个 Node 接收 AgentState，返回 dict 更新
# ════════════════════════════════════════════════════

def langgraph_triage(state: AgentState) -> dict:
    """Triage 节点包装：调用 triage_node 并持久化"""
    result = triage_node(state)
    # 持久化：每次 Node 执行后立即落盘
    _persist_state(state.session_id, result)
    return result


def langgraph_rag(state: AgentState) -> dict:
    result = rag_node(state)
    _persist_state(state.session_id, result)
    return result


def langgraph_action(state: AgentState) -> dict:
    result = action_node(state)
    _persist_state(state.session_id, result)
    return result


def langgraph_human(state: AgentState) -> dict:
    result = human_node(state)
    _persist_state(state.session_id, result)
    return result


# ════════════════════════════════════════════════════
#  条件边路由器 — 路由逻辑在这里，不在 Node 内部
# ════════════════════════════════════════════════════

def triage_router(state: AgentState) -> str:
    """Triage 完成后决定下一站"""
    # 连续失败 ≥3 次 → 强制转人工
    if state.error_count >= 3:
        logger.warning("Triage 连续失败 3 次，强制转人工")
        return "human"

    routing = {
        "refund": "action",
        "logistics": "rag",
        "policy": "rag",
        "complaint": "human",
        "general": "rag",
    }
    next_agent = routing.get(state.intent, "rag")
    logger.info("Triage 路由", extra={"intent": state.intent, "→": next_agent})
    return next_agent


def rag_router(state: AgentState) -> str:
    """RAG 完成后：继续错误或结束"""
    if state.error_count >= 3:
        logger.warning("RAG 连续失败 3 次，转人工")
        return "human"
    return END


def action_router(state: AgentState) -> str:
    """Action 完成后：需要审批则转人工，否则结束"""
    if state.is_escalated:
        return "human"
    return END


def human_router(state: AgentState) -> str:
    """Human 完成后依据审批结果判定：挂起还是继续"""
    if state.status == "AWAITING_HUMAN":
        return END
    # 审批解锁后，回到 triage，等待用户的新交流
    return "triage"


# ════════════════════════════════════════════════════
#  构建 Graph
# ════════════════════════════════════════════════════

builder = StateGraph(AgentState)

# -- 注册节点 --
builder.add_node("triage", langgraph_triage)
builder.add_node("rag", langgraph_rag)
builder.add_node("action", langgraph_action)
builder.add_node("human", langgraph_human)

# -- 入口 --
builder.add_edge(START, "triage")

# -- 条件边 --
builder.add_conditional_edges(
    "triage",
    triage_router,
    {"action": "action", "rag": "rag", "human": "human"},
)
builder.add_conditional_edges(
    "rag",
    rag_router,
    {"human": "human", END: END},
)
builder.add_conditional_edges(
    "action",
    action_router,
    {"human": "human", END: END},
)
builder.add_conditional_edges(
    "human",
    human_router,
    {"triage": "triage", END: END},
)

# -- 编译（MemorySaver 用于运行时 checkpoint）--
checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)


# ════════════════════════════════════════════════════
#  持久化 — 保持与原有 `interaction_sessions` 表兼容
# ════════════════════════════════════════════════════

def _persist_state(session_id: str, state_dict: dict):
    """将 Node 执行后的状态序列化回数据库，同时写入 Redis 缓存"""
    if not session_id:
        return

    with get_session() as session:
        record = session.get(InteractionSession, session_id)
        if record:
            record.current_agent = state_dict.get("current_agent", "triage")
            record.status = state_dict.get("status", "ACTIVE") or "ACTIVE"
            record.set_context(state_dict)
            session.add(record)

    # Redis 缓存写入（异步降级安全）
    try:
        from src.core.cache import cache_session
        cache_session(session_id, state_dict)
    except Exception:
        pass


def _restore(session_id: str) -> AgentState | None:
    """从数据库或 Redis 缓存恢复 AgentState"""
    # 优先从 Redis 读取
    try:
        from src.core.cache import get_cached_session
        cached = get_cached_session(session_id)
        if cached:
            return AgentState(**cached)
    except Exception:
        pass

    # Redis 未命中，回源到数据库
    with get_session() as session:
        record = session.get(InteractionSession, session_id)
        if not record:
            return None
        ctx = record.get_context()
        ctx["session_id"] = session_id
        ctx["status"] = record.status or "ACTIVE"

        # 回源后回填 Redis 缓存
        try:
            from src.core.cache import cache_session
            cache_session(session_id, ctx)
        except Exception:
            pass

        return AgentState(**ctx)


# ════════════════════════════════════════════════════
#  引擎入口
# ════════════════════════════════════════════════════

def run_graph(state: AgentState) -> AgentState:
    """运行 LangGraph 状态机"""
    # ── 重置 error_count：每次新的用户消息都从干净的计数器开始，防止跨消息累加误触 HITL ──
    state.error_count = 0

    # ── 自动注入 Trace 链路局部变量，实现零侵入链路归档 ──
    from src.core.tracer import set_trace_context, SpanTracer
    _, trace_id = set_trace_context(state.session_id)
    
    logger.info("Graph 启动并初始化 Trace",
                extra={"agent": state.current_agent, "status": state.status, "trace_id": trace_id})

    # 为整个状态机的本轮事件创建一个父级大型 Span
    with SpanTracer(span_name="run_state_graph", session_id=state.session_id) as parent_span:
        parent_span.write_details("start_agent", state.current_agent)

        # ── HITL 关键拦截：人工挂起排队期间，直接进行人机协同拦截，不启动图引擎，防刷 ──
        if state.status == "AWAITING_HUMAN":
            logger.info("会话处于转人工排队封锁中，执行就地硬拦截安抚")
            from src.agents.nodes import human_node
            res_dict = human_node(state)
            return AgentState(**res_dict)

        # ── 方案一：上下文压缩（messages 超阈值时裁剪）──
        compress_context(state)

        try:
            result = graph.invoke(
                state.model_dump(mode="json"),
                config={"configurable": {"thread_id": state.session_id or "default"}},
            )
        except Exception as e:
            logger.error("Graph 执行异常", extra={"error": str(e)})
            # 异常兜底：转人工
            state.status = "AWAITING_HUMAN"
            state.is_escalated = True
            state.current_agent = "human"
            state.stage = "graph_error_escalated"
            _persist_state(state.session_id, state.model_dump(mode="json"))
            return state

        final_state = AgentState(**result)
        
        # ── 方案二：记忆提取（关键决策落盘）──
        extract_memory(final_state)
        
        parent_span.write_details("end_agent", final_state.current_agent)
        parent_span.write_details("status", final_state.status)
        
        # ── 自动质量评估（有 assistant 回复时触发）──
        _evaluate_conversation_turn(final_state)
        
        logger.info("Graph 结束",
                    extra={"agent": final_state.current_agent, "status": final_state.status})
        return final_state


def run_graph_from_db(session_id: str) -> AgentState | None:
    """从数据库恢复会话并运行状态机"""
    state = _restore(session_id)
    if state is None:
        logger.error("会话不存在", extra={"session_id": session_id})
        return None
    return run_graph(state)


# ════════════════════════════════════════════════════
#  自动质量评估
# ════════════════════════════════════════════════════

_EVAL_PROMPT = """你是一个专业客服对话评估员。评估以下客服对话的质量，返回 JSON：
{
  "score_accuracy": <1-5 整数，回答准确度>,
  "score_helpfulness": <1-5 整数，解决问题程度>,
  "score_friendliness": <1-5 整数，语气友好度>,
  "score_overall": <1-5 整数，综合评分>,
  "summary": "<一句话评估说明>"
}

要求：
- accuracy: 信息是否正确、是否有幻觉
- helpfulness: 是否直接回应了用户问题
- friendliness: 语气是否专业友好
- 评分严格，满分 5 仅限完美回复

用户消息：{user_msg}
客服回复：{assistant_msg}"""


def _evaluate_conversation_turn(state: AgentState):
    """对话轮次结束后自动调用 DeepSeek 对回复质量评估"""
    if not state.messages:
        return

    # 取最后一条用户消息和最后一条 assistant 消息
    last_user = ""
    last_assistant = ""
    for m in reversed(state.messages):
        role = m.get("role", "")
        content = m.get("content", "")
        if role == "assistant" and not last_assistant:
            last_assistant = content
        elif role == "user" and not last_user:
            last_user = content
        if last_user and last_assistant:
            break

    if not last_assistant:
        return  # 没有 assistant 回复，不评估

    if not last_user:
        return

    # 跳过系统级消息（含 HITL 审批、登记等机器生成的回复）
    if last_assistant.startswith("【"):
        return
    if "已为您登记工单" in last_assistant:
        return

    from src.core.llm import get_answer_llm
    from src.database.models import ConversationMetrics
    from src.database.engine import get_session
    from src.time_utils import get_local_time
    from datetime import timezone, timedelta

    # 获取总 token 成本（从 trace 中聚合）
    from src.core.tracer import get_trace_id
    total_cost = 0.0
    trace_id = get_trace_id()
    if trace_id:
        try:
            with get_session() as s:
                from src.database.models import AgentAuditLog
                rows = s.exec(
                    AgentAuditLog.session_id == state.session_id
                ).all()
                total_cost = sum(r.cost_usd or 0 for r in rows)
        except Exception:
            pass

    llm = get_answer_llm()
    try:
        raw = llm.chat(
            messages=[{"role": "user", "content": _EVAL_PROMPT.format(
                user_msg=last_user[:500],
                assistant_msg=last_assistant[:500]
            )}],
            temperature=0.1,
            max_tokens=256,
        )
        import json
        result = json.loads(raw)
        score_accuracy = result.get("score_accuracy")
        score_helpfulness = result.get("score_helpfulness")
        score_friendliness = result.get("score_friendliness")
        score_overall = result.get("score_overall")
        eval_summary = result.get("summary", "")[:200]
    except Exception as e:
        logger.debug("自动评估失败", extra={"error": str(e)})
        return

    # 记录到数据库
    try:
        with get_session() as s:
            metric = ConversationMetrics(
                session_id=state.session_id,
                intent=state.intent,
                stage=state.stage,
                user_message=last_user[:200],
                assistant_message=last_assistant[:500],
                score_accuracy=score_accuracy,
                score_helpfulness=score_helpfulness,
                score_friendliness=score_friendliness,
                score_overall=score_overall,
                eval_summary=eval_summary,
                message_count=len(state.messages),
                token_cost_usd=round(total_cost, 6),
                is_escalated=state.is_escalated,
                created_at=get_local_time().isoformat(),
            )
            s.add(metric)
            s.commit()
            logger.info("对话质量评估完成",
                        extra={"score": score_overall, "session": state.session_id})
    except Exception as e:
        logger.debug("评估落盘失败", extra={"error": str(e)})
