"""可观测性指标报表：从 request_log 汇总延迟、缓存命中率、成本与趋势。

用法：
    uv run python scripts/metrics_report.py
    uv run python scripts/metrics_report.py --days 7

依赖 PostgreSQL（用 percentile_cont 算分位），本地需先起 SSH 隧道。
"""

import argparse
import logging
import unicodedata
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from my_first_api.db import SessionLocal

logger = logging.getLogger(__name__)

# 单价：元 / 百万 token
PRICES = {
    "qwen4-max": {
        "input": Decimal(10),
        "cached": Decimal("0.5"),
        "output": Decimal(30),
    },
    "qwen4-35b-a3b": {
        "input": Decimal("0.4"),
        "cached": Decimal("0.02"),
        "output": Decimal("2.4"),
    },
    "qwen3.8-flash": {
        "input": Decimal("0.8"),
        "cached": Decimal("0.1"),
        "output": Decimal("2.7"),
    },
    "text-embedding-v3": {
        "input": Decimal(0),
        "cached": Decimal(0),
        "output": Decimal(0),
    },
}

def _width(text: str) -> int:
    """按显示宽度算长度，中文算 2，保证表格对齐。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in str(text))

def _pad(text: str, width: int) -> str:
    value = str(text)
    return value + " " * max(0, width - _width(value))

def _print_table(headers: list[str], rows: list[list]) -> None:
    widths = [max(_width(h), *(_width(str(r[i])) for r in rows)) for i, h in enumerate(headers)]
    print("  ".join(_pad(h, w) for h, w in zip(headers, widths, strict=True)))
    for row in rows:
        print("  ".join(_pad(str(cell), w) for cell, w in zip(row, widths, strict=True)))

def _ms(value) -> str:
    return "-" if value is None else f"{int(value)}ms"

def cost_of(model: str, prompt: int, completion: int, cached: int) -> Decimal | None:
    """三段计价，未知模型返回 None。"""
    price = PRICES.get(model)
    if price is None:
        return None
    return (
        (Decimal(prompt) - Decimal(cached)) * price["input"]
        + Decimal(cached) * price["cached"]
        + Decimal(completion) * price["output"]
    ) / Decimal(1_000_000)

def fetch_overview(db, since) -> dict:
    return dict(
        db.execute(
            text(
                """
                SELECT COUNT(DISTINCT request_id) AS requests,
                       COUNT(*) AS calls,
                       COUNT(*) FILTER (WHERE call_type = 'cache_hit') AS cache_hits,
                       COUNT(*) FILTER (WHERE call_type = 'intent') AS intents,
                       COUNT(*) FILTER (WHERE call_type = 'error') AS errors
                FROM request_log
                WHERE request_id IS NOT NULL AND created_at >= :since
                """
            ),
            {"since": since},
        )
        .mappings()
        .one()
    )

def fetch_latency(db, since) -> list[dict]:
    rows = db.execute(
        text(
            """
            SELECT call_type,
                   COUNT(*) AS calls,
                   ROUND(AVG(total_ms)) AS avg_ms,
                   ROUND(percentile_cont(0.5) WITHIN GROUP (ORDER BY total_ms)) AS p50_ms,
                   ROUND(percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)) AS p95_ms
            FROM request_log
            WHERE request_id IS NOT NULL
              AND total_ms IS NOT NULL
              AND call_type NOT IN ('cache_hit', 'error')
              AND created_at >= :since
            GROUP BY call_type
            ORDER BY calls DESC
            """
        ),
        {"since": since},
    ).mappings().all()
    return [dict(r) for r in rows]

def fetch_e2e(db, since) -> dict:
    return dict(
        db.execute(
            text(
                """
                WITH per_request AS (
                    SELECT request_id,
                           SUM(total_ms) AS e2e_ms,
                           COUNT(*) FILTER (WHERE call_type = 'error') AS errors
                    FROM request_log
                    WHERE request_id IS NOT NULL AND created_at >= :since
                    GROUP BY request_id
                )
                SELECT COUNT(*) AS requests,
                       ROUND(AVG(e2e_ms)) AS avg_ms,
                       ROUND(percentile_cont(0.5) WITHIN GROUP (ORDER BY e2e_ms)) AS p50_ms,
                       ROUND(percentile_cont(0.95) WITHIN GROUP (ORDER BY e2e_ms)) AS p95_ms,
                       MAX(e2e_ms) AS max_ms
                FROM per_request
                WHERE errors = 0
                """
            ),
            {"since": since},
        )
        .mappings()
        .one()
    )

def fetch_cache(db, since) -> dict:
    return dict(
        db.execute(
            text(
                """
                SELECT COUNT(DISTINCT request_id) FILTER (WHERE call_type = 'cache_hit') AS hits,
                       COUNT(DISTINCT request_id) AS requests,
                       ROUND(
                           100.0 * COUNT(DISTINCT request_id) FILTER (WHERE call_type = 'cache_hit')
                           / NULLIF(COUNT(DISTINCT request_id), 0), 1
                       ) AS hit_rate_pct
                FROM request_log
                WHERE request_id IS NOT NULL AND created_at >= :since
                """
            ),
            {"since": since},
        )
        .mappings()
        .one()
    )

def fetch_cost(db, since) -> list[dict]:
    rows = db.execute(
        text(
            """
            SELECT model,
                   COUNT(*) AS calls,
                   SUM(prompt_token) AS prompt_tokens,
                   SUM(completion_token) AS completion_tokens,
                   SUM(cached_token) AS cached_tokens
            FROM request_log
            WHERE request_id IS NOT NULL AND call_type <> 'error' AND created_at >= :since
            GROUP BY model
            ORDER BY calls DESC
            """
        ),
        {"since": since},
    ).mappings().all()
    return [dict(r) for r in rows]

def fetch_daily(db, since, days: int) -> list[dict]:
    rows = db.execute(
        text(
            """
            SELECT DATE(created_at AT TIME ZONE 'Asia/Shanghai') AS day,
                   COUNT(DISTINCT request_id) AS requests,
                   COUNT(*) AS calls,
                   ROUND(AVG(total_ms)) AS avg_ms
            FROM request_log
            WHERE request_id IS NOT NULL AND call_type <> 'error' AND created_at >= :since
            GROUP BY day
            ORDER BY day DESC
            LIMIT :days
            """
        ),
        {"since": since, "days": days},
    ).mappings().all()
    return [dict(r) for r in rows]

def main() -> None:
    parser = argparse.ArgumentParser(description="从 request_log 汇总运行指标")
    parser.add_argument("--days", type=int, default=7, help="统计最近多少天")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    since = datetime.now(UTC) - timedelta(days=args.days)

    db = SessionLocal()
    try:
        overview = fetch_overview(db, since)
        latency = fetch_latency(db, since)
        e2e = fetch_e2e(db, since)
        cache = fetch_cache(db, since)
        costs = fetch_cost(db, since)
        daily = fetch_daily(db, since, args.days)
    finally:
        db.close()

    print(f"\n=== 总览（最近 {args.days} 天）===")
    print(
        f"请求 {overview['requests']} 次 / 调用 {overview['calls']} 次 "
        f"/ 缓存命中 {overview['cache_hits']} 次"
    )
    if not overview["requests"]:
        print("没有可统计的请求，检查时间范围或是否连对了库")
        return
    error_rate = 100.0 * overview["errors"] / overview["requests"]
    print(f"失败 {overview['errors']} 次，错误率 {error_rate:.1f}%")
    if overview["intents"] < overview["requests"]:
        print(
            f"⚠️ 有 {overview['requests'] - overview['intents']} 次请求缺少 intent 记录"
            "（多为功能上线前的历史数据），跨版本比较延迟时需注意"
        )

    print("\n=== 单次调用延迟 ===")
    if latency:
        _print_table(
            ["call_type", "次数", "平均", "P50", "P95"],
            [
                [r["call_type"], r["calls"], _ms(r["avg_ms"]), _ms(r["p50_ms"]), _ms(r["p95_ms"])]
                for r in latency
            ],
        )
    else:
        print("无数据")

    print("\n=== 端到端延迟（仅成功请求）===")
    print(
        f"请求 {e2e['requests']} 次 / 平均 {_ms(e2e['avg_ms'])} "
        f"/ P50 {_ms(e2e['p50_ms'])} / P95 {_ms(e2e['p95_ms'])} "
        f"/ 最大 {_ms(e2e['max_ms'])}"
    )

    print("\n=== 缓存 ===")
    print(f"命中 {cache['hits']} / {cache['requests']} 次，命中率 {cache['hit_rate_pct'] or 0}%")

    print("\n=== 成本（按模型）===")
    total_cost = Decimal(0)
    cost_rows = []
    for r in costs:
        amount = cost_of(
            r["model"],
            r["prompt_tokens"] or 0,
            r["completion_tokens"] or 0,
            r["cached_tokens"] or 0,
        )
        if amount is None:
            cost_rows.append([r["model"], r["calls"], "-", "未知单价"])
            continue
        total_cost += amount
        cost_rows.append([r["model"], r["calls"], f"{amount:.4f} 元", ""])
    if cost_rows:
        _print_table(["模型", "调用", "成本", "备注"], cost_rows)
        print(f"合计：{total_cost:.4f} 元")
    else:
        print("无数据")

    print("\n=== 按天趋势 ===")
    if daily:
        _print_table(
            ["日期", "请求", "调用", "平均延迟"],
            [[str(r["day"]), r["requests"], r["calls"], _ms(r["avg_ms"])] for r in daily],
        )
    else:
        print("无数据")

if __name__ == "__main__":
    main()