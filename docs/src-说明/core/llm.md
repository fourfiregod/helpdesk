# src/core/llm.py

**多 Provider LLM 适配器** — 基于 OpenAI SDK 统一封装两路 LLM。

| 类/函数 | 说明 |
|---------|------|
| LLMClient | chat() 封装，支持 response_format: json_object |
| get_triage_llm() | Gemini 3 Flash（本地代理），懒加载单例 |
| get_answer_llm() | DeepSeek Chat（直连），懒加载单例 |

**两路分工**：
| Node | Provider | 用途 |
|------|----------|------|
| TriageNode | Gemini | 意图分类 JSON |
| RAGNode | DeepSeek | 知识库回答 |
| ActionNode | DeepSeek | 业务参数提取 JSON |

**特点**：统一接口换 Provider 只改配置不改代码；两路共享 LLMClient 类，仅初始化参数不同。
