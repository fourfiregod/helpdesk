# src/agents/state_machine.py

**AgentState — 运行时共享状态**（12 个有效字段）

所有 Node 读写此 Pydantic 黑板，是整个状态机的数据核心。

| 字段 | 默认值 | 说明 |
|------|--------|------|
| session_id | "" | DB 会话 ID |
| current_agent | "triage" | 当前值班 Agent |
| status | "ACTIVE" | ACTIVE → AWAITING_HUMAN / COMPLETED |
| stage | "" | 步骤进度标识 |
| messages | [] | 完整对话记录 |
| intent | None | refund/logistics/policy/complaint/general |
| urgency | None | high/medium/low |
| order_id | None | 订单号 |
| refund_amount | None | 退款金额 |
| is_escalated | False | 已转人工 |
| error_count | 0 | 连续失败次数 |
| **current_ticket_id** | None | **新引入**：当前挂起/等待审批的工单 ID (HITL 协同关联键) |

**关键设计**：`extra:"forbid"` 防未定义字段；`frozen:False` 允许就地修改；所有字段有默认值；序列化链打包入库。
