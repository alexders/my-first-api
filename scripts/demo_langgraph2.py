"""LangGraph 第 2 步：Agent 循环（工具 + 条件边）。"""
import asyncio
import json
from datetime import datetime
from typing import Annotated, TypedDict
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from my_first_api.config import get_settings
from my_first_api.llm import get_llm_client
from my_first_api.services.agent import TOOLS, search_memory

settings = get_settings()

class State(TypedDict):
    """状态类型定义"""
    messages: Annotated[list, add_messages]
    conversation_id: int
    exclude_id: int | None

def to_openai(messages: list) ->list[dict]:
    """LangChain 消息 → OpenAI dict（含工具调用与工具结果）。"""
    role_map = {"human": "user", "ai": "assistant", "tool": "tool"}
    result = []
    for m in messages:
        item = {"role": role_map.get(m.type, m.type), "content": m.content}
        if getattr(m, "tool_calls", None):
            item["tool_calls"] = [
                {
                    "id": tc["id"],
                    "type":"function",
                    "function": {
                        "name": tc["name"],
                        "arguments": json.dumps(tc["args"], ensure_ascii=False)
                    }
                }
                for tc in m.tool_calls
            ]
        if m.type == "tool":
            item["tool_call_id"] = m.tool_call_id
        result.append(item)
    return result

async def call_model(state: State) -> dict:
    """节点 1：流式调模型，边生成边推给外层，最后返回完整消息。"""
    client = get_llm_client()
    writer = get_stream_writer()

    stream = await client.chat.completions.create(
        model=settings.llm_model,
        messages=to_openai(state["messages"]),
        tools=TOOLS,
        tool_choice="auto",
        stream=True,
    )

    content = ""
    tool_buf: dict[int, dict] = {}

    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            content += delta.content
            writer(delta.content)          # 流式推给外层；ainvoke 时是空操作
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

    tool_calls = [
        {
            "name": b["name"],
            "args": json.loads(b["arguments"] or "{}"),
            "id": b["id"],
            "type": "tool_call",
        }
        for b in tool_buf.values()
    ]
    return {"messages": [AIMessage(content=content, tool_calls=tool_calls)]}

async def call_tool(state: State) -> dict:
    last = state['messages'][-1]
    out = []
    for tc in last.tool_calls:
        args = dict( tc["args"] )
        print(f"调用工具 {tc['name']}，参数：{args}")
        if tc["name"] == "search_memory":
            result  = await search_memory(
                query=args.get("query", ""),
                conversation_id=state["conversation_id"],
                exclude_id=state["exclude_id"],
                date_from=args.get("date_from"),
                date_to=args.get("date_to"),
            )
        else:
            result = f"未知工具：{tc['name']}"
        out.append(ToolMessage(
            content=result,
            tool_call_id=tc["id"],
        ))
    return {"messages": out}

def should_continue(state: State) -> bool:
    """条件边：如果最后一条消息是工具调用，则继续循环。"""
    last = state['messages'][-1]
    if getattr(last, "tool_calls", None):
        return "tools"
    return END

def build_graph() -> StateGraph:
    """构建状态图"""
    builder  = StateGraph(State)
    builder.add_node("agent",call_model)
    builder.add_node("tools",call_tool)
    builder.add_edge(START,"agent")
    builder.add_conditional_edges(
        "agent",
        should_continue,
        {"tools": "tools", END: END}
    )
    builder.add_edge("tools", "agent")  # 执行完工具回到模型
    return builder.compile(checkpointer=MemorySaver() )

TZ = ZoneInfo("Asia/Shanghai")
WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

async def main():
        now = datetime.now(TZ)
        system = (
            f"你是一个简洁的中文助手，回答控制在 100 字以内。"
            f"\n今天是 {now:%Y-%m-%d} {WEEKDAYS[now.weekday()]}。"
            "\n涉及消费、金额、日期的问题必须先用 search_memory 查。"
            "\n如果 search_memory 返回「没有找到」，最多换一次关键词重试，"
            "仍无结果就直接告诉用户没查到。"
        )

        graph = build_graph()
        config = {
            "configurable": {"thread_id": "conv_3"},  # ← 会话标识
            "recursion_limit": 10,
        }

        # 第 1 轮
        r1 = await graph.ainvoke(
            {
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": "我昨天中午吃饭花了多少钱"},
                ],
                "conversation_id": 3,
                "exclude_id": None,
            },
            config,
        )
        print("第 1 轮条数:", len(r1["messages"]))

        # 第 2 轮：只传新消息，不传历史
        r2 = await graph.ainvoke(
            {"messages": [{"role": "user", "content": "那今天中午呢"}]},
            config,
        )
        print("第 2 轮条数:", len(r2["messages"]))
        print("=" * 40)
        for m in r2["messages"]:
            print(f"[{m.type}] {m.content}")


        print(">>> 流式输出开始")
        async for piece in graph.astream(
            {"messages": [{"role": "user", "content": "那今天晚上呢"}]},
            config,
            stream_mode="custom",
        ):
            print(piece, end="", flush=True)
        print()



if __name__ == "__main__":
    asyncio.run(main())