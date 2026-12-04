"""验证 Agent 能正确路由到 query_expenses。"""
import asyncio

from my_first_api.services.agent import agent_stream


async def main():
    messages = [{
                "role": "system",
                "content": "你是记账助手。今天是 2026-12-04 星期五。"
                           "查金额用 query_expenses，查原话用 search_memory。",
            },
            {"role": "user", "content": "我之前跟你说过想吃什么"},

        ]
    async for piece in agent_stream(messages, conversation_id=3):
        print(piece, end="", flush=True)
    print()

if __name__ == "__main__":
    asyncio.run(main())