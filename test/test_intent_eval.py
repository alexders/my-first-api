"""在线评测：意图分类准确率（会真调模型，默认跳过）。

运行：
    $env:RUN_LLM_TESTS="1"; uv run pytest -q test/test_intent_eval.py -s
"""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from my_first_api.llm import get_llm_client
from my_first_api.services.intent import classify_intent

RUN = os.getenv("RUN_LLM_TESTS") == "1"
CASES_PATH = Path(__file__).parent / "golden_set.json"

def load_cases() -> list[tuple[str, str]]:
    """读评测集并检查有没有漏标。"""
    if not CASES_PATH.exists():
        pytest.fail(f"找不到评测集：{CASES_PATH}")
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    missing = [item["message"] for item in data if not item.get("expected")]
    if missing:
        pytest.fail(f"这些用例还没标注 expected：{missing}")
    return [(item["message"], item["expected"]) for item in data]

@pytest.mark.skipif(not RUN, reason="需要真实模型，设置 RUN_LLM_TESTS=1 后运行")
def test_intent_accuracy():
    cases = load_cases()
    client = get_llm_client()

    async def _classify_all():
        results = []
        for message, expected in cases:
            started = time.perf_counter()
            actual = await classify_intent(message, client)
            elapsed = (time.perf_counter() - started) * 1000
            results.append((message, expected, actual, elapsed))
        return results

    results = asyncio.run(_classify_all())

    correct = 0
    dangerous = 0
    lines = []
    for message, expected, actual, elapsed in results:
        ok = expected == actual
        correct += ok
        # 业务意图被判成闲聊最危险：会走便宜模型，还可能被写进缓存
        if expected != "chat" and actual == "chat":
            dangerous += 1
        lines.append(
            f"{'OK  ' if ok else 'FAIL'} {message:<22} "
            f"期望={expected:<7} 实际={actual:<7} {elapsed:.0f}ms"
        )

    total = len(results)
    print("\n" + "\n".join(lines))
    print(f"\n准确率：{correct}/{total} = {correct / total:.0%}")
    print(f"危险误判（业务 → 闲聊）：{dangerous}")

    assert dangerous == 0, "业务意图被判成闲聊，会走错模型并可能污染缓存"
    assert correct == total, f"有 {total - correct} 条分类错误"