"""
数据库层单元测试
"""
import pytest
from datetime import datetime
from sqlmodel import create_engine, Session as DbSession, select, SQLModel
from src.database.models import InteractionSession, InternalTicket

# ---------- 测试数据库（独立文件，不碰生产库） ----------
# 使用内存数据库，彻底避免文件锁问题
TEST_URL = "sqlite:///"
test_engine = create_engine(TEST_URL, echo=False)


# ---------- Fixtures ----------
@pytest.fixture(autouse=True)
def _setup_db():
    """每条测试前重建所有表，保证环境干净"""
    SQLModel.metadata.drop_all(test_engine)  # 删所有表
    SQLModel.metadata.create_all(test_engine)  # 重新建
    yield


# ---------- InteractionSession 测试 ----------
class TestInteractionSession:
    def test_create_session_defaults(self):
        """创建会话，验证默认值"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_001")
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_001"
                )
            ).one()
            assert s.current_agent == "triage"
            assert s.status == "ACTIVE"
            assert s.get_context() == {}

    def test_session_status_transition(self):
        """会话状态流转：ACTIVE -> AWAITING_HUMAN -> COMPLETED"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_002")
            session.add(s)
            session.commit()

        # 切换到 AWAITING_HUMAN
        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_002"
                )
            ).one()
            s.current_agent = "human"
            s.status = "AWAITING_HUMAN"
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_002"
                )
            ).one()
            assert s.current_agent == "human"
            assert s.status == "AWAITING_HUMAN"

        # 切换到 COMPLETED
        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_002"
                )
            ).one()
            s.status = "COMPLETED"
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_002"
                )
            ).one()
            assert s.status == "COMPLETED"

    def test_context_serialization(self):
        """测试 get_context / set_context 的序列化与反序列化"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_003")
            s.set_context({
                "messages": [
                    {"role": "user", "content": "我要退货"},
                    {"role": "assistant", "content": "请问订单号是多少？"},
                ],
                "triage_result": {"intent": "refund", "urgency": "high"},
                "order_id": "ORD888",
            })
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_003"
                )
            ).one()
            ctx = s.get_context()
            assert len(ctx["messages"]) == 2
            assert ctx["messages"][0]["content"] == "我要退货"
            assert ctx["triage_result"]["intent"] == "refund"
            assert ctx["order_id"] == "ORD888"

    def test_context_update(self):
        """测试上下文增量更新"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_004")
            s.set_context({"step": 1})
            session.add(s)
            session.commit()

        # 第二次更新
        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_004"
                )
            ).one()
            ctx = s.get_context()
            ctx["step"] = 2
            ctx["result"] = "approved"
            s.set_context(ctx)
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_004"
                )
            ).one()
            ctx = s.get_context()
            assert ctx["step"] == 2
            assert ctx["result"] == "approved"

    def test_context_corrupted_json(self):
        """context_json 损坏时 get_context 返回空字典"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_005")
            s.context_json = "这不是合法的 JSON{{{"
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_005"
                )
            ).one()
            ctx = s.get_context()
            assert ctx == {}

    def test_updated_at_is_set(self):
        """updated_at 在创建时自动赋值"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id="sess_006")
            session.add(s)
            session.commit()

        with DbSession(test_engine) as session:
            s = session.exec(
                select(InteractionSession).where(
                    InteractionSession.session_id == "sess_006"
                )
            ).one()
            assert isinstance(s.updated_at, datetime)
            assert s.updated_at is not None


# ---------- InternalTicket 测试 ----------
class TestInternalTicket:
    def _create_session(self, session_id: str):
        """辅助：创建一条测试会话"""
        with DbSession(test_engine) as session:
            s = InteractionSession(session_id=session_id)
            session.add(s)
            session.commit()

    def test_create_ticket_defaults(self):
        """创建工单，验证默认值"""
        self._create_session("sess_t1")
        with DbSession(test_engine) as session:
            t = InternalTicket(
                ticket_id="tkt_001",
                session_id="sess_t1",
                ticket_type="refund_approval",
            )
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_001"
                )
            ).one()
            assert t.status == "PENDING"
            assert t.get_details() == {}

    def test_ticket_status_lifecycle(self):
        """工单状态流转：PENDING -> APPROVED -> RESOLVED"""
        self._create_session("sess_t2")
        with DbSession(test_engine) as session:
            t = InternalTicket(
                ticket_id="tkt_002",
                session_id="sess_t2",
                ticket_type="refund_approval",
            )
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_002"
                )
            ).one()
            t.status = "APPROVED"
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_002"
                )
            ).one()
            assert t.status == "APPROVED"

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_002"
                )
            ).one()
            t.status = "RESOLVED"
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_002"
                )
            ).one()
            assert t.status == "RESOLVED"

    def test_ticket_details_serialization(self):
        """测试 get_details / set_details"""
        self._create_session("sess_t3")
        with DbSession(test_engine) as session:
            t = InternalTicket(
                ticket_id="tkt_003",
                session_id="sess_t3",
                ticket_type="refund_approval",
            )
            t.set_details({
                "amount": 500.00,
                "order_id": "ORD888",
                "reason": "商品损坏",
                "evidence_urls": ["https://img.example.com/evidence1.jpg"],
            })
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_003"
                )
            ).one()
            details = t.get_details()
            assert details["amount"] == 500.00
            assert details["order_id"] == "ORD888"
            assert len(details["evidence_urls"]) == 1

    def test_ticket_details_corrupted(self):
        """details_json 损坏时 get_details 返回空字典"""
        self._create_session("sess_t4")
        with DbSession(test_engine) as session:
            t = InternalTicket(
                ticket_id="tkt_004",
                session_id="sess_t4",
                ticket_type="human_escalation",
            )
            t.details_json = "{{{ 非法 JSON"
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_004"
                )
            ).one()
            assert t.get_details() == {}

    def test_query_pending_tickets(self):
        """查询所有待处理工单"""
        self._create_session("sess_t5")
        ticket_ids = []
        for i in range(3):
            tid = f"tkt_00{i+5}"
            ticket_ids.append(tid)
            with DbSession(test_engine) as session:
                t = InternalTicket(
                    ticket_id=tid,
                    session_id="sess_t5",
                    ticket_type="refund_approval",
                    status="APPROVED" if i == 0 else "PENDING",
                )
                session.add(t)
                session.commit()

        with DbSession(test_engine) as session:
            stmt = (
                select(InternalTicket)
                .where(InternalTicket.status == "PENDING")
                .order_by(InternalTicket.created_at)
            )
            pending = session.exec(stmt).all()
            assert len(pending) == 2
            for t in pending:
                assert t.status == "PENDING"

    def test_multiple_tickets_per_session(self):
        """一个会话可以关联多条工单"""
        self._create_session("sess_t6")
        for suffix in ["approval", "escalation"]:
            with DbSession(test_engine) as session:
                t = InternalTicket(
                    ticket_id=f"tkt_multi_{suffix}",
                    session_id="sess_t6",
                    ticket_type=suffix,
                )
                session.add(t)
                session.commit()

        with DbSession(test_engine) as session:
            stmt = select(InternalTicket).where(
                InternalTicket.session_id == "sess_t6"
            )
            tickets = session.exec(stmt).all()
            assert len(tickets) == 2
            types = {t.ticket_type for t in tickets}
            assert types == {"approval", "escalation"}

    def test_created_at_is_set(self):
        """created_at 在创建时自动赋值"""
        self._create_session("sess_t7")
        with DbSession(test_engine) as session:
            t = InternalTicket(
                ticket_id="tkt_010",
                session_id="sess_t7",
                ticket_type="test",
            )
            session.add(t)
            session.commit()

        with DbSession(test_engine) as session:
            t = session.exec(
                select(InternalTicket).where(
                    InternalTicket.ticket_id == "tkt_010"
                )
            ).one()
            assert isinstance(t.created_at, datetime)
            assert t.created_at is not None
