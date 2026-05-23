# src/api/server.py

**FastAPI RESTful 服务** — 暴露 HTTP 接口，内部调用 Graph 引擎。

### 端点一览

| 端点 | 方法 | 职责 |
|------|------|------|
| `/` | GET | 健康检查 |
| `/chat` | POST | 聊天交互通道（AWAITING_HUMAN 时执行防刷拦截） |
| `/sessions/{id}` | GET | 查会话状态 |
| `/tickets` | GET | 查工单列表（?status=PENDING 过滤） |
| `/tickets/{id}/approve` | POST | **人机流转新引入**：审批通过指定的工单并触发闭环自动恢复唤醒会话 |
| `/tickets/{id}/reject` | POST | **人机流转新引入**：驳回撤销指定的工单并自动接入被拒响应话术 |
| `/sessions/{id}/traces` | GET | **可观测性新引入**：获取指定会话下产生的全部调用链调用链审计细节与财务开销 |

### 自动唤醒流 (Resume Loop)

审批接口接收到主管操作指示后：
```python
# API 特权解锁并更新落盘
state.status = "ACTIVE"
state.is_escalated = False
state.current_ticket_id = None
state.stage = "hitl_approved_done"
# 重新激活并归档回数据池
_persist_state(session_id, state)
```
这保证了当用户再次发消息或在控制台状态机被激活时，整个系统已经完成了挂挂起的完全解开，回归到高效的日常服务中！
