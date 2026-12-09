"""LangGraph interrupt 最小示例：执行前人工确认。"""

import asyncio
import sys
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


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


def build_graph():
    builder = StateGraph(State)
    builder.add_node("propose", propose)
    builder.add_node("confirm", confirm)
    builder.add_edge(START, "propose")
    builder.add_edge("propose", "confirm")
    builder.add_edge("confirm", END)
    return builder.compile(checkpointer=MemorySaver())


async def main():
    graph = build_graph()
    config = {"configurable": {"thread_id": "approve_1"}}
    print("=== 第一次执行 ===")
    result = await graph.ainvoke({"messages": [], "amount": 100}, config=config)
    print("中断信息:", result.get("__interrupt__"))
    snapshot = await graph.aget_state(config=config)
    print("下一个要执行的节点:", snapshot.next)
    # ── 模拟用户点确认 ──
    answer = sys.argv[1] if len(sys.argv) > 1 else "yes"
    print(f"\n=== 用户选择: {answer} ===")
    result2 = await graph.ainvoke(Command(resume=answer), config)
    print("\n=== 最终消息 ===")
    for m in result2["messages"]:
        print(f"[{m.type}] {m.content}")


if __name__ == "__main__":
    asyncio.run(main())
