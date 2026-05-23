"""
可观测性与调用链 Trace 审计组件

1. 使用 ContextVar 实现非侵入式的全链路 trace_id 绑定，天然兼容 FastAPI 异步协程池
2. 提供 with tracer.span("span_name") 精确计时与异常收集管理器
3. 手敲高精度美元 Token 折算算法，支持毫秒和微美分级计费核算
"""
import uuid
import time
import contextvars
import traceback
from datetime import datetime
from typing import Optional, Any

from src.time_utils import get_local_time
from src.database.engine import get_session
from src.database.models import AgentAuditLog
from src.core.logger import get_logger

logger = get_logger(__name__)

# ── 上下文共享变量定义 ──
trace_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
session_var: contextvars.ContextVar[str] = contextvars.ContextVar("session_id", default="")
token_queue_var: contextvars.ContextVar[Optional[Any]] = contextvars.ContextVar("token_queue", default=None)


def set_trace_context(session_id: str, trace_id: Optional[str] = None) -> tuple[str, str]:
    """为当前协程/任务生命周期显式注入链路 ID"""
    if not trace_id:
        trace_id = f"TR-{uuid.uuid4().hex[:16].upper()}"
    trace_var.set(trace_id)
    session_var.set(session_id)
    return session_id, trace_id


def get_trace_id() -> str:
    return trace_var.get()


def get_session_id() -> str:
    return session_var.get()


# ── 大语言模型最新精准费率清单 (手敲财务数据库) ──
# 价格均折合为 $ / single Token（费率以 2026 年最新公允官方价格核算）
MODEL_RATES = {
    # Gemini 3 Flash (Triage端):
    # 输入: $0.075 / 100万 Token = $0.000000075
    # 输出: $0.30  / 100万 Token = $0.00000030
    "gemini-3-flash": {
        "input": 0.075 / 1000000.0,
        "output": 0.30 / 1000000.0
    },
    # DeepSeek Chat V3 / Reasoner (Answer端):
    # 输入: $0.14 / 100万 Token = $0.00000014
    # 输出: $0.28 / 100万 Token = $0.00000028
    "deepseek-chat": {
        "input": 0.14 / 1000000.0,
        "output": 0.28 / 1000000.0
    },
    # 默认保底(OpenAI text-embedding-3-small 单价):
    # $0.02 / 100万 Token = $0.00000002
    "default": {
        "input": 0.02 / 1000000.0,
        "output": 0.02 / 1000000.0
    }
}


def calculate_token_cost(model_name: str, input_tokens: int, output_tokens: int) -> float:
    """高精度美分账单计算核算子"""
    model_name = model_name.lower()
    
    # 模糊名称匹配 (例如 gemini-3-flash_xxx 匹配 gemini-3-flash)
    rate_key = "default"
    for k in MODEL_RATES.keys():
        if k in model_name:
            rate_key = k
            break

    rate = MODEL_RATES[rate_key]
    cost = (input_tokens * rate["input"]) + (output_tokens * rate["output"])
    return round(cost, 8)  # 精确到小数点后 8 位美金（防浮点误差）


# ── 调用链 Span 计时上下文管理器 ──

class SpanTracer:
    """子工作跨度跟踪器。使用 with SpanTracer() 分段自动计时落盘"""

    def __init__(self, span_name: str, session_id: Optional[str] = None):
        self.span_name = span_name
        self.session_id = session_id or get_session_id()
        self.trace_id = get_trace_id()
        
        self.start_time: Optional[datetime] = None
        self.start_tick: float = 0.0
        
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self.details: dict[str, Any] = {}

    def __enter__(self):
        # 如果当前上下文缺失，自动懒初始化自救生成
        if not self.trace_id:
            _, self.trace_id = set_trace_context(self.session_id or "UNKNOWN")
        
        self.start_time = get_local_time()
        self.start_tick = time.perf_counter()
        return self

    def collect_tokens(self, model_name: str, input_tokens: int, output_tokens: int):
        """让外部（例如 LLM 客户端）回调收集本阶段的耗费并折算钱"""
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cost_usd = calculate_token_cost(model_name, input_tokens, output_tokens)

    def write_details(self, key: str, value: Any):
        """往审计详细大 JSON 中塞日志载荷（如 Prompt，相似得分明细）"""
        self.details[key] = value

    def __exit__(self, exc_type, exc_val, exc_tb):
        end_tick = time.perf_counter()
        end_time = get_local_time()
        latency_ms = (end_tick - self.start_tick) * 1000.0

        status = "SUCCESS"
        error_msg = None
        if exc_type is not None:
            status = "FAILED"
            error_msg = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
            self.write_details("exception", str(exc_val))

        # 保证 session_id 完好
        s_id = self.session_id or get_session_id() or "ANONYMOUS"

        # ── 落入数据库 ──
        try:
            with get_session() as s:
                log = AgentAuditLog(
                    session_id=s_id,
                    trace_id=self.trace_id,
                    span_name=self.span_name,
                    start_time=self.start_time,
                    end_time=end_time,
                    latency_ms=round(latency_ms, 2),
                    input_tokens=self.input_tokens,
                    output_tokens=self.output_tokens,
                    cost_usd=self.cost_usd,
                    status=status,
                    error_message=error_msg
                )
                log.set_details(self.details)
                s.add(log)
                s.commit()
                
            logger.info(f"Trace Span 写入库完毕 => [{self.span_name}] 耗时 {latency_ms:.1f}ms 开销 ${self.cost_usd:.6f}", extra={
                "trace_id": self.trace_id,
                "cost": self.cost_usd
            })
        except Exception as e:
            logger.error(f"Trace 审计落盘异常: {e}，详情已转内部容错")


# 极简管理器方法便捷提供

def start_span(span_name: str, session_id: Optional[str] = None) -> SpanTracer:
    return SpanTracer(span_name, session_id)
