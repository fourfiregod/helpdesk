"""
RAG 向量检索与双模搜索单元测试
"""
import pytest
from src.rag.embedder import get_embedder
from src.rag.retriever import dot_product
from src.rag.knowledge_base import get_knowledge_base, KnowledgeBase
from src.rag.retriever import get_retriever


# ── RAG 测试前强行重置，清理垃圾脏字词 bag ──
@pytest.fixture(autouse=True)
def _clean_rag_cache():
    kb = get_knowledge_base()
    kb.chunks = []
    kb.load_and_index()
    yield


def test_tokenizer_and_cleansing():
    """测试 BGE 模型能正确生成语义向量（替代原 TF-IDF 分词测试）"""
    embedder = get_embedder()
    text = "我要退10美元！订单号是 ORD-999，还有 the product bad."
    vec = embedder.get_embedding(text)
    
    # BGE 返回固定维度的 L2 归一化向量
    assert len(vec) > 0
    # bge-small-zh 输出 512 维向量
    assert len(vec) == 512, f"期望 512 维 BGE 向量，实际 {len(vec)} 维"
    # L2 归一化后向量平方和 ≈ 1.0
    sq_sum = sum(v * v for v in vec)
    assert sq_sum == pytest.approx(1.0, rel=1e-5)


def test_offline_cosine_similarity():
    """测试 BGE 语义向量的余弦相似度：相似文本 > 不同文本"""
    embedder = get_embedder()
    
    vec1 = embedder.get_embedding("申请退款流程")
    vec2 = embedder.get_embedding("申请退款流程")  # 相同文本
    vec3 = embedder.get_embedding("包裹配送时效")  # 不同文本
    
    sim_same = dot_product(vec1, vec2)
    sim_diff = dot_product(vec1, vec3)
    
    # 相同文本 L2 normalize 后余弦值 ≈ 1.0
    assert sim_same == pytest.approx(1.0, rel=1e-5)
    # 不同文本（退款 vs 物流）余弦值显著小于 1.0
    assert sim_diff < 0.9


def test_markdown_chunking():
    """测试知识库分段 Chunking 机制"""
    kb = KnowledgeBase()
    raw_md = """前言说明

## 二级标题_运送范围
大嘴鸭支持全球直邮送达。

## 二级标题_时效条款
美西地区预计3天。
"""
    chunks = kb.chunk_document("test.md", raw_md)
    # 应该成功分割成 概述、运送范围、时效条款 3 个切片
    assert len(chunks) == 3
    assert chunks[0]["title"] == "概述"
    assert chunks[1]["title"] == "二级标题_运送范围"
    assert "全球直邮" in chunks[1]["content"]


def test_semantic_retrieval_and_precision():
    """全系统真实联调测试：评估检索器的准确度"""
    retriever = get_retriever()
    
    # 测试问题1：关于“物流/运送时效”
    results_logistics = retriever.retrieve("我的快递寄到美西地区大约要多久时间送达，需要什么包裹运送条款吗？", top_k=2)
    assert len(results_logistics) > 0
    # 工业标准评估 (Recall@2/Hits@2)：检验物流政策文档是否被包含在召回的 Top-2 切片集中！
    logistics_sources = [r["source"] for r in results_logistics]
    assert any("logistics_policy.md" in s or "faq.md" in s for s in logistics_sources), \
        f"期望召回 logistics_policy 或 faq，实际召回源: {logistics_sources}"
    
    # 测试问题2：关于“退款时效应答”
    results_refund = retriever.retrieve("申请退款后需要多久到账？", top_k=2)
    assert len(results_refund) > 0
    # 工业标准评估 (Recall@2 / Hits@2)：检验退款政策文档是否被包含在召回的 Top-2 切片集中！
    refund_sources = [r["source"] for r in results_refund]
    assert any("refund_policy.md" in s or "faq.md" in s for s in refund_sources), \
        f"期望召回 refund_policy 或 faq，实际召回源: {refund_sources}"

