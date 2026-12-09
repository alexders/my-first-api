"""LangGraph 第 1 步：最小对话图（无工具、无循环）。"""

import asyncio
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from my_first_api.config import get_settings
from my_first_api.llm import get_llm_client

settings = get_settings()


class State(TypedDict):
    """状态类型定义。"""

    messages: Annotated[list, add_messages]


def to_openai(messages: list) -> list[dict]:
    """LangChain 消息对象 → OpenAI dict。"""
    # HumanMessage("你好")  →  {"role": "user", "content": "你好"}
    # AIMessage("在的")      →  {"role": "assistant", "content": "在的"}
    role_map = {"human": "user", "ai": "assistant"}
    return [
        {"role": role_map.get(m.type, m.type), "content": m.content} for m in messages
    ]


async def call_model(state: State) -> dict:
    client = get_llm_client()
    response = await client.chat.completions.create(
        model=settings.llm_model, messages=to_openai(state["messages"])
    )
    return {
        "messages": [
            {"role": "assistant", "content": response.choices[0].message.content}
        ]
    }


def build_graph():
    """构建对话图。"""
    builder = StateGraph(State)
    builder.add_node("agent", call_model)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    return builder.compile()


async def main():
    """主函数"""
    graph = build_graph()
    result = await graph.ainvoke(
        {"messages": [{"role": "user", "content": "你好，用一句话介绍你自己"}]}
    )
    for m in result["messages"]:
        print(f"[{m.type}] {m.content}")


if __name__ == "__main__":
    asyncio.run(main())
