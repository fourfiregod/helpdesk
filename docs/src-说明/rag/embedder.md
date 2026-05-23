# src/rag/embedder.py

**双模嵌入向量生成器** — 兼顾云端大模型强大语义理解与离线本地极高可靠度。

### 核心功能

1. **在线 Embedding 接口适配**：配置 `EMBEDDING_KEY` 和 `EMBEDDING_BASE_URL` 时，自动采用 OpenAI-compatible 协议的 `/v1/embeddings` 生成标准高阶稠密句向量。
2. **纯 Python 离线降级引擎**：无配置或突发断网时，自动流畅切换为本地 TF-IDF 实数稀疏特征向量描述。
3. **安全自控机制**：
   - 内部支持 `timeout=3.0` 超时保险锁，即使云端端点卡死也能秒级降级。
   - 对外输出的向量（无论是 API 稠密向量还是离线稀疏向量）一律在输出前完成 **L2 归一化 (L2 Normalize)**，确保检索距离度量在下游可以简化为超高速的点积计算：
     $$\text{L2 Vector: } \|v\| = \sqrt{\sum v_i^2} = 1.0$$

### 关键接口

- `fit_offline_vocab(documents: list[str])` — 根据录入文本自动拟合离线轻量词频及全局 IDF 逆文档频字典（平滑平移，防除以零）。
- `embed_text_offline(text: str) -> list[float]` — 输出稀疏且对齐好的离线归一化向量特征线。
- `get_embedding(text: str) -> list[float]` — 极高鲁棒性的主入口，一句话获取特征对齐实向量。
