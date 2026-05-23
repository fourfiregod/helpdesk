"""
Agent-Helpdesk 可观测性与 Trace 审计天眼单元测试
"""
import pytest
import time
from datetime import datetime

from src.core.tracer import start_span, calculate_token_cost, set_trace_context, get_trace_id
from src.database.engine import get_session
from src.database.models import AgentAuditLog, InteractionSession
from src.agents.state_machine import AgentState
from src.agents.graph import run_graph
from src.api.server import read_session_traces


def test_audit_cost_billing_algorithm():
    """测试1：验证大语言模型最新精确费率折算数学算法"""
    # 1. 验证 Gemini 3 Flash
    # 输入: 1000 tokens * (0.075 / 1e6) = 0.000075 美元
    # 输出: 200 tokens  * (0.30 / 1e6)  = 0.000060 美元
    # 总价: 0.000135 美元
    gemini_cost = calculate_token_cost("gemini-3-flash", 1000, 200)
    assert gemini_cost == pytest.approx(0.000135, abs=1e-8)

    # 2. 验证 DeepSeek Chat V3
    # 输入: 2000 tokens * (0.14 / 1e6) = 0.00028 美元
    # 输出: 500 tokens  * (0.28 / 1e6)  = 0.00014 美元
    # 总价: 0.00042 美元
    deepseek_cost = calculate_token_cost("deepseek-chat", 2000, 500)
    assert deepseek_cost == pytest.approx(0.000420, abs=1e-8)


def test_span_tracer_latency_and_db_persistence():
    """测试2：验证 SpanTracer 耗时统计与 SQLite 物理落盘"""
    import uuid
    uid = uuid.uuid4().hex[:8]
    session_id = f"test-tr-{uid}"
    trace_id = f"TR-TEST-{uid}"

    # 手动绑定 trace 上下文
    set_trace_context(session_id, trace_id)
    assert get_trace_id() == trace_id

    # 正确使用 with 词组包裹计时
    with start_span("mock_computation_span") as span:
        span.collect_tokens("deepseek-chat", 500, 100)
        span.write_details("custom_key", "test_value_details")
        time.sleep(0.05)  # 物理休眠 50 毫秒

    # 从物理数据库查询检验
    with get_session() as s:
        logs = s.query(AgentAuditLog).filter(AgentAuditLog.trace_id == trace_id).all()
        assert len(logs) == 1
        log = logs[0]
        
        # 1. 验证基本计费折算
        expected_cost = calculate_token_cost("deepseek-chat", 500, 100)
        assert log.cost_usd == pytest.approx(expected_cost, abs=1e-8)
        
        # 2. 验证时延毫秒数精度（应当在约 50ms 左右，允许合理硬件浮动误差）
        assert log.latency_ms >= 45.0
        assert log.span_name == "mock_computation_span"
        
        # 3. 验证 details_json
        details = log.get_details()
        assert details["custom_key"] == "test_value_details"


def test_full_chain_tracing_via_api():
    """测试3：全物理联调大黑盒：聊天交互产生的完整调用链自动沉淀并暴露读取"""
    import uuid
    uid = uuid.uuid4().hex[:8]
    session_id = f"test-trace-api-{uid}"

    # 1. 初始化 InteractionSession 数据行
    with get_session() as session:
        session.add(InteractionSession(
            session_id=session_id,
            current_agent="triage",
            status="ACTIVE",
            context_json="{}"
        ))
        session.commit()

    # 2. 用户发起包裹问询聊天（通过 run_graph 隐式完成 tracing 初始化）
    state = AgentState(
        session_id=session_id,
        messages=[{"role": "user", "content": "我的包裹多久能寄到美国？"}]
    )
    
    result = run_graph(state)
    assert result.status == "ACTIVE"

    # 3. 拦截调用并阅读 traces 口径日志
    traces = read_session_traces(session_id)
    
    # 全链路包含：最外层大 run_state_graph span 还有内层 LLM 子 completion Spans！
    assert len(traces) >= 1
    
    # 查找总体运行 graph 的时空消耗
    graph_run_span = next((t for t in traces if t.span_name == "run_state_graph"), None)
    assert graph_run_span is not None
    assert graph_run_span.latency_ms > 0.0
    
    # 所有的 traces 的 Token 消耗以及美元开销折算应当合理被记录（大于等于零且精准）
    for t in traces:
        assert t.cost_usd >= 0.0
        assert t.latency_ms > 0.0
        assert len(t.trace_id) > 0

    # 统计总开销
    total_cost = sum(t.cost_usd for t in traces)
    print(f"\n💡 [Trace Audit Report] session {session_id} 本次对局总成本折合: ${total_cost:.8f} 美元")
