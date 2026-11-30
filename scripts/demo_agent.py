"""最简 ReAct Agent：手写循环，不依赖任何框架。"""

import asyncio
import json

from my_first_api.config import get_settings
from my_first_api.db import SessionLocal
from my_first_api.llm import get_llm_client
from my_first_api.services.chat import retrieve_similar
from my_first_api.services.embedding import embed_text

MAX_ROUNDS = 5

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

async def search_memory(query:str) ->str:
    """工具本体：检索历史对话。"""
    client = get_llm_client()
    vec = await embed_text(query, client)
    if not vec:
        return "检索失败：无法生成查询向量"
    db = SessionLocal()
    try:
        rows = retrieve_similar(db, vec, 1, 5)
    finally:
        db.close()
    if not rows:
        return "没有找到相关记录"
    return "\n".join(f"- {m.content}" for m in rows)



async def  run_agent(question:str) -> str:
    """ReAct 循环：思考 → 调工具 → 观察 → 再思考。"""
    settings =get_settings()
    client = get_llm_client()
    message: list = [{"role": "user", "content": question}]

    for round_no in range(1,MAX_ROUNDS+1):
        response = await  client.chat.completions.create(
            model= settings.llm_model,
            messages =message,
            tools=TOOLS,
            tool_choice="auto"
        )
        msg =response.choices[0].message
        # 没有工具调用 → 直接给出最终回答
        if not msg.tool_calls:
            return msg.content or "（模型没有返回内容）"
        # 关键：assistant 的 tool_calls 消息必须原样保留
        message.append(msg)

        for call in msg.tool_calls:
            name = call.function.name
            try:
                args =json.loads(call.function.arguments)
            except json.JSONDecodeError:
                result = "参数解析失败，请按 schema 重新生成"
                args = {}
            else:
                if name == "search_memory":
                    result =await  search_memory(args.get("query", ""))
                else:
                    result = f"未知工具：{name}"

            print(f"[第{round_no}轮] {name}({args}) → {result[:50]}...")
            message.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": result,
                }
            )

    return "超过最大轮数，未能得出结论"




async def main() ->None:
    for question in ["我昨天中午吃饭花了多少钱", "你好"]:
        print(f"\n{'=' * 30}\n问题：{question}")
        answer = await run_agent(question)
        print(f"回答：{answer}")


if __name__ == "__main__":
    asyncio.run(main())