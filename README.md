# 🦆 DarkDuck Agent-Helpdesk

企业级智能客服 + 工单多 Agent 协作系统。基于 LangGraph 状态机、DeepSeek LLM、BGE 语义检索，支持流式 SSE 对话、HITL 人机协同、Redis 缓存、MCP 外部工具协议。

## 架构

```
用户端 (SSE) ─→ FastAPI ─→ LangGraph StateMachine ─→ DeepSeek / BGE
                                            │
主管端 (看板) ─→ FastAPI ─→ PostgreSQL / Redis ─→ MCP Server
```

## 快速开始

```bash
pip install -r requirements.txt
cp .env.example .env     # 编辑 API Key
python server.py         # http://localhost:8000
```

## 功能

- 🤖 **AI 客服**：DeepSeek 驱动，Triage → RAG / Action 状态机流转
- 📚 **语义检索**：BAAI/bge-small-zh 本地向量模型，离线 512 维语义匹配
- 👨‍💼 **人机协同**：大额退款自动转人工，主管一键审批/驳回
- 📊 **质量看板**：DeepSeek 自动评分 + 用户 👍/👎 反馈
- ⚡ **SSE 流式**：逐字推送，打字机效果
- 🔐 **登录鉴权**：用户名绑定 session，跨设备恢复历史
- 🗄️ **Redis 缓存**：会话缓存 / FAQ 热点 / 限流（可选，静默降级）
- 🔌 **MCP 协议**：FastMCP Server，9 工具暴露系统能力
- 🐘 **PostgreSQL**：一键切换 SQLite ↔ PostgreSQL

## 技术栈

| 层 | 技术 |
|----|------|
| 状态机 | LangGraph v1.2.x |
| LLM | DeepSeek Chat (OpenAI SDK) |
| 向量 | BAAI/bge-small-zh (sentence-transformers) |
| 后端 | FastAPI + SQLModel |
| 数据库 | SQLite / PostgreSQL (一键切换) |
| 缓存 | Redis (可选) |
| 协议 | MCP (Model Context Protocol) |
| 前端 | Tailwind CSS + Lucide Icons |

## 压测结果

单实例（FastAPI + PostgreSQL）在 500 并发用户下 100% 通过，吞吐 16+ req/s。

## 目录结构

```
src/
├── agents/        ← LangGraph StateMachine + 4 Node
├── api/           ← FastAPI (12 端点)
├── auth/          ← 登录鉴权
├── core/          ← LLM / Cache / Trace / Logger
├── database/      ← ORM 模型 + 引擎
├── mcp/           ← MCP Server (9 工具)
└── rag/           ← BGE 向量检索 + 知识库
```
