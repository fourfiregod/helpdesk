# src/agents/nodes.py

**四 Agent Node 实现** — 每个 Node 接收 → 处理 → 返回 AgentState 字典，不包含路由。

---

## triage_node() — 意图分类
- 仅识别用户意图并提取订单号，路由方向收纳于外部条件边。

---

## rag_node() — 知识库问答
- 升级为精细切片的向量检索（Top-2 条件召回），有效限制 Token 窗口消耗并提供最高匹配内容呈递。

---

## action_node() — 业务执行
- **升级**：当金额大于 $50 触发大额退款时，创建 `refund_approval` 工单，并将生成的 `ticket_id` 自动回填至共享状态 `state.current_ticket_id` 中，作为人机交互挂起的抓手。

---

## human_node() — 人工挂起与审批轮询拦截
- 它是人机交互闭环的核心入口。
- **无挂起工单场景**：现场生成 escalation 转人工类型工单并绑定。
- **轮询查询机制**：自动查核数据库中该绑定的 `current_ticket_id` 状态。
  - `status == APPROVED` （人工主管已批复）：自动解锁会话，重置 `status = ACTIVE`、`is_escalated = False`，注入“主管特批通过”通知消息并流转回 triage。
  - `status == REJECTED` （人工批复驳回）：解锁流程，注入委婉驳回说明。
  - `status == PENDING` （人工排队中）：封锁 `status = AWAITING_HUMAN` 重置排队安抚，不允许重复消息污染回路。
