"""
RAG 双模嵌入生成器

1. 在线模式：调用 OpenAI SDK 兼容的 /v1/embeddings API 接口。
2. 离线模式：使用 sentence-transformers 本地 BGE 模型（BAAI/bge-small-zh），
   无需网络、无需 API Key，数据不出内网，精度远超 TF-IDF 关键词匹配。
"""
import math
from typing import Optional
from openai import OpenAI

from src.config import settings
from src.core.logger import get_logger

logger = get_logger(__name__)


class EmbeddingClient:
    """双模嵌入客户端，离线使用 BGE 本地模型，在线降级到 API"""

    def __init__(self):
        self.api_key = settings.EMBEDDING_KEY
        self.base_url = settings.EMBEDDING_BASE_URL
        self.model = settings.EMBEDDING_MODEL or "text-embedding-3-small"

        self.client: Optional[OpenAI] = None
        if self.api_key and self.base_url:
            try:
                self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
                logger.info("RAG Embedding API 客户端配置成功", extra={
                    "base_url": self.base_url,
                    "model": self.model
                })
            except Exception as e:
                logger.warning(f"构建 API Embedding 客户端失败: {e}，将采用本地 BGE 模型")
        else:
            logger.info("未配置外部 Embedding 端点，使用本地 BGE 模型 (sentence-transformers)")

        # 本地模型懒加载
        self._local_model = None

    def _load_local_model(self):
        """懒加载 sentence-transformers 本地模型（仅首次调用时下载）"""
        if self._local_model is not None:
            return self._local_model
        try:
            from sentence_transformers import SentenceTransformer
            model_name = "BAAI/bge-small-zh"
            logger.info(f"正在加载本地 Embedding 模型: {model_name}（首次会下载，后续缓存）")
            self._local_model = SentenceTransformer(model_name)
            logger.info("本地 BGE 模型加载完成")
        except Exception as e:
            logger.error(f"加载 BGE 模型失败: {e}")
            raise
        return self._local_model

    def get_embedding(self, text: str) -> list[float]:
        """核心双模嵌入：优先在线 API，失败或未配置则使用本地 BGE"""
        if self.client:
            try:
                resp = self.client.embeddings.create(
                    input=[text],
                    model=self.model,
                    timeout=3.0
                )
                return resp.data[0].embedding
            except Exception as e:
                logger.warning(f"在线 API 获取 Embedding 异常: {e}，降级到本地 BGE 模型")

        # 本地 BGE 模型
        model = self._load_local_model()
        emb = model.encode(text, normalize_embeddings=True)
        # embed with normalization for direct cosine similarity via dot product
        return emb.tolist()


# 极简全局单例适配
_embedder_singleton: Optional[EmbeddingClient] = None


def get_embedder() -> EmbeddingClient:
    global _embedder_singleton
    if _embedder_singleton is None:
        _embedder_singleton = EmbeddingClient()
    return _embedder_singleton
