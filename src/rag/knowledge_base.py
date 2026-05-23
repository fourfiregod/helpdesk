"""
RAG 语义知识库管理器

1. 扫描加载 knowledge/ 下的主业务 markdown 文档
2. 细粒度分块切片 (Chunking)，提取标题段落
3. 预载并持久化在内存索引（支持离线 fallback 与在线全匹配）
"""
import re
from pathlib import Path
from typing import TypedDict, Optional

from src.rag.embedder import get_embedder
from src.core.logger import get_logger

logger = get_logger(__name__)


class KnowledgeChunk(TypedDict):
    """标准的 RAG 切片格式"""
    chunk_id: str      # logistics_policy.md#运送时效
    source: str        # logistics_policy.md
    title: str         # 运送时效
    content: str       # 核心条款内容
    embedding: list[float]  # 句向量 / 降级稀疏向量


class KnowledgeBase:
    """内部语义知识库载体"""

    def __init__(self):
        self.chunks: list[KnowledgeChunk] = []

    def chunk_document(self, filename: str, text: str) -> list[dict]:
        """将单个 markdown 文本按照二级/三级标题 (## 或 ###) 进行分段切片"""
        chunks = []
        # 以 markdown 二级以上标题切分段落
        sections = re.split(r"\n(?=##+ )", text)
        
        doc_header = "通用"
        if sections and not sections[0].startswith("##"):
            # 开篇没有标题的段落，作为前言/概要段落
            first = sections.pop(0).strip()
            if first:
                chunks.append({
                    "title": "概述",
                    "content": first
                })

        for sec in sections:
            sec = sec.strip()
            if not sec:
                continue
            lines = sec.split("\n")
            title_line = lines[0]
            # 剥离 "## " 标记
            title = title_line.replace("#", "").strip()
            content = "\n".join(lines[1:]).strip()
            if content:
                chunks.append({
                    "title": title,
                    "content": content
                })
        
        return chunks

    def load_and_index(self):
        """扫描 knowledge 文件夹，解析并索引化全部文档切片"""
        base_dir = Path(__file__).resolve().parent.parent.parent / "knowledge"
        if not base_dir.is_dir():
            logger.error(f"核心知识库目录未找到: {base_dir}，初始化受阻！")
            return

        self.chunks = []

        # 1. 扫描全部 Markdown 文件
        for filepath in sorted(base_dir.glob("*.md")):
            try:
                content = filepath.read_text(encoding="utf-8").strip()
                if not content:
                    continue
                
                # 显式细粒度切片
                doc_chunks = self.chunk_document(filepath.name, content)
                for idx, c in enumerate(doc_chunks):
                    chunk_id = f"{filepath.name}#{c['title']}"
                    self.chunks.append({
                        "chunk_id": chunk_id,
                        "source": filepath.name,
                        "title": c["title"],
                        "content": c["content"],
                        "embedding": []
                    })
                
                logger.info(f"解析知识文档成功: {filepath.name}，生成切片数: {len(doc_chunks)}")
            except Exception as e:
                logger.error(f"解析文档异常: {filepath.name}，报错: {e}")

        # 2. 批量化渲染语义向量索引
        embedder = get_embedder()
        logger.info("正在为知识库全量渲染语义关联向量 (BGE)...")
        for c in self.chunks:
            c["embedding"] = embedder.get_embedding(f"{c['title']}\n{c['content']}")
        
        logger.info(f"RAG 全文向量索引加载就绪，累计切片数: {len(self.chunks)}")


# 全局单例
_kb_singleton: Optional[KnowledgeBase] = None

def get_knowledge_base() -> KnowledgeBase:
    global _kb_singleton
    if _kb_singleton is None:
        _kb_singleton = KnowledgeBase()
        _kb_singleton.load_and_index()
    return _kb_singleton
