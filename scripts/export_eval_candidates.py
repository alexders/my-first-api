"""从 messages 表导出真实用户提问，作为评测集候选。

用法：
    uv run python scripts/export_eval_candidates.py
    uv run python scripts/export_eval_candidates.py --limit 300 --out test/eval_candidates.json
    uv run python scripts/export_eval_candidates.py --classify   # 调分类器给建议标签，会花钱

导出后 expected 是空的，需要人工填 chat/query/write/recall/unknown。
--classify 只写 suggested 字段作为参考，不能直接当标签用。
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from sqlalchemy import select

from my_first_api.db import SessionLocal
from my_first_api.models import Message

logger = logging.getLogger(__name__)


def fetch_candidates(limit: int) -> list[dict]:
    """按时间倒序取用户消息，去重后返回候选。"""
    db = SessionLocal()
    try:
        stmt = (
            select(Message)
            .where(Message.role == "user")
            .order_by(Message.id.desc())
            .limit(limit * 5)  # 多取一些，去重后再截断
        )
        rows = list(db.scalars(stmt).all())
    finally:
        db.close()

    seen: set[str] = set()
    candidates: list[dict] = []
    for row in rows:
        text = row.content.strip()
        if not text or text in seen:
            continue
        seen.add(text)
        candidates.append(
            {
                "message": text,
                "expected": "",
                "source": "log",
                "conversation_id": row.conversation_id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        )
        if len(candidates) >= limit:
            break
    return candidates


async def attach_suggestions(candidates: list[dict]) -> None:
    """让分类器给出建议标签，只写 suggested，不动 expected。"""
    from my_first_api.services.intent import classify_intent

    for item in candidates:
        item["suggested"] = await classify_intent(item["message"])


def main() -> None:
    parser = argparse.ArgumentParser(description="导出评测集候选")
    parser.add_argument("--limit", type=int, default=200, help="最多导出多少条")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("test/eval_candidates.json"),
        help="输出文件路径",
    )
    parser.add_argument(
        "--classify",
        action="store_true",
        help="调分类器给出建议标签（会真调模型、产生费用）",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    try:
        candidates = fetch_candidates(args.limit)
    except Exception:
        logger.exception("读取数据库失败，检查 DATABASE_URL 和 SSH 隧道")
        sys.exit(1)

    if not candidates:
        logger.info("没有找到用户提问，确认连的是正确的库")
        sys.exit(1)

    if args.classify:
        logger.info("正在调用分类器给出建议标签，共 %d 条", len(candidates))
        asyncio.run(attach_suggestions(candidates))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(candidates, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("已导出 %d 条候选到 %s", len(candidates), args.out)
    logger.info("下一步：打开文件，把 expected 填成 chat/query/write/recall/unknown")


if __name__ == "__main__":
    main()
