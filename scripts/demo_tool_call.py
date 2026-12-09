"""验证百炼是否支持 function calling，并观察 tool_calls 结构。"""

import asyncio
import json

from my_first_api.config import get_settings
from my_first_api.llm import get_llm_client

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": (
                "搜索历史对话记录。当用户询问过去说过的话、消费金额、日期时使用。"
                "闲聊、问候、概念性问题不要使用。"
            ),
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

# 一组对照：第一个应该调工具，第二个不该调
CASES = [
    "我昨天中午吃饭花了多少钱",
    "你好",
]


async def main() -> None:
    setting = get_settings()
    client = get_llm_client()
    for question in CASES:
        print(f"\n=== {question} ===")
        response = await client.chat.completions.create(
            model=setting.llm_model,
            messages=[{"role": "user", "content": question}],
            tools=TOOLS,
            tool_choice="auto",
        )
        choice = response.choices[0]
        print(f"finish_reason = {choice.finish_reason}")
        print(f"content = {choice.message.content!r}")

        if choice.message.tool_calls:
            for call in choice.message.tool_calls:
                print(f"tool_call.id   = {call.id}")
                print(f"name           = {call.function.name}")
                print(f"arguments 原始 = {call.function.arguments!r}")
                print(f"arguments 解析 = {json.loads(call.function.arguments)}")
        else:
            print("没有 tool_calls —— 模型选择直接回答")


if __name__ == "__main__":
    asyncio.run(main())
