"""集成测试：用户提问后，代码应当做出的决策。"""

import asyncio
import json
from datetime import date
from decimal import Decimal

from fakes import FakeClient, error_reply, intent_reply, text_reply, tool_call
from sqlalchemy import select

import my_first_api.services.chat as chat_module
from my_first_api.config import get_settings
from my_first_api.models import (
    Conversation,
    Expense,
    Ledger,
    RequestLog,
    SemanticCache,
    User,
)
from my_first_api.services.chat import event_stream

settings = get_settings()


async def _drain(agen) -> list[str]:
    return [piece async for piece in agen]
def _sse_text(chunks: list[str]) -> str:
    """把 SSE 原始帧还原成纯文本：data 是 JSON 字符串，error 帧是纯文本。"""
    parts = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if not line.startswith("data: "):
                continue
            data = line[len("data: ") :]
            if data == "[DONE]":
                continue
            try:
                parts.append(json.loads(data))
            except json.JSONDecodeError:
                parts.append(data)
    return "".join(parts)

def _new_conversation(session_factory) -> tuple[int, int]:
    """建用户 + 账本 + 会话，返回 (conversation_id, ledger_id)。"""
    db = session_factory()
    try:
        user = User(username="tester", password_hash="x")
        db.add(user)
        db.commit()
        db.refresh(user)

        ledger = Ledger(user_id=user.id, name="测试账本")
        db.add(ledger)
        db.commit()
        db.refresh(ledger)

        conversation = Conversation(
            title="测试会话",
            user_id=user.id,
            ledger_id=ledger.id,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation.id, ledger.id
    finally:
        db.close()



def test_chat_uses_router_model_and_writes_cache(session_factory, monkeypatch):
    # SQLite 不支持向量运算符，这里直接声明"缓存未命中"
    monkeypatch.setattr(chat_module, chat_module.find_cached_answer.__name__, lambda *a, **k: None)

    conversation_id, ledger_id = _new_conversation(session_factory)
    client = FakeClient([intent_reply("chat"), text_reply("你好呀，有什么可以帮你？")])

    chunks = asyncio.run(
        _drain(
            event_stream(
                conversation_id,
                ledger_id,
                "你好",
                client,
                session_factory=session_factory,
            )
        )
    )

    # 回答完整吐了出来
    assert _sse_text(chunks) == "你好呀，有什么可以帮你？"

    chats = [c for c in client.calls if c["type"] == "chat"]
    assert len(chats) == 2
    # 第一次是意图分类，走 JSON 模式
    assert chats[0]["response_format"] == {"type": "json_object"}
    # 第二次是闲聊回答：便宜模型 + 不带工具
    assert chats[1]["model"] == settings.router_model
    assert "tools" not in chats[1]

    db = session_factory()
    try:
        rows = list(db.scalars(select(SemanticCache)).all())
        assert len(rows) == 1
        assert rows[0].query == "你好"
        assert rows[0].answer == "你好呀，有什么可以帮你？"
    finally:
        db.close()

def _add_cache(session_factory,conversation_id:int) ->None:
    """预置一条缓存，用来验证写操作会把它清掉。"""
    db = session_factory()
    try:
        db.add(
            SemanticCache(
                conversation_id=conversation_id,
                query="你好",
                query_embedding=[0.01] * 1024,
                answer="你好呀",
            )
        )
        db.commit()
    finally:
        db.close()

def test_write_clears_cache(session_factory):
    conversation_id, ledger_id = _new_conversation(session_factory)
    _add_cache(session_factory,conversation_id)

    payload = {
        "spent_at": "2026-12-08",
        "amount": 32,
        "category": "餐饮",
    }
    client = FakeClient(
        [
            intent_reply("write"),
            tool_call("add_expense", payload),
            text_reply("已记录：2026-12-08 餐饮 32 元（午饭）"),
        ]
    )

    chunks = asyncio.run(
            _drain(
                event_stream(
                    conversation_id,
                    ledger_id,
                    "昨天午饭花了32块",
                    client,
                    session_factory=session_factory,
                )
            )
        )
    assert _sse_text(chunks) == "已记录：2026-12-08 餐饮 32 元（午饭）"
    chats = [c for c in client.calls if c["type"] == "chat"]
    assert len(chats) == 3
    assert chats[1]["model"] == settings.llm_model
    assert "tools" in chats[1]

    db = session_factory()
    try:
        expenses = list(db.scalars(select(Expense)).all())
        assert len(expenses) == 1
        assert expenses[0].amount == Decimal("32.00")
        assert expenses[0].category == "餐饮"
        assert expenses[0].spent_at == date(2026, 12, 8)
        # 写操作发生后，这条会话的缓存必须空了
        assert list(db.scalars(select(SemanticCache)).all()) == []
    finally:
        db.close()

def test_write_is_idempotent(session_factory):
    conversation_id, ledger_id = _new_conversation(session_factory)
    payload = {
        "spent_at": "2026-12-08",
        "amount": 32,
        "category": "餐饮",
        "note": "午饭",
    }

    clients = []
    for _ in range(2):
        client = FakeClient(
            [
                intent_reply("write"),
                tool_call("add_expense", payload),
                text_reply("已记录"),
            ]
        )
        clients.append(client)
        asyncio.run(
            _drain(
                event_stream(
                    conversation_id,
                    ledger_id,
                    "昨天午饭花了32块",
                    client,
                    session_factory=session_factory,
                )
            )
        )

    # 第二次的工具结果明确告诉模型"已经记过"
    second_chats = [c for c in clients[1].calls if c["type"] == "chat"]
    tool_msgs = [m for m in second_chats[2]["messages"] if m.get("role") == "tool"]
    assert "已经记过" in tool_msgs[0]["content"]

    db = session_factory()
    try:
        assert len(list(db.scalars(select(Expense)).all())) == 1
    finally:
        db.close()

def _add_expense(session_factory, conversation_id: int, ledger_id: int) -> None:
    db = session_factory()
    try:
        db.add(
            Expense(
                conversation_id=conversation_id,
                ledger_id=ledger_id,
                amount=Decimal("32.00"),
                category="餐饮",
                spent_at=date(2026, 12, 8),
            )
        )
        db.commit()
    finally:
        db.close()

def test_report_loads_skill_and_queries_data(session_factory):
    conversation_id, ledger_id = _new_conversation(session_factory)
    _add_expense(session_factory, conversation_id, ledger_id)

    client = FakeClient(
        [
            intent_reply("query"),
            tool_call("read_skill", {"name": "monthly-expense-report"}),
            tool_call(
                "query_expenses",
                {"date_from": "2026-12-01", "date_to": "2026-12-31"},
            ),
            text_reply("本月总支出 32.00 元，餐饮占 100%。"),
        ]
    )

    chunks = asyncio.run(
        _drain(
            event_stream(
                conversation_id,
                ledger_id,
                "帮我生成这个月的消费报告",
                client,
                session_factory=session_factory,
            )
        )
    )

    assert _sse_text(chunks) == "本月总支出 32.00 元，餐饮占 100%。"

    chats = [c for c in client.calls if c["type"] == "chat"]
    assert len(chats) == 4  # 分类 → 读技能 → 查账 → 出报告
    assert chats[1]["model"] == settings.llm_model
    assert "tools" in chats[1]

    # 第二步：技能正文回灌了，模型才能按步骤执行
    skill_msgs = [
        m
        for m in chats[2]["messages"]
        if m.get("role") == "tool" and m.get("name") == "read_skill"
    ]
    assert len(skill_msgs) == 1
    assert "月度" in skill_msgs[0]["content"]

    # 第三步：查到的真实账目也回灌了
    expense_msgs = [
        m
        for m in chats[3]["messages"]
        if m.get("role") == "tool" and m.get("name") == "query_expenses"
    ]
    assert len(expense_msgs) == 1
    assert "32.00" in expense_msgs[0]["content"]

    # 报告属于业务请求，同样不能写缓存
    db = session_factory()
    try:
        assert list(db.scalars(select(SemanticCache)).all()) == []
    finally:
        db.close()


def test_query_uses_business_model_and_tools(session_factory):
    conversation_id, ledger_id = _new_conversation(session_factory)
    _add_expense(session_factory, conversation_id, ledger_id)

    client = FakeClient(
        [
            intent_reply("query"),
            tool_call(
                "query_expenses",
                {"date_from": "2026-12-08", "date_to": "2026-12-08"},
            ),
            text_reply("昨天餐饮合计 32.00 元"),
        ]
    )

    chunks = asyncio.run(
        _drain(
            event_stream(
                conversation_id,
                ledger_id,
                "昨天吃饭花了多少钱",
                client,
                session_factory=session_factory,
            )
        )
    )

    assert _sse_text(chunks) == "昨天餐饮合计 32.00 元"

    chats = [c for c in client.calls if c["type"] == "chat"]
    assert len(chats) == 3  # 分类 → 调工具 → 生成回答
    assert chats[0]["response_format"] == {"type": "json_object"}
    assert chats[1]["model"] == settings.llm_model
    assert "tools" in chats[1]

    # 工具结果真的回灌进第二轮，模型不是凭空编的
    tool_msgs = [m for m in chats[2]["messages"] if m.get("role") == "tool"]
    assert len(tool_msgs) == 1
    assert "32.00" in tool_msgs[0]["content"]
    assert "合计" in tool_msgs[0]["content"]

    db = session_factory()
    try:
        # 业务回答绝不写缓存
        assert list(db.scalars(select(SemanticCache)).all()) == []
        # 成本统计依赖的 tool_names 要记下来
        tool_logs = [
            log
            for log in db.scalars(select(RequestLog)).all()
            if log.call_type == "llm_tool"
        ]
        assert len(tool_logs) == 1
        assert tool_logs[0].tool_names == "query_expenses"
    finally:
        db.close()


def test_llm_failure_is_logged_as_error(session_factory):
    conversation_id, ledger_id = _new_conversation(session_factory)
    client = FakeClient([intent_reply("query"), error_reply()])

    chunks = asyncio.run(
        _drain(
            event_stream(
                conversation_id,
                ledger_id,
                "昨天花了多少钱",
                client,
                session_factory=session_factory,
            )
        )
    )

    assert "event: error" in "".join(chunks)

    db = session_factory()
    try:
        errors = [
            log
            for log in db.scalars(select(RequestLog)).all()
            if log.call_type == "error"
        ]
        assert len(errors) == 1
        assert errors[0].request_id
    finally:
        db.close()