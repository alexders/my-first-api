"""Agent 编排：流式 ReAct 循环 + 工具定义。"""
import json
import logging
from collections.abc import AsyncGenerator

from openai import AsyncOpenAI
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal
from ..llm import get_llm_client
from ..models import Message
from .embedding import embed_text

logger= logging.getLogger(__name__)
settings =get_settings()

MAX_ROUNDS = 5

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": "搜索历史对话。用户问过去说过的话、消费金额、日期时用。闲聊不要用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词，例如 '昨天 午饭 花费'",
                    }
                },
                "required": ["query"],
            },
        },
    }
]

async def search_memory(query:str,conversation_id:int,exclude_id:int | None) ->str:
    """检索历史，排除当前这条消息"""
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
        stmt =stmt.order_by(Message.embedding.cosine_distance(vec)).limit(5)
        rows=list(db.scalars(stmt).all())
    except Exception as exc:
        logger.exception("检索历史失败")
        return f"检索失败：{exc}"
    finally:
        db.close()
    if not rows:
        return "没有找到相关记录"
    return "\n".join(f"- {m.content}" for m in rows)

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

