from src.time_utils import get_local_time
"""
上下文压缩 + 记忆提取

方案一：滑动窗口摘要裁剪 — messages 超阈值时压缩早期对话为摘要
方案二：记忆 RAG 化 — 每轮提取关键决策，下次注入 triage prompt
"""

from src.agents.state_machine import AgentState
from src.core.llm import get_answer_llm
from src.core.logger import get_logger

logger = get_logger(__name__)

# ── 阈值配置 ──
MAX_MESSAGES = 20     # 超过此数量触发压缩
KEEP_RECENT = 10      # 保留最近 N 轮

_SUMMARY_PROMPT = """你是一个专业的客服对话摘要助手。

请将以下客服对话压缩为一段简洁的中文摘要（不超过200字），
保留以下关键信息：
1. 用户的意图和诉求（退款/物流/投诉/咨询等）
2. 涉及的订单号、金额等关键业务数据
3. 已经给出的答复或处理结果
4. 用户当前的情绪状态

摘要："""

_MEMORY_EXTRACT_PROMPT = """从以下客服对话中，提取关键信息以 JSON 格式返回（不要 markdown 包裹）：
{
  "intent": "refund/logistics/policy/complaint/general",
  "order_id": "<订单号或null>",
  "refund_amount": <金额数值或null>,
  "resolution": "<最终处理结果摘要，不超过50字>",
  "emotional_state": "calm/upset/angry/satisfied"
}"""


# ════════════════════════════════════════════════════
#  方案一：滑动窗口摘要裁剪
# ════════════════════════════════════════════════════

def compress_context(state: AgentState) -> AgentState:
    """
    检查 messages 长度，超过 MAX_MESSAGES 则压缩早期对话为摘要。
    原地修改 state.messages，返回 state。
    """
    msgs = state.messages
    if len(msgs) <= MAX_MESSAGES:
        return state

    # 保留最近 KEEP_RECENT 条，压缩更早的
    keep = msgs[-KEEP_RECENT:]
    compress = msgs[:-KEEP_RECENT]

    # 跳过只有 system 角色的压缩段
    text_parts = []
    for m in compress:
        role = m.get("role", "unknown")
        content = m.get("content", "")
        if role != "system":
            text_parts.append(f"[{role}]: {content}")
    if not text_parts:
        return state

    compress_text = "\n".join(text_parts)

    llm = get_answer_llm()
    try:
        summary = llm.chat(
            messages=[{"role": "user", "content": compress_text}],
            system_prompt=_SUMMARY_PROMPT,
            temperature=0.3,
            max_tokens=512,
        )
        logger.info("上下文压缩完成",
                    extra={"compressed": len(compress), "kept": len(keep)})
    except Exception as e:
        logger.warning("上下文压缩失败，跳过", extra={"error": str(e)})
        return state

    # 替换：摘要 + 最近对话
    state.messages = [
        {"role": "system", "content": f"【历史摘要】{summary}"},
    ] + keep

    logger.info("压缩后 messages 长度", extra={"new_len": len(state.messages)})
    return state


# ════════════════════════════════════════════════════
#  方案二：记忆提取（结构化记忆 RAG 注入）
# ════════════════════════════════════════════════════

def extract_memory(state: AgentState) -> AgentState:
    """
    从当前 state 提取关键决策记忆，追加到 state.memory。
    记忆包含 intent / order_id / refund_amount / resolution / timestamp。
    """
    last_assistant = ""
    for m in reversed(state.messages):
        if m.get("role") == "assistant":
            last_assistant = m.get("content", "")
            break

    if not last_assistant or state.stage in ("", "triage_done", "rag_answered"):
        # 非决策性节点不提取记忆（避免无效记录膨胀）
        return state

    llm = get_answer_llm()
    try:
        raw = llm.chat(
            messages=[{"role": "user", "content": last_assistant}],
            system_prompt=_MEMORY_EXTRACT_PROMPT,
            temperature=0.1,
            response_format={"type": "json_object"},
            max_tokens=256,
        )
        import json
        info = json.loads(raw)
    except Exception as e:
        logger.debug("记忆提取失败", extra={"error": str(e)})
        return state

    from datetime import datetime
    memory_entry = {
        "intent": info.get("intent", state.intent),
        "order_id": info.get("order_id") or state.order_id,
        "refund_amount": info.get("refund_amount") or state.refund_amount,
        "resolution": info.get("resolution", ""),
        "emotional_state": info.get("emotional_state", "unknown"),
        "timestamp": get_local_time().isoformat(),
    }

    # 去重：相同 intent + order_id 不重复记录
    for existing in state.memory:
        if (existing.get("intent") == memory_entry["intent"]
                and existing.get("order_id") == memory_entry["order_id"]):
            # 更新 resolution（处理结果可能变了）
            existing["resolution"] = memory_entry["resolution"]
            existing["timestamp"] = memory_entry["timestamp"]
            logger.debug("记忆已存在，更新 resolution")
            return state

    state.memory.append(memory_entry)
    logger.info("记忆提取成功", extra=memory_entry)
    return state


def build_memory_prompt(state: AgentState) -> str:
    """
    构建记忆上下文文本，用于注入 triage system prompt。
    返回格式化的历史记忆字符串，无记忆时返回空字符串。
    """
    if not state.memory:
        return ""

    lines = ["\n【用户历史记忆】"]
    for i, m in enumerate(state.memory, 1):
        intent_map = {
            "refund": "退款", "logistics": "物流", "policy": "政策咨询",
            "complaint": "投诉", "general": "一般咨询",
        }
        intent_cn = intent_map.get(m.get("intent", ""), m.get("intent", "未知"))
        items = [
            f"  {i}. 意图: {intent_cn}",
        ]
        if m.get("order_id"):
            items.append(f"订单: {m['order_id']}")
        if m.get("refund_amount"):
            items.append(f"金额: ${m['refund_amount']}")
        if m.get("resolution"):
            items.append(f"结果: {m['resolution']}")
        if m.get("emotional_state"):
            items.append(f"情绪: {m['emotional_state']}")
        lines.append(" · ".join(items))

    lines.append("（以上记忆信息请作为对话上下文的补充参考）\n")
    return "\n".join(lines)
