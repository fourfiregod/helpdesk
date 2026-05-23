"""
Pytest 全局测试套件配置与 Mock 补丁门面 (conftest.py)

1. 在调用一切前，物理清空 local 测试数据库 'helpdesk.db' 并重新 DDL 初始化，确保 agent_audit_logs 表完美在磁盘就位
2. 注入全局静态占位 LLM Monkey Patch (Mock)，在 conftest 导入第一时间强行生效，0.1秒闪电返回精准分类与回答！
"""
import pytest
import os
import json
import re
from pathlib import Path
from sqlmodel import SQLModel


# ---------- 1. 物理清空本地磁盘库，扫清 UNIQUE 约束与 no such table 阴霾 ----------
@pytest.fixture(scope="session", autouse=True)
def _setup_physical_test_database():
    print("\n[conftest] 正在强力物理重建磁盘测试数据库结构...")
    
    from src.config import settings
    # 物理磁盘 db 路径
    db_file = Path(settings.project_root) / settings.DB_PATH
    if db_file.exists():
        try:
            # 强行删除
            os.remove(db_file)
            print("[conftest] 成功擦除历史遗留物理磁盘 helpdesk.db 脏文件！")
        except Exception as e:
            print(f"[conftest] 物理删除失败: {e}")

    # 调用 init_db 重新建表
    from src.database.engine import init_db
    init_db()
    
    # 强制在 RAG 系统执行一次纯真知识库重置拟合，清空单元测试测试主键产生的假词表干扰
    from src.rag.knowledge_base import get_knowledge_base
    kb = get_knowledge_base()
    kb.chunks = []
    kb.load_and_index()
    print("[conftest] 物理数据库表结构与 RAG 全文索引冷启动完毕！")

    yield


# ---------- 2. 注入全局静态智能 LLM 客户端 Monkey Patch (模块级顶层覆盖，确保0秒生效) ----------
from src.core.llm import LLMClient

def mock_chat_impl(self, messages: list[dict], system_prompt=None, response_format=None, **kwargs) -> str:
    # 1. 提取用户的最新语意词汇
    user_msg = ""
    for m in reversed(messages):
        if m.get("role") in ("user", "human"):
            user_msg = m.get("content", "")
            break
    
    # 2. 从 system_prompt 识别这是哪个节点的调用 (兼顾 kwargs 传参拦截)
    sys_str = system_prompt or kwargs.get("system_prompt") or ""
    
    # 补充：从 messages 数组里抓取可能拼入的 system_prompt 指引 (RAG 或者 action 拼接场景)
    for m in messages:
        if m.get("role") == "system":
            sys_str += " " + (m.get("content", ""))

    # ──────────────────────────────────────────────────
    # 状况 A：意图分类器 Triage Node 暂存调用
    # ──────────────────────────────────────────────────
    if "意图分类器" in sys_str or "intent" in sys_str or "triage" in self.model:
        # 拟合高精度分类 JSON 决策机
        intent = "general"
        urgency = "low"
        order_id = "null"
        
        # 匹配关键词
        if any(w in user_msg for w in ("退款", "退钱", "refund", "10", "120", "150", "99", "66")):
            intent = "refund"
            urgency = "medium"
        elif any(w in user_msg for w in ("包裹", "物流", "快递", "没收到", "时效")):
            intent = "logistics"
        elif any(w in user_msg for w in ("投诉", "差评", "态度")):
            intent = "complaint"
            urgency = "high"

        # 匹配订单号
        m_ord = re.search(r"ORD-[0-9]+", user_msg)
        if m_ord:
            order_id = m_ord.group(0)

        # 返回拟真 JSON String
        mock_json = {
            "intent": intent,
            "urgency": urgency,
            "order_id": order_id if order_id != "null" else None,
            "reason": "Mocked test categorization"
        }
        
        # 仿真 completions JSON usage
        from src.core.tracer import get_trace_id, SpanTracer
        if get_trace_id():
            with SpanTracer(span_name=f"llm_completion:{self.model}") as child:
                child.collect_tokens(self.model, 250, 45) # 仿真 triage token 消耗
        
        return json.dumps(mock_json)

    # ──────────────────────────────────────────────────
    # 状况 B：业务动作 Action Node 调用
    # ──────────────────────────────────────────────────
    elif "业务执行助手" in sys_str or "action" in sys_str or "execute" in sys_str:
        # 仿真决策
        refund_amount = None
        action_type = "unknown"
        
        # 使用高精匹配提取退款金额
        m_amt = re.search(r"([0-9\.]+)(?:美元|元)", user_msg)
        if not m_amt:
            m_amt = re.search(r"\$([0-9\.]+)", user_msg)
        
        if m_amt:
            refund_amount = float(m_amt.group(1))
            action_type = "calculate_refund"
        
        mock_action_json = {
            "order_id": "ORD-MOCK-777",
            "refund_amount": refund_amount,
            "product_name": "Test product",
            "action_type": action_type
        }
        
        from src.core.tracer import get_trace_id, SpanTracer
        if get_trace_id():
            with SpanTracer(span_name=f"llm_completion:{self.model}") as child:
                child.collect_tokens(self.model, 380, 60)
        
        return json.dumps(mock_action_json)

    # ──────────────────────────────────────────────────
    # 状况 C：RAG Node 回答生成调用
    # ──────────────────────────────────────────────────
    else:
        # 仿真 RAG 答复
        reply = "我已经基于大嘴鸭客服文档仔细查阅了您关于物流和退货的内容。标准国际直邮在运往美国时一般只需要 8-17 天。如果您申请了退款，PayPal 或者 Stripe 渠道我们将在 3-10 个工作日原路退还。"
        
        # ── 仿真流式逐字推送 ──
        from src.core.tracer import token_queue_var
        q = token_queue_var.get()
        if q is not None:
            # 仿真逐字投递
            import time
            for char in reply:
                q.put(char)
                time.sleep(0.001)

        from src.core.tracer import get_trace_id, SpanTracer
        if get_trace_id():
            with SpanTracer(span_name=f"llm_completion:{self.model}") as child:
                child.collect_tokens(self.model, 1800, 150) # 仿真内联 RAG 高 token 开销
                
        return reply

# 0 秒强制重写，彻底规避任何因导入先后引起的 mock 崩塌失灵！
LLMClient.chat = mock_chat_impl
print("[conftest] 全局大语言模型 Mock 顶层哨兵成功拦截锁闭！")
