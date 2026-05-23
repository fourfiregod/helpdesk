"""
配置中心：从 .env 文件或环境变量读取配置
"""
import os
from pathlib import Path
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional




def _load_dotenv(path: str | None = None):
    """手动解析 .env 文件，如果不存在则跳过"""
    if path is None:
        # 默认在当前项目根目录找 .env
        path = str(Path(__file__).resolve().parent.parent / ".env")

    if not os.path.isfile(path):
        return  # 没有 .env 文件也不用报错

    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if key and value:
                os.environ.setdefault(key, value)




class Settings(BaseModel):
    """
    应用全局配置，从 .env / 环境变量加载。
    """
    DB_TYPE: str = Field(default="sqlite")
    DB_PATH: str = Field(default="helpdesk.db")
    DB_DSN: str = Field(default="")

    LOG_LEVEL: str = Field(default="INFO")
    LOG_FILE: str = Field(default="")

    # ---- LLM - Triage（Gemini） ----
    LLM_TRIAGE_KEY: str = ""
    LLM_TRIAGE_BASE_URL: str = ""
    LLM_TRIAGE_MODEL: str = ""

    # ---- LLM - Answer（DeepSeek） ----
    LLM_ANSWER_KEY: str = ""
    LLM_ANSWER_BASE_URL: str = ""
    LLM_ANSWER_MODEL: str = ""

    # ---- Redis（可选） ----
    REDIS_URL: str = Field(default="", description="Redis 连接串，为空时禁用 Redis 缓存")

    # ---- Embedding（在线/离线双模） ----
    EMBEDDING_KEY: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = ""
    _project_root: str = ""

    @model_validator(mode="before")
    @classmethod
    def _load_from_env(cls, data: dict) -> dict:
        """从环境变量覆盖字段值"""
        env_fields = [
            "DB_TYPE", "DB_PATH", "DB_DSN",
            "LOG_LEVEL", "LOG_FILE",
            "REDIS_URL",
            "LLM_TRIAGE_KEY", "LLM_TRIAGE_BASE_URL", "LLM_TRIAGE_MODEL",
            "LLM_ANSWER_KEY", "LLM_ANSWER_BASE_URL", "LLM_ANSWER_MODEL",
            "EMBEDDING_KEY", "EMBEDDING_BASE_URL", "EMBEDDING_MODEL",
        ]
        for f in env_fields:
            env_val = os.environ.get(f)
            if env_val and not data.get(f):
                data[f] = env_val
        return data

    @model_validator(mode="after")
    def _set_project_root(self):
        self._project_root = str(Path(__file__).resolve().parent.parent)
        return self

    @property
    def project_root(self) -> str:
        return self._project_root

    @property
    def DB_URL(self) -> str:
        """生成完整的 SQLAlchemy 数据库连接串"""
        if self.DB_TYPE == "postgresql" and self.DB_DSN:
            return self.DB_DSN
        # 默认返回 SQLite 连接
        db_path = self.DB_PATH
        if not os.path.isabs(db_path):
            db_path = os.path.join(self._project_root, db_path)
        return f"sqlite:///{db_path}"

    @property
    def DB_ECHO(self) -> bool:
        """是否打印 SQL 语句（开发调试用）"""
        return self.LOG_LEVEL == "DEBUG"

    model_config = {
        "extra": "forbid",
        "validate_default": True,
    }



_load_dotenv()
settings = Settings()
