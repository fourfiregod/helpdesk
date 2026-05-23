"""
Agent 运行时状态定义
"""
from pydantic import BaseModel
from typing import Optional


class AgentState(BaseModel):
    """运行时共享状态，存在于一次会话的全生命周期"""

    session_id: str = ""           # 关联的数据库会话 ID
    current_agent: str = "triage"  # 当前接管的 Agent (triage / rag / action / human)
    status: str = "ACTIVE"         # 会话全局状态 (ACTIVE / AWAITING_HUMAN / COMPLETED)
    stage: str = ""                # 当前步骤进度标识

    messages: list[dict] = []      # 完整对话记录
    intent: Optional[str] = None   # 用户意图分类
    urgency: Optional[str] = None  # 紧急程度 (high / medium / low)

    order_id: Optional[str] = None # 关联的订单号
    refund_amount: Optional[float] = None # 退款金额

    is_escalated: bool = False     # 是否已转人工
    error_count: int = 0           # 当前环节连续失败次数
    current_ticket_id: Optional[str] = None  # 当前挂起/等待审批的工单 ID (HITL 关键字段)

    # ── 方案二：记忆 RAG 化 ──
    memory: list[dict] = []        # 结构化历史记忆列表

    model_config = {"extra": "forbid", "frozen": False}
