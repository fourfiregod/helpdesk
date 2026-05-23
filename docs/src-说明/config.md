# src/config.py

**全局配置中心** — 从 `.env` / 环境变量双源加载。

- `_load_dotenv()` — 手动解析 .env 注入环境变量，文件不存在时静默跳过
- `Settings(BaseModel)` — Pydantic v2 配置模型
- `settings`（模块级单例）— `from src.config import settings` 即用

**配置字段**：
| 组 | 字段 | 说明 |
|----|------|------|
| 数据库 | DB_TYPE / DB_PATH / DB_DSN | SQLite → PostgreSQL 切换 |
| 日志 | LOG_LEVEL / LOG_FILE | 级别 + 文件路径 |
| Triage LLM | LLM_TRIAGE_KEY / BASE_URL / MODEL | Gemini 代理参数 |
| Answer LLM | LLM_ANSWER_KEY / BASE_URL / MODEL | DeepSeek 直连参数 |

**特点**：DB_URL / DB_ECHO 是计算属性；DB_ECHO 在 DEBUG 级别自动打印 SQL；`extra:"forbid"` 防未定义字段。
