# src/core/logger.py

**结构化日志** — 统一日志格式，替代 print()。

| 组件 | 说明 |
|------|------|
| StructuredFormatter | `[时间] 级别 模块名 → 内容  {extra}` |
| setup_logging() | 一次性全局配置（幂等），控制台 + 可选文件 |
| get_logger(name) | 获取 logger，额外支持 extra 参数 |

输出示例：
```
[19:21:51] INFO  database.engine → 数据库初始化完成  {url=sqlite:///helpdesk.db}
```

**特点**：get_logger() 在 info/error/warning/debug 上注入 extra 参数，自动以 `_extra_` 前缀写入 LogRecord。
