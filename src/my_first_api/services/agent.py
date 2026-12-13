"""Agent 编排：流式 ReAct 循环 + 工具定义。"""

import json
import logging
from collections.abc import AsyncGenerator, Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from time import perf_counter
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..llm import get_llm_client
from ..models import Expense, Message
from .embedding import embed_text
from .expenses import format_expense, query_expense
from .skills import read_skill

logger = logging.getLogger(__name__)
settings = get_settings()

TZ = ZoneInfo("Asia/Shanghai")

MAX_ROUNDS = 5

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": (
                "搜索历史对话原文。只用于用户明确询问'我之前说过什么'"
                "'当初是怎么说的'这类回忆原话的问题。"
                "不要用于查金额、统计、安排日程、做计划、给建议或闲聊。"
                "即使用户提到日期，只要不是在回忆过去说过的话，也不要调用。"
                "每次调用都必须带 date_from 和 date_to，"
                "按系统提示里的今天日期换算成具体日期。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词，例如 '昨天 午饭 花费'",
                    },
                    "date_from": {
                        "type": "string",
                        "description": "起始日期 YYYY-MM-DD，含当天。问题涉及时间时必须填，重复检索也要带",
                    },
                    "date_to": {
                        "type": "string",
                        "description": "结束日期 YYYY-MM-DD，含当天。问题涉及时间时必须填，重复检索也要带",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_expenses",
            "description": (
                "按日期范围精确查询支出账目。用户问某天或某段时间花了多少钱、"
                "某类消费多少、合计多少时，必须用这个工具，不要用 search_memory。"
                "用户说'昨天'要按系统提示的今天日期换算成具体日期。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "date_from": {
                        "type": "string",
                        "description": "起始日期 YYYY-MM-DD，含当天",
                    },
                    "date_to": {
                        "type": "string",
                        "description": "结束日期 YYYY-MM-DD，含当天",
                    },
                    "category": {
                        "type": "string",
                        "description": "可选类别，如 餐饮、交通。不确定就不填",
                    },
                },
                "required": ["date_from", "date_to"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_expense",
            "description": (
                "记录一笔支出。用户说花了多少钱、要记账、补记某笔开销时用。"
                "用户说'昨天'要按系统提示的今天日期换算成 spent_at。"
                "用户没说类别时，根据描述推断：吃饭=餐饮，打车=交通，买东西=购物。"
                "只有当用户在当前这条消息里明确表达要记账时才调用。"
                "用户只是打招呼、闲聊、提问，或者历史消息里出现过账目时，绝对不要调用本工具"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "spent_at": {
                        "type": "string",
                        "description": "消费日期 YYYY-MM-DD",
                    },
                    "amount": {
                        "type": "number",
                        "description": "金额，单位元",
                    },
                    "category": {
                        "type": "string",
                        "description": "类别，如 餐饮、交通、购物",
                    },
                    "note": {
                        "type": "string",
                        "description": "备注，如 午饭、打车，可选",
                    },
                },
                "required": ["spent_at", "amount", "category"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill",
            "description": (
                "读取指定技能的完整操作说明。"
                "只在用户明确要求月度报告、汇总、趋势对比等技能场景时调用；"
                "单笔查询、记账、闲聊不要调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "技能名，例如 monthly-expense-report",
                    }
                },
                "required": ["name"],
            },
        },
    },
]


async def search_memory(
    query: str,
    conversation_id: int,
    exclude_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> str:
    """检索历史，排除当前这条消息；可按日期范围过滤"""
    client = get_llm_client()
    vec = await embed_text(query, client)
    if not vec:
        return "检索失败：无法生成查询向量"
    db = session_factory()
    try:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .where(Message.embedding.is_not(None))
        )
        if exclude_id is not None:
            # 排除当前这条消息
            stmt = stmt.where(Message.id != exclude_id)
        # 按日期过滤：date_from 当天 0 点起，date_to 次日 0 点前
        try:
            if date_from:
                start = datetime.combine(
                    date.fromisoformat(date_from), time.min
                ).replace(tzinfo=TZ)
                stmt = stmt.where(Message.created_at >= start)
            if date_to:
                end = datetime.combine(
                    date.fromisoformat(date_to) + timedelta(days=1), time.min
                ).replace(tzinfo=TZ)
                stmt = stmt.where(Message.created_at < end)
        except ValueError:
            return f"日期格式不对：{date_from} / {date_to}，请用 YYYY-MM-DD"
        stmt = stmt.order_by(Message.embedding.cosine_distance(vec)).limit(5)
        rows = list(db.scalars(stmt).all())
    except Exception as exc:
        logger.exception("检索历史失败")
        return f"检索失败：{exc}"
    finally:
        db.close()
    if not rows:
        return "没有找到相关记录（该会话内全部相关消息已检索完毕，不是关键词问题）"
    # 把时间一起带回去，模型才能判断这条是不是用户问的那天
    # 数据库连接默认时区是 UTC，转成北京时间再给模型，否则显示会差 8 小时
    return "\n".join(
        f"- [{m.created_at.astimezone(TZ):%Y-%m-%d %H:%M}] {m.content}" for m in rows
    )


async def query_expense_tool(
    ledger_id: int,
    date_from: str,
    date_to: str,
    category: str | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> str:
    """按日期精确查询支出账目，失败返回错误信息。"""
    db = session_factory()
    try:
        rows = query_expense(
            db,
            ledger_id=ledger_id,
            date_from=date.fromisoformat(date_from),
            date_to=date.fromisoformat(date_to),
            category=category,
        )
        return format_expense(rows)
    except Exception as exc:
        logger.exception("查询支出失败")
        return f"查询失败：{exc}"
    finally:
        db.close()


async def add_expense_tool(
    conversation_id: int,
    ledger_id: int,
    spent_at: str,
    amount: float,
    category: str,
    note: str | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> str:
    """写入一条支出记录，失败返回错误信息。"""
    db = session_factory()
    try:
        value = Decimal(str(amount))  # 用 str 中转，避免 float 精度误差

        if value <= 0:
            return "金额必须大于 0"
        day = date.fromisoformat(spent_at)

        #   判重按账本：同一账本内跨会话也不允许重复记账
        existing = db.scalars(
            select(Expense)
            .where(Expense.ledger_id == ledger_id)
            .where(Expense.spent_at == day)
            .where(Expense.amount == value)
            .where(Expense.category == category)
        ).first()
        if existing:
            return (
                f"这笔已经记过了，未重复添加：{existing.spent_at} "
                f"{existing.category} {existing.amount} 元"
            )

        expense = Expense(
            conversation_id=conversation_id,
            ledger_id=ledger_id,
            amount=value,
            category=category,
            spent_at=day,
            note=note,
        )
        db.add(expense)
        db.commit()
        db.refresh(expense)
        suffix = f"（{expense.note}）" if expense.note else ""
        return (
            f"已记录：{expense.spent_at} {expense.category} {expense.amount} 元{suffix}"
        )
    except (ValueError, InvalidOperation):
        return f"参数格式不对：日期 {spent_at} 应为 YYYY-MM-DD，金额 {amount} 应为数字"
    except Exception:
        logger.exception("写入支出失败")
        db.rollback()
        return "数据库暂时不可用，请直接告知用户稍后再试，不要重试"
    finally:
        db.close()


async def agent_stream(
    messages: list[dict],
    conversation_id: int,
    ledger_id: int,
    exclude_id: int | None = None,
    client: AsyncOpenAI | None = None,
    usage_holder: dict | None = None,
    request_id: str | None = None,
    call_logs: list[dict] | None = None,
    model: str | None = None,
    use_tools: bool = True,
    session_factory: Callable[[], Session] = SessionLocal,
) -> AsyncGenerator[str | None]:
    """流式 ReAct：模型自己决定调工具还是直接回答。"""
    client = client or get_llm_client()
    call_model = model or settings.llm_model
    for round_no in range(1, MAX_ROUNDS + 1):
        tool_buf: dict[int, dict] = {}
        round_started = perf_counter()
        round_first_token_at: float | None = None
        round_usage = None
        got_content = False
        if use_tools:
            stream = await client.chat.completions.create(
                model=call_model,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                stream=True,
                stream_options={"include_usage": True},
            )
        else:
            stream = await client.chat.completions.create(
                model=call_model,
                messages=messages,
                stream=True,
                stream_options={"include_usage": True},
            )
        async for chunk in stream:
            if chunk.usage:
                round_usage = chunk.usage
                if usage_holder is not None:
                    usage_holder["usage"] = chunk.usage
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta

            if delta.content:
                got_content = True
                if round_first_token_at is None:
                    round_first_token_at = perf_counter()
                yield delta.content

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    buf = tool_buf.setdefault(
                        tc.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if tc.id:
                        buf["id"] = tc.id
                    if tc.function and tc.function.name:
                        buf["name"] = tc.function.name
                    if tc.function and tc.function.arguments:
                        buf["arguments"] += tc.function.arguments
        if call_logs is not None:
            details = getattr(round_usage, "prompt_tokens_details", None)
            cached = getattr(details, "cached_tokens", 0) or 0
            call_logs.append(
                {
                    "request_id": request_id,
                    "conversation_id": conversation_id,
                    "round_no": round_no,
                    "call_type": "llm_tool" if tool_buf else "llm_answer",
                    "tool_names": ",".join(
                        sorted({b["name"] for b in tool_buf.values() if b["name"]})
                    )
                    or None,
                    "prompt_token": getattr(round_usage, "prompt_tokens", 0) or 0,
                    "completion_token": getattr(round_usage, "completion_tokens", 0)
                    or 0,
                    "cached_token": cached,
                    "ttft_ms": int((round_first_token_at - round_started) * 1000)
                    if round_first_token_at
                    else None,
                    "total_ms": int((perf_counter() - round_started) * 1000),
                    "model": call_model,
                }
            )

        if got_content:
            return
        if not tool_buf:
            return
        # assistant 的工具调用消息必须补回历史，否则下一轮会报错
        messages.append(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": buf["id"],
                        "type": "function",
                        "function": {
                            "name": buf["name"],
                            "arguments": buf["arguments"] or "{}",
                        },
                    }
                    for buf in tool_buf.values()
                ],
            }
        )
        for buf in tool_buf.values():
            name = buf["name"]

            try:
                args = json.loads(buf["arguments"] or "{}")

            except json.JSONDecodeError:
                result = "参数解析失败，请按 schema 重新生成"
                args = {}
            else:
                if name == "search_memory":
                    result = await search_memory(
                        query=args.get("query", ""),
                        conversation_id=conversation_id,
                        exclude_id=exclude_id,
                        date_from=args.get("date_from"),
                        date_to=args.get("date_to"),
                        session_factory=session_factory,
                    )
                elif name == "query_expenses":
                    result = await query_expense_tool(
                        ledger_id=ledger_id,
                        date_from=args.get("date_from", ""),
                        date_to=args.get("date_to", ""),
                        category=args.get("category"),
                        session_factory=session_factory,
                    )
                elif name == "add_expense":
                    result = await add_expense_tool(
                        conversation_id=conversation_id,
                        ledger_id=ledger_id,
                        spent_at=args.get("spent_at", ""),
                        amount=args.get("amount", 0),
                        category=args.get("category", ""),
                        note=args.get("note"),
                        session_factory=session_factory,
                    )
                elif name == "read_skill":
                    result = read_skill(args.get("name", ""))
                else:
                    result = f"未知工具：{name}"
            if name == "read_skill":
                logger.info(
                    "[第%d轮] read_skill(%s) → 已加载技能", round_no, args.get("name")
                )
            else:
                logger.info("[第%d轮] %s(%s) → %s", round_no, name, args, result[:50])
            messages.append(
                {
                    "role": "tool",
                    "name": name,
                    "content": result,
                    "tool_call_id": buf["id"],
                }
            )
    logger.warning("超过最大轮数 %d", MAX_ROUNDS)
