"""
MCP Server 快捷启动入口

启动 MCP (Model Context Protocol) 服务，将客服系统核心功能
暴露为标准工具接口，供 Claude Desktop、Cline、VS Code 等调用。

用法:
    python run_mcp.py                  # 默认 :8100
    python run_mcp.py --port 8200      # 指定端口
    python run_mcp.py --host 0.0.0.0   # 允许外部访问

连接 MCP Client 时使用:
    http://127.0.0.1:8100/sse
"""
import sys
from src.mcp.server import start

if __name__ == "__main__":
    host = "127.0.0.1"
    port = 8100

    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        if idx + 1 < len(sys.argv):
            port = int(sys.argv[idx + 1])
    if "--host" in sys.argv:
        idx = sys.argv.index("--host")
        if idx + 1 < len(sys.argv):
            host = sys.argv[idx + 1]

    start(host=host, port=port)
