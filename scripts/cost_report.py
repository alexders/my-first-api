"""成本报表：按 request_id 聚合 request_log，计算 token 成本。

用法：uv run python scripts/cost_report.py
"""

from collections import defaultdict
from zoneinfo import ZoneInfo

from sqlalchemy import select

from my_first_api.db import SessionLocal
from my_first_api.models import RequestLog

TZ = ZoneInfo("Asia/Shanghai")

# 单价：元 / 百万 token；cached 是缓存命中输入的单价
PRICES = {
    "qwen4-max": {"input": 10.0, "cached": 0.5, "output": 30.0},
    # text-embedding-v3 价格待确认，先按 0 计，报表会提示
    "text-embedding-v3": {"input": 0.0, "cached": 0.0, "output": 0.0},
    "cache": {"input": 0.0, "cached": 0.0, "output": 0.0},
    "qwen4-35b-a3b": {"input": 0.4, "cached": 0.02, "output": 2.4},
}

CATEGORIES = [
    ("add_expense", "记账"),
    ("query_expenses", "查询"),
    ("search_memory", "回忆"),
]


def row_cost(row: RequestLog) -> float:
    """一次调用的成本：输入拆成命中/未命中两段，再加上输出。"""
    price = PRICES.get(row.model or "")
    if price is None:
        return 0.0
    cached = max(row.cached_token or 0, 0)
    uncached = max((row.prompt_token or 0) - cached, 0)
    return (
        uncached / 1_000_000 * price["input"]
        + cached / 1_000_000 * price["cached"]
        + (row.completion_token or 0) / 1_000_000 * price["output"]
    )


def classify(tools: set[str]) -> str:
    for tool, name in CATEGORIES:
        if tool in tools:
            return name
    return "闲聊"


def load_rows() -> list[RequestLog]:
    db = SessionLocal()
    try:
        return list(db.scalars(select(RequestLog).order_by(RequestLog.id)).all())
    finally:
        db.close()


def build_requests(rows: list[RequestLog]) -> dict:
    """把同 request_id 的行聚成一次请求；legacy 行每行单独算。"""
    requests = {}
    for row in rows:
        key = row.request_id or f"legacy-{row.id}"
        item = requests.setdefault(
            key,
            {
                "request_id": row.request_id,
                "created_at": row.created_at,
                "cost": 0.0,
                "prompt": 0,
                "completion": 0,
                "cached": 0,
                "tools": set(),
                "missing_model": False,
            },
        )
        item["cost"] += row_cost(row)
        item["prompt"] += row.prompt_token or 0
        item["completion"] += row.completion_token or 0
        item["cached"] += row.cached_token or 0
        if row.tool_names:
            item["tools"].update(
                t.strip() for t in row.tool_names.split(",") if t.strip()
            )
        if row.request_id is not None and row.model not in PRICES:
            item["missing_model"] = True
        if row.created_at and (
            item["created_at"] is None or row.created_at < item["created_at"]
        ):
            item["created_at"] = row.created_at

    for item in requests.values():
        item["category"] = (
            "旧数据" if item["request_id"] is None else classify(item["tools"])
        )
    return requests


def main() -> None:
    rows = load_rows()
    if not rows:
        print("request_log 没有数据")
        return

    requests = build_requests(rows)
    total = sum(r["cost"] for r in requests.values())
    priced = [r for r in requests.values() if r["request_id"] is not None]
    priced_total = sum(r["cost"] for r in priced)
    priced_avg = priced_total / len(priced) if priced else 0.0

    print("=" * 64)
    print("总览")
    print("=" * 64)
    print(f"请求数（全部）    {len(requests)}")
    print(f"可计价请求        {len(priced)}")
    print(f"总成本            {total:.6f} 元（仅新格式）")
    print(f"可计价平均        {priced_avg:.6f} 元")

    print("\n按类别")
    print("-" * 64)
    by_cat = defaultdict(lambda: [0, 0.0])
    for r in requests.values():
        by_cat[r["category"]][0] += 1
        by_cat[r["category"]][1] += r["cost"]
    for cat, (count, cost) in sorted(
        by_cat.items(), key=lambda kv: kv[1][1], reverse=True
    ):
        print(
            f"{cat:<6} 次数 {count:>3}  成本 {cost:.6f} 元  平均 {cost / count:.6f} 元"
        )

    print("\n按模型（逐次调用）")
    print("-" * 64)
    by_model = defaultdict(lambda: [0, 0, 0.0])
    for row in rows:
        model = row.model or "未知"
        by_model[model][0] += 1
        by_model[model][1] += (row.prompt_token or 0) + (row.completion_token or 0)
        by_model[model][2] += row_cost(row)
    for model, (calls, tokens, cost) in sorted(
        by_model.items(), key=lambda kv: kv[1][2], reverse=True
    ):
        print(f"{model:<20} 调用 {calls:>3}  token {tokens:>8}  成本 {cost:.6f} 元")

    print("\n按天（Asia/Shanghai）")
    print("-" * 64)
    by_day = defaultdict(lambda: [0, 0.0])
    for r in requests.values():
        day = (
            r["created_at"].astimezone(TZ).strftime("%Y-%m-%d")
            if r["created_at"]
            else "未知"
        )
        by_day[day][0] += 1
        by_day[day][1] += r["cost"]
    for day, (count, cost) in sorted(by_day.items()):
        print(f"{day}  请求 {count:>3}  成本 {cost:.6f} 元")

    print("\n数据质量")
    missing_new_model = sum(
        1 for row in rows if row.request_id is not None and row.model is None
    )
    print(f"新格式但 model 为空的行：{missing_new_model}")
    print("-" * 64)
    legacy = sum(1 for r in requests.values() if r["request_id"] is None)
    transition = sum(1 for row in rows if row.call_type == "llm")
    zero_llm = sum(
        1
        for row in rows
        if row.call_type in ("llm_tool", "llm_answer", "llm")
        and (row.prompt_token or 0) == 0
        and (row.completion_token or 0) == 0
    )
    missing = sum(1 for r in requests.values() if r["missing_model"])
    print(f"legacy 请求（无 request_id）：{legacy}")
    print(f"过渡期 call_type='llm' 行：{transition}")
    print(f"LLM 行 token 全为 0：{zero_llm}")
    print(f"含未知模型价的请求：{missing}")
    if PRICES["text-embedding-v3"]["input"] == 0:
        print("提示：text-embedding-v3 单价未配置，embedding 成本按 0 计")


if __name__ == "__main__":
    main()
