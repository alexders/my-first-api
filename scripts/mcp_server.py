"""MCP server：把 search_memory 暴露成标准工具。"""

from mcp.server.fastmcp import FastMCP

from my_first_api.services.agent import search_memory

mcp = FastMCP("my-memory")


@mcp.tool()
async def search_conversation_memory(
    query: str,
    conversation_id: int = 1,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """搜索指定会话的历史对话。问过去说过的话、消费金额、日期时使用。"""
    response = await search_memory(
        query=query,
        conversation_id=conversation_id,
        exclude_id=None,
        date_from=date_from,
        date_to=date_to,
    )
    return response


if __name__ == "__main__":
    mcp.run(transport="stdio")
