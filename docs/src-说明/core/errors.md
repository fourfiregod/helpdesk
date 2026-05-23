# src/core/errors.py

**异常层次** — 自根异常派生子类，上层可精准分类捕获。

```
AgentHelpdeskError
├── ConfigError      配置错误
├── DatabaseError    数据库错误
├── AgentError       状态机错误
├── ToolError        工具调用错误
└── LLMError         LLM 调用错误
```
