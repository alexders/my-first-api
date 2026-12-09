"""验证 Agent 能记账并查回。"""

import asyncio
import logging

from my_first_api.services.agent import agent_stream

logging.basicConfig(level=logging.WARNING, format="%(message)s")
logging.getLogger("my_first_api.services.agent").setLevel(logging.INFO)


async def ask(question: str) -> None:
    messages = [
        {
            "role": "system",
            "content": "你是记账助手。今天是 2026-12-04 星期五。",
        },
        {"role": "user", "content": question},
    ]
    print(f"\n>>> {question}")
    async for piece in agent_stream(messages, conversation_id=3):
        print(piece, end="", flush=True)
    print()


async def main():
    await ask("今天中午吃饭花了 30 块，帮我记一下")
    await ask("我今天花了多少钱")


if __name__ == "__main__":
    asyncio.run(main())
