"""LangGraph interrupt 跨进程示例：PostgresSaver + 人工确认。"""

import asyncio
import sys
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from my_first_api.config import get_settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

settings = get_settings()

THREAD_ID = "approve_pg"


class State(TypedDict):
    messages: Annotated[list, add_messages]
    amount: int


def propose(state: State) -> dict:
    """AI 提议：我要记这笔账。"""
    return {"messages": [AIMessage(content=f"准备记录支出 {state['amount']} 元")]}


def confirm(state: State) -> dict:
    """暂停，等人确认。"""
    print(">>> 进入 confirm 节点（每次恢复都会重进）")
    decision = interrupt(
        {
            "question": f"是否确认记录支出 {state['amount']} 元？",
            "options": ["yes", "no"],
        }
    )
    print(f">>> 收到用户决定：{decision}")
    if decision == "yes":
        return {
            "messages": [
                AIMessage(content=f"已确认记录支出 {format(state['amount'], '.2f')} 元")
            ]
        }
    else:
        return {
            "messages": [
                AIMessage(content=f"已取消记录支出 {format(state['amount'], '.2f')} 元")
            ]
        }


def build_graph(checkpointer):
    builder = StateGraph(State)
    builder.add_node("propose", propose)
    builder.add_node("confirm", confirm)
    builder.add_edge(START, "propose")
    builder.add_edge("propose", "confirm")
    builder.add_edge("confirm", END)
    return builder.compile(checkpointer=checkpointer)


async def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "start"
    conn_str = settings.database_url.replace("+psycopg", "")

    async with AsyncPostgresSaver.from_conn_string(conn_str) as saver:
        await saver.setup()
        graph = build_graph(saver)
        config = {"configurable": {"thread_id": THREAD_ID}}
        snapshot = await graph.aget_state(config)

        if action == "start":
            result = await graph.ainvoke({"messages": [], "amount": 100}, config)
            print("已暂停，下一步执行的节点:", (await graph.aget_state(config)).next)
            print("现在可以关掉这个进程，另开终端运行 resume")
        elif action == "resume":
            if not snapshot.next:
                print("没有待恢复的审批，请先运行 start")
                return
            answer = sys.argv[2] if len(sys.argv) > 2 else "yes"
            result = await graph.ainvoke(Command(resume=answer), config)
            print("\n=== 最终消息 ===")
            for m in result["messages"]:
                print(f"[{m.type}] {m.content}")

        elif action == "show":
            print("下一个节点:", snapshot.next)
            for m in snapshot.values.get("messages", []):
                print(f"[{m.type}] {m.content}")


if __name__ == "__main__":
    asyncio.run(main())
