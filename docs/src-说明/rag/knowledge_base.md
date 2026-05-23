# src/rag/knowledge_base.py

**语义知识库管理器** — 负责知识档案扫描、细粒度分块（Chunking）与批量特征索引渲染。

### 核心功能

1. **细粒度切片处理 (Markdown Chunking)**：
   - 提取时自动利用正则定位 `##` 或 `###` 二级及以上段落标记。
   - 保留首篇前言（无级标题）作为「概述」切片。
   - 分段抽离为 `title` 和 `content` 子实体，抛弃揉杂大文本，确保生成的 Prompt 精致且具备极高召回指向性。
2. **多模特征对齐与全局加载**：
   - 冷启动触发 `load_and_index()`。
   - 扫描 `knowledge/` 下全部 md 文件（物流、退款、FAQ、投诉、商品）。
   - 自动获取 `EmbeddingClient` 进行句向量 / 特征向量提取，赋予给每个 `KnowledgeChunk` 的 `embedding` 数组中持久存留。
