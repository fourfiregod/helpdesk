"""
核心数据表定义 (ORM Models)
"""
import json
from datetime import datetime
from typing import Dict, Any
from sqlmodel import Field, SQLModel
from src.time_utils import get_local_time


class InteractionSession(SQLModel, table=True):
    """会话状态表"""
    __tablename__ = "interaction_sessions"

    session_id: str = Field(primary_key=True, description="唯一的会话ID")
    current_agent: str = Field(
        default="triage",
        description="当前处于活动状态的Agent名称，如 triage, rag, action, human",
    )
    status: str = Field(
        default="ACTIVE",
        description="会话状态: ACTIVE (活动), AWAITING_HUMAN (等待人工处理), COMPLETED (会话结束)",
    )
    user_id: str | None = Field(
        default=None,
        index=True,
        description="绑定专属的注册用户 ID，用于 HITL 主权防劫持与多端自适应同步",
    )


    context_json: str = Field(
        default="{}",
        description="存储大模型历史对话上下文格式的 JSON 字符串",
    )

    updated_at: datetime = Field(
        default_factory=get_local_time,
        description="状态重置和更新时间",
    )

    def get_context(self) -> Dict[str, Any]:
        """获取反序列化的上下文对象"""
        try:
            return json.loads(self.context_json)
        except Exception:
            return {}

    def set_context(self, context_dict: Dict[str, Any]):
        """序列化持久化上下文对象"""
        self.context_json = json.dumps(context_dict, ensure_ascii=False)


class InternalTicket(SQLModel, table=True):
    """人工工单表"""
    __tablename__ = "internal_tickets"

    ticket_id: str = Field(primary_key=True, description="唯一的工单ID")
    session_id: str = Field(
        foreign_key="interaction_sessions.session_id",
        description="关联的会话ID",
    )
    ticket_type: str = Field(
        description="工单类型，如 refund_approval (退款人工审核), human_escalation (人工介入客服)"
    )
    status: str = Field(
        default="PENDING",
        description="工单处理状态: PENDING (挂起等待), APPROVED (已通过), REJECTED (已拒绝), RESOLVED (已解决)",
    )


    details_json: str = Field(
        default="{}",
        description="存储工单相关附带数据的 JSON 字符串",
    )

    created_at: datetime = Field(
        default_factory=get_local_time,
        description="工单创建时间",
    )

    def get_details(self) -> Dict[str, Any]:
        """反序列化工单细节"""
        try:
            return json.loads(self.details_json)
        except Exception:
            return {}

    def set_details(self, details_dict: Dict[str, Any]):
        """序列化工单细节入库"""
        self.details_json = json.dumps(details_dict, ensure_ascii=False)


class AgentAuditLog(SQLModel, table=True):
    """可观测性调用链链路审计日志表"""
    __tablename__ = "agent_audit_logs"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, description="会话ID")
    trace_id: str = Field(index=True, description="调用链全局追踪ID")
    span_name: str = Field(description="当前工作的子跨度步骤，如 triage_node, deepseek_answer_call")
    
    start_time: datetime = Field(description="工作跨度起始UTC时间")
    end_time: datetime = Field(description="工作跨度截止UTC时间")
    latency_ms: float = Field(description="跨段精确耗时（毫秒）")

    input_tokens: int = Field(default=0, description="输入Token数")
    output_tokens: int = Field(default=0, description="输出Token数")
    cost_usd: float = Field(default=0.0, description="高精度计费消耗美元价格")

    status: str = Field(default="SUCCESS", description="调用状态: SUCCESS / FAILED")
    error_message: str | None = Field(default=None, description="失败详细异常回溯")
    details_json: str = Field(default="{}", description="存储详细请求Prompt载荷和耗时附加JSON")

    def get_details(self) -> Dict[str, Any]:
        try:
            return json.loads(self.details_json)
        except Exception:
            return {}

    def set_details(self, d: Dict[str, Any]):
        self.details_json = json.dumps(d, ensure_ascii=False)


class ConversationMetrics(SQLModel, table=True):
    """对话质量评估与用户反馈表"""
    __tablename__ = "conversation_metrics"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, description="会话ID")
    user_id: str | None = Field(default=None, description="用户ID")
    intent: str | None = Field(default=None, description="本次对话意图")
    stage: str | None = Field(default=None, description="完成阶段")

    # 本次评估的用户问题与助手回复
    user_message: str = Field(default="")
    assistant_message: str = Field(default="")

    # 自动评分 (1-5)
    score_accuracy: float | None = Field(default=None, description="准确度")
    score_helpfulness: float | None = Field(default=None, description="有用度")
    score_friendliness: float | None = Field(default=None, description="友好度")
    score_overall: float | None = Field(default=None, description="综合评分")
    eval_summary: str | None = Field(default=None, description="评估摘要")

    # 用户反馈
    user_feedback: str | None = Field(default=None, description="up/down")
    user_feedback_at: str | None = Field(default=None, description="反馈时间")

    # 运行指标
    message_count: int = Field(default=0)
    token_cost_usd: float = Field(default=0.0)
    latency_ms: float = Field(default=0.0)
    is_escalated: bool = Field(default=False)

    created_at: str = Field(default="", description="评估创建时间")


