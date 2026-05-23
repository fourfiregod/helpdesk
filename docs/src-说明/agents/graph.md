# src/agents/graph.py

**LangGraph 状态机引擎** — `StateGraph` + 条件边 + `MemorySaver`。

### 重构后拓扑图

```
__start__
    │
    ▼
  triage ──条件边──→ rag / action / human
                          │            │
                    rag ──条件边──→ human / END
                    action ──条件边──→ human / END
                    human ──条件边──→ triage / END
```

### 拦截防刷设计 (HITL)

为了解决人工处理排队期间（`status == AWAITING_HUMAN`），用户重复打字导致的 LLM 误踩重复计费与状态乱跳：
我们再 `run_graph()` 入口处加入了**最强硬的就地挂起拦截器**：

```python
if state.status == "AWAITING_HUMAN" and state.current_agent == "human":
    # 瞬间锁定，不激活 StateGraph 拓扑运算，极其优雅安全！
    return human_node(state)
```

### 条件边路由器（4 个）

| 路由器 | 条件判定 | 下一站 |
|--------|---------|--------|
| `triage_router()` | `intent` / `error_count` | action / rag / human |
| `rag_router()` | `error_count` | human / END |
| `action_router()` | `is_escalated` | human / END |
| **`human_router()`** | `state.status` | **triage (审批解锁后)** / END (挂起中) |
