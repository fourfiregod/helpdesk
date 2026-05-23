from src.time_utils import get_local_time
"""
Agent 状态机 Nodes

每个 Node 接收 AgentState，经处理后返回更新后的 AgentState（dict）。
路由逻辑由 graph.py 中的条件边（Conditional Edge）控制，Node 只做分内之事。
"""
import json
from datetime import datetime
from pathlib import Path

from src.agents.state_machine import AgentState
from src.core.llm import get_triage_llm, get_answer_llm
from src.core.logger import get_logger

logger = get_logger(__name__)


# ════════════════════════════════════════════════════
#  Triage Node — 意图分类（路由交给条件边）
# ════════════════════════════════════════════════════

_TRIAGE_PROMPT = """你是大嘴鸭 DarkDuck 跨境精品电商的客服意图分类器。

分析用户的最新一条消息，返回 JSON（不要 markdown 包裹）：
{
  "intent": "refund" | "logistics" | "policy" | "complaint" | "general",
  "urgency": "high" | "medium" | "low",
  "order_id": "<提取到的订单号或 null>",
  "reason": "<一句话判断理由>"
}

判断规则：
- refund: 用户提到退款、退钱、退货、取消订单
- logistics: 查物流、没收到、快递、配送、运输
- policy: 问政策、规则、能不能、可以吗（不含退款/物流）
- complaint: 投诉、差评、态度差、曝光、12315
- general: 以上都不匹配的常规咨询

urgency 规则：
- high: 投诉、金额大、多次追问、情绪激动
- medium: 涉及时间敏感（超时未收到、退款超时）
- low: 一般咨询"""


def triage_node(state: AgentState) -> dict:
    """根据用户最新消息判断意图，路由决策交由 graph 条件边处理"""
    logger.info("TriageNode 开始分类", extra={"msg_count": len(state.messages)})

    # 取最后一条用户消息
    last_msg = ""
    for m in reversed(state.messages):
        if m.get("role") in ("user", "human"):
            last_msg = m.get("content", "")
            break

    if not last_msg:
        state.error_count += 1
        state.stage = "empty_message"
        return state.model_dump(mode="json")

    # ── 方案二：注入记忆到 System Prompt ──
    from src.agents.compressor import build_memory_prompt
    memory_context = build_memory_prompt(state)
    prompt = _TRIAGE_PROMPT + memory_context

    llm = get_triage_llm()
    try:
        raw = llm.chat(
            messages=[{"role": "user", "content": last_msg}],
            system_prompt=prompt,
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        result = json.loads(raw)
    except Exception as e:
        logger.error("Triage LLM 调用失败，使用 fallback 意图", extra={"error": str(e)})
        state.error_count += 1
        state.intent = "general"
        state.urgency = "low"
        state.stage = "triage_llm_failed_fallback"
        return state.model_dump(mode="json")

    state.intent = result.get("intent", "general")
    state.urgency = result.get("urgency", "low")
    order_id = result.get("order_id")
    if order_id:
        state.order_id = order_id
    state.error_count = 0
    state.stage = "triage_done"

    logger.info("TriageNode 分类结果", extra={
        "intent": state.intent,
        "urgency": state.urgency,
        "reason": result.get("reason", ""),
    })

    return state.model_dump(mode="json")


# ════════════════════════════════════════════════════
#  RAG Node — 知识库检索 + 回答生成
# ════════════════════════════════════════════════════

from src.rag.retriever import get_retriever

_RAG_PROMPT = """你是大嘴鸭 DarkDuck 跨境精品电商的客服助手。

请基于以下经过精准过滤的知识库切片内容回答用户问题。如果知识库中没有相关信息，如实说不知道，不要编造。

引用知识源：
{knowledge}

回答要求：
- 简洁清晰，用中文
- 涉及金额/时间等具体数据请引用原文
- 如果用户情绪激动，先安抚再回答
- 回答结尾不要加特殊标记"""


def rag_node(state: AgentState) -> dict:
    """根据知识库回答用户问题（已升级为向量检索与分块召回）"""
    logger.info("RAGNode 开始回答", extra={"intent": state.intent})

    last_msg = ""
    for m in reversed(state.messages):
        if m.get("role") in ("user", "human"):
            last_msg = m.get("content", "")
            break

    # 升级：从粗暴的全局 MD 揉杂加载，升级为基于向量关联的精准检索召回
    retriever = get_retriever()
    matched_chunks = retriever.retrieve(last_msg, top_k=2)

    if not matched_chunks:
        knowledge_text = "知识库中没有检索到相关具体条款。"
    else:
        knowledge_text = "\n\n---\n\n".join(
            f"【来源：{c['source']} 章节：{c['title']} 相似度置信得分：{c['score']}】\n{c['content']}"
            for c in matched_chunks
        )

    llm = get_answer_llm()
    try:
        answer = llm.chat(
            messages=[{"role": "user", "content": last_msg}],
            system_prompt=_RAG_PROMPT.format(knowledge=knowledge_text),
            temperature=0.5,
            max_tokens=2048,
        )
    except Exception as e:
        logger.error("RAG LLM 调用失败", extra={"error": str(e)})
        state.error_count += 1
        state.stage = "rag_llm_failed"
        return state.model_dump(mode="json")

    state.messages.append({"role": "assistant", "content": answer, "timestamp": get_local_time().isoformat()})
    state.error_count = 0
    state.stage = "rag_answered"
    # 标记 current_agent 供条件边识别：成功 = "triage"（处理完毕）
    state.current_agent = "triage"

    return state.model_dump(mode="json")


# ════════════════════════════════════════════════════
#  Action Node — 执行业务操作（查询订单、计算退款）
# ════════════════════════════════════════════════════

_ACTION_PROMPT = """你是大嘴鸭 DarkDuck 跨境精品电商的业务执行助手。

你从用户对话中提取订单和退款信息，返回 JSON（不要 markdown 包裹）：
{
  "order_id": "<提取到的订单号>",
  "refund_amount": <提取到的退款金额数值或 null>,
  "product_name": "<商品名称或 null>",
  "action_type": "query_order" | "calculate_refund" | "create_ticket" | "unknown"
}"""


def action_node(state: AgentState) -> dict:
    """执行业务操作：查订单、计算退款、创建工单"""
    logger.info("ActionNode 执行", extra={"intent": state.intent})

    last_msg = ""
    for m in reversed(state.messages):
        if m.get("role") in ("user", "human"):
            last_msg = m.get("content", "")
            break

    llm = get_answer_llm()
    try:
        raw = llm.chat(
            messages=[{"role": "user", "content": last_msg}],
            system_prompt=_ACTION_PROMPT,
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        info = json.loads(raw)
    except Exception as e:
        logger.error("Action LLM 调用失败", extra={"error": str(e)})
        state.error_count += 1
        state.stage = "action_llm_failed"
        return state.model_dump(mode="json")

    order_id = info.get("order_id") or state.order_id
    if order_id:
        state.order_id = order_id

    refund_amount = info.get("refund_amount") or state.refund_amount

    threshold: float = 50.0
    if refund_amount is not None and refund_amount > threshold:
        # ── 大额退款 → 创建工单 → 转人工 ──
        from src.database.models import InternalTicket
        from src.database.engine import get_session
        from datetime import datetime

        state.refund_amount = refund_amount
        state.is_escalated = True
        state.stage = f"action_refund_approval_{refund_amount}"

        ticket_id = ""
        try:
            with get_session() as session:
                ticket_id = f"REF-{get_local_time().strftime('%Y%m%d%H%M%S')}"
                ticket = InternalTicket(
                    ticket_id=ticket_id,
                    session_id=state.session_id,
                    ticket_type="refund_approval",
                    status="PENDING",
                )
                ticket.set_details({
                    "order_id": order_id,
                    "refund_amount": refund_amount,
                    "intent": state.intent,
                })
                session.add(ticket)
                session.commit()
                logger.info("ActionNode 创建退款审批工单",
                            extra={"amount": refund_amount, "ticket": ticket_id})
        except Exception as e:
            logger.error("创建工单失败", extra={"error": str(e)})

        state.current_ticket_id = ticket_id  # 绑定工单到共享状态，用于 HITL 闭环
        state.messages.append({
            "role": "assistant",
            "content": f"退款金额 ${refund_amount:.0f} 需要主管审批，已转人工处理。工单号：{ticket_id}",
            "timestamp": get_local_time().isoformat(),
        })

    elif refund_amount is not None:
        # ── 小额退款 → 自动处理 ──
        state.refund_amount = refund_amount
        state.stage = "action_auto_refund"
        state.messages.append({
            "role": "assistant",
            "content": f"已为你处理退款 ${refund_amount:.0f}，预计 3-10 个工作日到账。",
            "timestamp": get_local_time().isoformat(),
        })

    else:
        # ── 普通查询 ──
        state.stage = "action_query_done"
        state.messages.append({
            "role": "assistant",
            "content": f"已查询订单 {order_id or 'N/A'} 信息。如需进一步帮助请告诉我。",
            "timestamp": get_local_time().isoformat(),
        })

    state.error_count = 0
    return state.model_dump(mode="json")


# ════════════════════════════════════════════════════
#  Human Node — 转人工处理与审批唤醒决策端点
# ════════════════════════════════════════════════════

def human_node(state: AgentState) -> dict:
    """转人工与审批状态检查"""
    from src.database.models import InternalTicket
    from src.database.engine import get_session
    from datetime import datetime
    
    state.current_agent = "human"

    ticket_status = "PENDING"
    ticket_id = state.current_ticket_id

    # 1. 检查或新建工单
    if not ticket_id:
        # Triage 直接转人工的场景（如投诉），在此现场生成工单
        try:
            with get_session() as session:
                ticket_id = f"ESC-{get_local_time().strftime('%Y%m%d%H%M%S')}"
                ticket = InternalTicket(
                    ticket_id=ticket_id,
                    session_id=state.session_id,
                    ticket_type="human_escalation",
                    status="PENDING",
                )
                ticket.set_details({
                    "intent": state.intent,
                    "urgency": state.urgency,
                    "order_id": state.order_id,
                    "reason": f"转人工原因: stage={state.stage}",
                })
                session.add(ticket)
                session.commit()
                logger.info("HumanNode 创建转人工工单", extra={"ticket": ticket_id})
        except Exception as e:
            logger.error("创建转人工工单失败", extra={"error": str(e)})
        
        state.current_ticket_id = ticket_id

    # 2. 从数据库查询工单当前最新状态（判断人工是否已经审批）
    try:
        with get_session() as session:
            ticket = session.get(InternalTicket, ticket_id)
            if ticket:
                ticket_status = ticket.status
    except Exception as e:
        logger.error("查询工单状态失败", extra={"error": str(e)})

    # 3. 核心流转分支判断
    if ticket_status == "APPROVED":
        # ── 人工批复同意：流程解锁，成功退款 ──
        logger.info("HumanNode 检测到工单已审批通过，开始唤醒并出险", extra={"ticket": ticket_id})
        state.status = "ACTIVE"
        state.is_escalated = False
        state.current_ticket_id = None
        state.current_agent = "triage"
        state.stage = "hitl_approved_done"
        
        # 注入一条系统事件或者主管批准提示
        state.messages.append({
            "role": "assistant",
            "content": f"【主管审批通过】您申请的 ${state.refund_amount or 0:.0f} 美元退款已被批准并由系统执行退还！预计 3-10 个工作日原路退回到您的支付账户。",
            "timestamp": get_local_time().isoformat(),
        })
    elif ticket_status == "REJECTED":
        # ── 人工批复拒绝：流程解锁，告知原因，回 triage ──
        logger.info("HumanNode 检测到工单已被主管驳回", extra={"ticket": ticket_id})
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
    else:
        # ── 工单依然处于 PENDING 挂起排队状态 ──
        state.status = "AWAITING_HUMAN"
        state.is_escalated = True
        state.stage = "with_human"
        
        # 为了防刷和排队安抚，我们在 messages 仅在排队中提示一次
        # 这里判断最后一条消息若已经是人工安抚，则不再重复追加，防止消息无限刷屏
        last_is_waiting_reply = False
        if state.messages:
            last_msg = state.messages[-1].get("content", "")
            if "人工客服正忙" in last_msg or "请勿重复发送" in last_msg:
                last_is_waiting_reply = True

        if not last_is_waiting_reply:
            state.messages.append({
                "role": "assistant",
                "content": f"已为您登记工单 {ticket_id}。当前人工客服正忙，主管正在依次审核相关资质，请勿重复发送消息。审批完成后系统将自动弹窗并回复到您的窗口。",
                "timestamp": get_local_time().isoformat(),
            })

    return state.model_dump(mode="json")
