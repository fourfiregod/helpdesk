# src/database/engine.py

**数据库引擎管理** — 引擎 + 会话上下文 + DDL 初始化。

| 函数/对象 | 说明 |
|-----------|------|
| `engine`（模块级） | SQLModel 引擎实例 |
| `get_session()` | 上下文管理器 → yield Session → 自动 commit/rollback |
| `init_db()` | 幂等创建表，已存在不重复创建 |

```python
with get_session() as session:
    session.add(ticket)    # 离开 with 块自动 commit
```
