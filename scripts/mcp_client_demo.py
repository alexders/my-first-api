"""用 MCP 客户端连接本地 server，列出工具并调用一次。"""
import asyncio

from mcp import ClientSession ,StdioServerParameters
from mcp.client.stdio import stdio_client






async def main():
    """连接本地 server，列出工具并调用一次。"""
    params=StdioServerParameters(
        command="uv",
        args=["run", "python", "scripts/mcp_server.py"]
    )
    async with  stdio_client(params) as (read ,write):
        async with ClientSession(read , write) as session:
             await  session.initialize()
             # 1. 客户端自动发现有哪些工具
             tools = await session.list_tools()
             print("=== 发现的工具 ===")
             for t in tools.tools:
                 print(f"- {t.name}: {t.description}")
             print("\n=== 调用工具 ===")
             result = await session.call_tool(
                 "search_conversation_memory",
                 {"query": "昨天 午饭 花费", "conversation_id": 3},
             )
             for item in result.content:
                 print(item.text)





if __name__ == "__main__":
    asyncio.run(main())