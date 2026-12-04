"""LangGraph + MCP：Agent 通过协议调用独立的 MCP server。"""
import asyncio
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import  ToolNode,tools_condition

from my_first_api.config import get_settings


if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
settings = get_settings()


async def main():
# ① 连接 MCP server，自动发现工具
    mcp_client = MultiServerMCPClient(
        {
            "memory": {
                "command": "uv",
                "args": ["run", "python", "scripts/mcp_server.py"],
                "transport": "stdio",
            }
        }
    )
    tools = await mcp_client.get_tools()
    print("MCP 工具:", [t.name for t in tools])
    llm = ChatOpenAI(
        model_name=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    ).bind_tools(tools)
    async def call_model(state: MessagesState) -> dict:
        return {"messages": [await llm.ainvoke(state["messages"])]}

# ② 构建 LangGraph
    builder = StateGraph(MessagesState)
    builder.add_node("agent", call_model)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "mcp_1"}, "recursion_limit": 10}
    result = await graph.ainvoke(
            {
                "messages": [
                    {
                        "role": "system",
                        "content": "你是记账助手。查历史请用 search_conversation_memory 工具，会话 id 用 3。",
                    },
                    {"role": "user", "content": "我昨天中午吃饭花了多少钱"},
                ]
            },
            config,
        )


    print("\n=== 执行轨迹 ===")
    for m in result["messages"]:
        print(f"[{m.type}] {m.content}")
        if getattr(m, "tool_calls", None):
            print(f"   → 工具调用: {[tc['name'] for tc in m.tool_calls]}")

if __name__ == "__main__":
    asyncio.run(main())

