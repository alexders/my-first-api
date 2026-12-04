"""Agent 编排：流式 ReAct 循环 + 工具定义。"""
import json
import logging
from collections.abc import AsyncGenerator
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal
from ..llm import get_llm_client
from ..models import Message
from .embedding import embed_text
from .expenses import format_expense, query_expense

logger= logging.getLogger(__name__)
settings =get_settings()

TZ = ZoneInfo("Asia/Shanghai")

MAX_ROUNDS = 5

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": (
                "搜索历史对话原文。用户问'我之前说过什么''当初是怎么说的'"
                "这类回忆原话的问题时用。不要用来查金额、统计、日期。"
                "每次调用本工具都必须带 date_from 和 date_to。"
                "用户提到'昨天''今天''上周'时，按系统提示里的今天日期换算出对应日期范围。"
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
]

async def search_memory(
    query: str,
    conversation_id: int,
    exclude_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """检索历史，排除当前这条消息；可按日期范围过滤"""
    client = get_llm_client()
    vec = await embed_text(query,client)
    if not vec:
        return "检索失败：无法生成查询向量"
    db =SessionLocal()
    try:
        stmt=(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .where(Message.embedding.is_not(None))
        )
        if exclude_id is not  None:
            #排除当前这条消息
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
        stmt =stmt.order_by(Message.embedding.cosine_distance(vec)).limit(5)
        rows=list(db.scalars(stmt).all())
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
    conversation_id:int,
    date_from:str,
    date_to:str,
    category:str |None =None
) ->str:
    """按日期精确查询支出账目，失败返回错误信息。"""
    db = SessionLocal()
    try:
        rows = query_expense(
            db,
            conversation_id=conversation_id,
            date_from=date.fromisoformat(date_from),
            date_to=date.fromisoformat(date_to),
            category=category
        )
        return format_expense(rows)
    except Exception as exc:
        logger.exception("查询支出失败")
        return f"查询失败：{exc}"
    finally:
        db.close()


async def agent_stream(
    messages:list[dict],
    conversation_id:int,
    exclude_id:int | None = None,
    client:AsyncOpenAI |None =None,
    usage_holder:dict |None =None,
) ->AsyncGenerator[str | None]:
    """流式 ReAct：模型自己决定调工具还是直接回答。"""
    client = client or get_llm_client()

    for round_no in range(1,MAX_ROUNDS+1):
        tool_buf :dict[int,dict]={}
        got_content =False

        stream = await  client.chat.completions.create(
            model= settings.llm_model,
            messages =messages,
            tools=TOOLS,
            tool_choice= "auto",
            stream =True,
            stream_options= { "include_usage":True},
        )
        async  for chunk in stream:
            if chunk.usage and usage_holder is not None:
                usage_holder['usage'] =chunk.usage
            if not chunk.choices:
                continue
            delta =chunk.choices[0].delta

            if delta.content:
                got_content =True
                yield  delta.content

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    buf = tool_buf.setdefault(
                        tc.index,{"id": "", "name": "", "arguments": ""}
                    )
                    if tc.id:
                        buf["id"] = tc.id
                    if tc.function and tc.function.name:
                        buf["name"] =tc.function.name
                    if tc.function and tc.function.arguments:
                        buf["arguments"] += tc.function.arguments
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
            name  =buf["name"]

            try:
                args = json.loads(buf["arguments"] or "{}")

            except json.JSONDecodeError:
                result = "参数解析失败，请按 schema 重新生成"
                args ={}
            else:
                if name == "search_memory":
                    result = await search_memory(
                        query=args.get("query",""),
                        conversation_id=conversation_id,
                        exclude_id=exclude_id,
                        date_from=args.get("date_from"),
                        date_to=args.get("date_to"),
                    )
                elif name == "query_expenses":
                    result = await query_expense_tool(
                        conversation_id=conversation_id,
                        date_from=args.get("date_from",""),
                        date_to=args.get("date_to",""),
                        category=args.get("category"),
                    )
                else:
                    result = f"未知工具：{name}"

            logger.info("[第%d轮] %s(%s) → %s", round_no, name, args, result[:50])
            messages.append(
                {
                    "role": "tool",
                    "name": name,
                    "content": result,
                    "tool_call_id": buf["id"]
                }
            )
    logger.warning("超过最大轮数 %d", MAX_ROUNDS)

