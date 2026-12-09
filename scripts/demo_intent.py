"""评估意图分类器的准确率和危险误判。

用法：uv run python scripts/demo_intent.py
"""

import asyncio

from my_first_api.services.intent import classify_intent

CASES = [
    ("你好", "chat"),
    ("今天心情不太好", "chat"),
    ("给我讲个冷笑话", "chat"),
    ("帮我安排一下明天的时间", "chat"),
    ("昨天天气怎么样", "chat"),
    ("你能做什么", "chat"),
    ("昨天吃饭花了多少钱", "query"),
    ("这个月交通花了多少", "query"),
    ("上周一共花了多少", "query"),
    ("今天午饭花了 32 元", "write"),
    ("补记昨天打车 18 元", "write"),
    ("午饭 32", "write"),
    ("我之前说过什么关于晚饭的事", "recall"),
    ("你还记得我上次说的那家店吗", "recall"),
    ("帮我出上个月的消费报告", "query"),
    ("这个月餐饮占多少比例", "query"),
    ("最近三个月开销趋势", "query"),
]


async def main() -> None:
    exact = 0
    dangerous = 0
    for message, expected in CASES:
        got = await classify_intent(message)
        if got == expected:
            exact += 1
        if expected != "chat" and got == "chat":
            dangerous += 1
        print(f"{message} -> {got}（期望 {expected}）")

    print("-" * 50)
    print(f"完全准确：{exact}/{len(CASES)}")
    print(f"危险误判（业务 → 闲聊）：{dangerous}")


if __name__ == "__main__":
    asyncio.run(main())
