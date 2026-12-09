"""对比 qwen3.8-flash 和 qwen4-max 的回答质量与成本。

用法：uv run python scripts/demo_model_quality.py
"""

import asyncio
import time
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
    "我今天心情不太好",
    "给我讲个冷笑话",
    "你能做什么",
    "帮我安排一下明天的时间",
]


def build_system() -> str:
    now = datetime.now(TZ)
    return f"{SYSTEM_PROMPT}\n今天是 {now:%Y-%m-%d} {WEEKDAYS[now.weekday()]}。"


async def ask(model: str, message: str) -> None:
    client = get_llm_client()
    started = time.perf_counter()
    resp = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": build_system()},
            {"role": "user", "content": message},
        ],
        tools=TOOLS,
        tool_choice="auto",
        temperature=0.7,
        max_tokens=300,
    )
    elapsed = (time.perf_counter() - started) * 1000
    msg = resp.choices[0].message
    usage = resp.usage
    print(f"[{model}] {message}")
    if msg.tool_calls:
        print(f"  工具调用: {[tc.function.name for tc in msg.tool_calls]}")
    print(f"  回答: {msg.content}")
    print(
        f"  耗时 {elapsed:.0f}ms | 输入 {usage.prompt_tokens} "
        f"| 输出 {usage.completion_tokens}"
    )
    print()


async def main() -> None:
    for message in CASES:
        for model in MODELS:
            await ask(model, message)
        print("-" * 70)


if __name__ == "__main__":
    asyncio.run(main())
