"""
人机协同 (Human-in-the-loop) 审批流与工单流转单元测试
"""
import pytest
from src.agents.state_machine import AgentState
from src.agents.graph import run_graph, _restore
from src.database.models import InternalTicket, InteractionSession
from src.database.engine import get_session
from src.api.server import approve_ticket, reject_ticket


def test_hitl_escalation_and_suspend():
    """测试1：大额退款触发转人工，封锁 AWAITING_HUMAN 状态"""
    import uuid
    uid = uuid.uuid4().hex[:8]
    session_id = f"test-h-susp-{uid}"
    
    # 模拟创建数据库会话记录
    with get_session() as session:
        session.add(InteractionSession(
            session_id=session_id,
            current_agent="triage",
            status="ACTIVE",
            context_json="{}"
        ))
        session.commit()

    # 用户要求退款 150 美元
    state = AgentState(
        session_id=session_id,
        messages=[{"role": "user", "content": "帮我退款150美元，订单号 ORD-555"}]
    )
    
    # 执行状态机
    result = run_graph(state)
    
    # 1. 验证状态机是否顺利触发转人工挂起
    assert result.status == "AWAITING_HUMAN"
    assert result.is_escalated is True
    assert result.current_ticket_id is not None
    assert "REF-" in result.current_ticket_id
    
    # 2. 验证是否生成了正确的数据库工单
    with get_session() as session:
        ticket = session.get(InternalTicket, result.current_ticket_id)
        assert ticket is not None
        assert ticket.ticket_type == "refund_approval"
        assert ticket.status == "PENDING"
        details = ticket.get_details()
        assert details["refund_amount"] == 150.0

    # 3. 验证返回的最后一句话是否包含工单挂起安抚
    last_msg = result.messages[-1]["content"]
    assert "登记工单" in last_msg
    assert "主管正在依次审核" in last_msg


def test_hitl_anti_abuse_under_esc():
    """测试2：在人工排队期间，用户继续打字，系统应直接硬拦截安抚，防刷不跑 AI 逻辑"""
    session_id = "test-hitl-anti-abuse"
    
    # 模拟一个已经大额挂起排队中的会话状态
    state = AgentState(
        session_id=session_id,
        status="AWAITING_HUMAN",
        current_agent="human",
        current_ticket_id="REF-FAKE12345",
        is_escalated=True,
        refund_amount=80.0,
        messages=[{"role": "assistant", "content": "客服正在排队中"}]
    )
    
    # 用户在人工席位排队中继续发“hello，快点解决”
    state.messages.append({"role": "user", "content": "hello，快点解决"})
    
    # 驱动状态机
    result = run_graph(state)
    
    # 验证没有跑 LLM，没有跳出 human 节点，继续强行拦截安抚，状态守恒
    assert result.status == "AWAITING_HUMAN"
    assert result.current_agent == "human"
    last_msg = result.messages[-1]["content"]
    assert "当前人工客服正忙" in last_msg


def test_hitl_approve_and_resume_close_loop():
    """测试3：大额退款工单，由审批接口同意 (APPROVED) 后，自动闭环唤醒完结"""
    import uuid
    uid = uuid.uuid4().hex[:8]
    session_id = f"test-h-app-{uid}"
    t_id = f"REF-APP-{uid}"
    
    # 1. 建立基础挂起数据库状态
    with get_session() as session:
        record = InteractionSession(
            session_id=session_id,
            current_agent="human",
            status="AWAITING_HUMAN"
        )
        # 将 AgentState 序列化存入
        orig_state = AgentState(
            session_id=session_id,
            status="AWAITING_HUMAN",
            current_agent="human",
            current_ticket_id=t_id,
            is_escalated=True,
            refund_amount=99.0,
            messages=[{"role": "assistant", "content": "已为您登记工单"}]
        )
        record.set_context(orig_state.model_dump())
        
        ticket = InternalTicket(
            ticket_id=t_id,
            session_id=session_id,
            ticket_type="refund_approval",
            status="PENDING"
        )
        ticket.set_details({"refund_amount": 99.0})
        
        session.add(record)
        session.add(ticket)
        session.commit()

    # 2. 模拟管理员调用 POST /tickets/{id}/approve 接口批准工单
    resp = approve_ticket(t_id)
    assert resp["status"] == "SUCCESS"

    # 3. 验证数据库中该工单状态与会话表的恢复
    with get_session() as session:
        db_ticket = session.get(InternalTicket, t_id)
        assert db_ticket.status == "APPROVED"
        
        db_session = session.get(InteractionSession, session_id)
        # 验证会话表字段已解锁，恢复为 ACTIVE，current_agent 自动重置回归 triage
        assert db_session.status == "ACTIVE"
        assert db_session.current_agent == "triage"

    # 4. 验证最终向用户追加的审批通过消息
    updated_state = _restore(session_id)
    assert updated_state.status == "ACTIVE"
    assert updated_state.is_escalated is False
    assert updated_state.current_ticket_id is None
    
    last_msg = updated_state.messages[-1]["content"]
    assert "主管审批通过" in last_msg
    assert "99" in last_msg


def test_hitl_reject_and_resume_close_loop():
    """测试4：人工工单批复驳回 (REJECTED) 的全自动闭环唤醒"""
    import uuid
    uid = uuid.uuid4().hex[:8]
    session_id = f"test-h-rej-{uid}"
    t_id = f"REF-REJ-{uid}"
    
    with get_session() as session:
        record = InteractionSession(
            session_id=session_id,
            current_agent="human",
            status="AWAITING_HUMAN"
        )
        orig_state = AgentState(
            session_id=session_id,
            status="AWAITING_HUMAN",
            current_agent="human",
            current_ticket_id=t_id,
            is_escalated=True,
            refund_amount=66.0,
            messages=[{"role": "assistant", "content": "已为您登记工单"}]
        )
        record.set_context(orig_state.model_dump())
        
        ticket = InternalTicket(
            ticket_id=t_id,
            session_id=session_id,
            ticket_type="refund_approval",
            status="PENDING"
        )
        ticket.set_details({"refund_amount": 66.0})
        
        session.add(record)
        session.add(ticket)
        session.commit()

    # 模拟管理员驳回
    resp = reject_ticket(t_id)
    assert resp["status"] == "SUCCESS"

    with get_session() as session:
        db_ticket = session.get(InternalTicket, t_id)
        assert db_ticket.status == "REJECTED"

    # 验证最终向用户追加的驳回提示
    updated_state = _restore(session_id)
    assert updated_state.status == "ACTIVE"
    assert updated_state.is_escalated is False
    
    last_msg = updated_state.messages[-1]["content"]
    assert "审批未通过" in last_msg
    assert "驳回" in last_msg
