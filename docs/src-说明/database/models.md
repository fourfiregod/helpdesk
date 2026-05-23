# src/database/models.py

**ORM 表模型** — 两张核心业务表。

### InteractionSession（会话持久化）
| 字段 | 说明 |
|------|------|
| session_id (PK) | 格式 SES-XXXXXXXXXXXXXXXX |
| current_agent | 当前值班 triage/rag/action/human |
| status | ACTIVE / AWAITING_HUMAN / COMPLETED |
| context_json (Text) | AgentState 完整序列化，服务重启后恢复现场 |
| updated_at | 自动更新 |

关键方法：`set_context(state)` / `get_context()` 序列化/反序列化 AgentState，含 JSON 损坏容错。

### InternalTicket（人工工单）
| 字段 | 说明 |
|------|------|
| ticket_id (PK) | REF-YYYYMMDDHHmmss / ESC-YYYYMMDDHHmmss |
| session_id (FK) | 关联会话 |
| ticket_type | refund_approval / human_escalation |
| status | PENDING → APPROVED / REJECTED / RESOLVED |
| details_json (Text) | 工单载荷：金额、订单号、原因 |
| created_at | 自动创建 |

关键方法：`set_details(dict)` / `get_details()`。
