# src/main.py

**应用 CLI 入口** — 初始化日志 + 数据库。

- `main()` → `setup_logging()` → `init_db()` → 就绪日志

API 模式走 `server.py`，不从此入口启动。供计划任务 / CLI 使用。
