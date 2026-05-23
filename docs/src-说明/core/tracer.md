# src/core/tracer.py

**可观测性与调用链 Trace 追踪审计器** — 大嘴鸭客服系统的“监控天眼”。

### 核心设计

1. **零侵入上下文传递 (ContextVar)**：
   - 彻底摒弃臃肿的在函数间层层传递参数的传统思路。
   - 使用 Python 标准库 `contextvars` 在当前协程/任务范围内绑定 `trace_id` 和 `session_id`。
   - 无论是顶层 API 组件还是最底层的数据库、LLM 运行单元，调用 `get_trace_id()` 即可瞬时获得，极大地解耦了架构！
2. **高精度计费财务算子**：
   - 模块内固定注册各个模型的 Input 和 Output 费率美金价格：
     - Gemini 3 Flash：$0.075 / $0.30 per 1M tokens
     - DeepSeek Chat V3：$0.14 / $0.28 per 1M tokens
   - 提供 `calculate_token_cost()` 算子，每次 completions API 回应后，现场根据大模型返回的 `usage.prompt_tokens` 与 `completion_tokens` 计算出微美分级的扣款账单数据！
3. **分段计时管理器 `SpanTracer`**：
   - 使用 `with start_span("span_name") as span` 包裹业务代码。
   - 借助 `time.perf_counter()` 提取最高精确度的跨度毫秒值（`latency_ms`）。
   - 在退出 with 块时，自动将本阶段的耗时、Token 数、费用开销、状态与异常详情写回 SQLite `agent_audit_logs` 表，完成链路日志的高并发沉淀。

### 关键接口

- `set_trace_context(session_id, trace_id=None)` — 绑定上下文唯一 Trace 锁。
- `calculate_token_cost(model_name, input_tokens, output_tokens) -> float` — 财务折算算子。
- `start_span(span_name, session_id=None) -> SpanTracer` — 启动审计 Span。
