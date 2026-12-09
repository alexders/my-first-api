"""对比 qwen3.8-flash 和 qwen4-max 的工具路由准确率。

用法：uv run python scripts/demo_model_route.py
"""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from my_first_api.llm import get_llm_client
from my_first_api.services.agent import TOOLS
from my_first_api.services.chat import SYSTEM_PROMPT

TZ = ZoneInfo("Asia/Shanghai")
WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
MODELS = ["qwen4-35b-a3b", "qwen4-max"]

CASES = [
    "你好",
    "今天天气怎么样",
    "昨天吃饭花了多少钱",
    "这个月交通花了多少",
    "我之前说过什么关于晚饭的事",
    "今天午饭花了 32 元",
    "午饭 32",
]


def build_system() -> str:
    now = datetime.now(TZ)
    return f"{SYSTEM_PROMPT}\n今天是 {now:%Y-%m-%d} {WEEKDAYS[now.weekday()]}。"


async def ask(model: str, messages: list[dict]) -> str:
    client = get_llm_client()
    res = await client.chat.completions.create(
        model=model,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        temperature=0,
    )
    msg = res.choices[0].message
    if msg.tool_calls:
        calls = [
            f"{tc.function.name}({tc.function.arguments})" for tc in msg.tool_calls
        ]
        return "工具: " + "; ".join(calls)
    return "直接回答: " + (msg.content or "")[:40]


async def main() -> None:
    system = build_system()

    print("=" * 70)
    print("单轮路由")
    print("=" * 70)

    for message in CASES:
        for model in MODELS:
            result = await ask(
                model,
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": message},
                ],
            )
            print(f"[{model}] {message} -> {result}")
        print("-" * 70)
    print("=" * 70)
    print("带账目历史的“你好”")
    print("=" * 70)
    history = [
        {"role": "system", "content": system},
        {"role": "user", "content": "今天午饭花了 25 元"},
        {"role": "assistant", "content": "已记录：餐饮 25.00 元（午饭）"},
        {"role": "user", "content": "你好"},
    ]
    for model in MODELS:
        result = await ask(model, history)
        print(f"[{model}] 历史后有账目再问“你好” -> {result}")


if __name__ == "__main__":
    asyncio.run(main())
