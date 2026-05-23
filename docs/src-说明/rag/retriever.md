# src/rag/retriever.py

**向量检索器** — 负责在高维实数空间中寻找最匹配的前 Top-K 端点条目。

### 核心设计

1. **零编译器依赖**：由于在 `embedder.py` 生成的稠密/稀疏向量一律在输出前完成 **L2 归一化 (L2 Normalized)**，此时余弦距离计算可直接等价于**向量点积 (Dot Product)**：
   $$\text{CosineSimilarity}(A, B) = A \cdot B = \sum A_i B_i$$
   这允许该检索器使用**纯 Python 内建高内聚循环**完成极速的点积运算，完全不再依赖 C++ 编译的底层库。
2. **多模统一边界**：
   - 适配器在输入查询词时，无论在线 API 维度（如 1536 维）还是底层 TF-IDF（词空间维度），均会自动以向量特征轴作点积。
   - 点积异常时使用最小维度上限对齐保护。

### 关键接口

- `dot_product(v1, v2) -> float` — 纯 Python 极简超快归一化点积。
- `retrieve(query: str, top_k: int = 3) -> list[dict]` — 执行距离度量并降序检索。
