"""
统一错误处理：自定义异常层次结构

所有自定义异常继承 AgentHelpdeskError，方便外层统一捕获。
每个异常携带 context 字典，记录出错的现场信息。
"""


class AgentHelpdeskError(Exception):
    """所有自定义异常的基类"""

    def __init__(self, message: str, context: dict | None = None):
        self.context = context or {}
        super().__init__(message)

    def with_context(self, **kwargs) -> "AgentHelpdeskError":
        """链式调用追加上下文"""
        self.context.update(kwargs)
        return self


class ConfigError(AgentHelpdeskError):
    """配置相关错误：缺少必要配置、格式错误等"""
    pass


class DatabaseError(AgentHelpdeskError):
    """数据库操作错误：连接失败、查询异常等"""
    pass


class AgentError(AgentHelpdeskError):
    """Agent 执行错误：状态机异常、路由失败等"""
    pass


class ToolError(AgentHelpdeskError):
    """工具调用错误：API 调用失败、参数校验失败等"""
    pass


class LLMError(AgentHelpdeskError):
    """大模型调用错误：API 超时、Token 超限、格式异常等"""
    pass
