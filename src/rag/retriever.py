"""
RAG 向量检索器

1. 基于已 L2 归一化的向量，使用快速的纯 Python 点积计算余弦相似度
2. 无需任何 NumPy / SciPy 编译器依赖，实现纯粹、极高鲁棒召回
"""
from typing import Optional

from src.rag.embedder import get_embedder
from src.rag.knowledge_base import get_knowledge_base, KnowledgeChunk
from src.core.logger import get_logger

logger = get_logger(__name__)


def dot_product(v1: list[float], v2: list[float]) -> float:
    """计算两个实数对齐轴向量的点积。如果维度因降级不统一，则采用极小维上限对齐。"""
    limit = min(len(v1), len(v2))
    if limit == 0:
        return 0.0
    return sum(v1[i] * v2[i] for i in range(limit))


class Retriever:
    """系统语义召回检索器"""

    def __init__(self):
        self.kb = get_knowledge_base()
        self.embedder = get_embedder()

    def retrieve(self, query: str, top_k: int = 3) -> list[dict]:
        """执行语义距离召回计算"""
        if not self.kb.chunks:
            logger.warning("知识库此时是空的，无检索内容")
            return []

        # 1. 自动适配获取该查询句子的匹配向量 (双模)
        query_vector = self.embedder.get_embedding(query)

        # 2. 遍历算力点积余弦接近度
        scored_chunks: list[tuple[float, KnowledgeChunk]] = []
        for chunk in self.kb.chunks:
            sim = dot_product(query_vector, chunk["embedding"])
            scored_chunks.append((sim, chunk))

        # 3. 按相似度得分逆序排列
        scored_chunks.sort(key=lambda x: x[0], reverse=True)

        # 4. 抽取 Top-K，并记录命中明细
        results = []
        for i in range(min(top_k, len(scored_chunks))):
            score, chunk = scored_chunks[i]
            results.append({
                "score": round(score, 4),
                "chunk_id": chunk["chunk_id"],
                "source": chunk["source"],
                "title": chunk["title"],
                "content": chunk["content"]
            })
            
        logger.info(f"RAG 语义检索完毕. Query: '{query[:30]}...' -> 召回前 {len(results)} 个分块首项 Score: {results[0]['score'] if results else 'N/A'}")
        return results


# 极简全局单例适配
_retriever_singleton: Optional[Retriever] = None

def get_retriever() -> Retriever:
    global _retriever_singleton
    if _retriever_singleton is None:
        _retriever_singleton = Retriever()
    return _retriever_singleton
