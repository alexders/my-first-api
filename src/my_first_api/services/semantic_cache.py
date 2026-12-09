"""语义缓存：按会话存可复用的问答对。"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import SemanticCache

logger = logging.getLogger(__name__)

SIMILARITY_THRESHOLD = 0.95  # 相似度
CACHE_TTL_MINUTES = 60  # 缓存时间


def find_cached_answer(
    db: Session,
    conversation_id: int,
    query_vec: list[float],
) -> SemanticCache | None:
    """找当前会话里 TTL 内、相似度超过阈值的一条缓存。"""
    cutoff = datetime.now(UTC) - timedelta(minutes=CACHE_TTL_MINUTES)
    distance = SemanticCache.query_embedding.cosine_distance(query_vec)
    stmt = (
        select(SemanticCache)
        .where(SemanticCache.conversation_id == conversation_id)
        .where(SemanticCache.created_at > cutoff)
        .where(distance < 1 - SIMILARITY_THRESHOLD)
        .order_by(distance)
        .limit(1)
    )
    return db.scalars(stmt).first()


def save_cache(
    db: Session, conversation_id: int, query: str, query_vec: list[float], answer: str
) -> None:
    """未命中并成功生成回答后，写入一条缓存。"""
    db.add(
        SemanticCache(
            conversation_id=conversation_id,
            query=query,
            query_embedding=query_vec,
            answer=answer,
        )
    )
    db.commit()


def mark_hit(db: Session, row: SemanticCache) -> None:
    """命中后累加使用次数。"""
    row.hit_count += 1
    db.commit()


def clear_conversation_cache(db: Session, conversation_id) -> int:
    """写操作发生后清空该会话缓存，返回删除条数。"""
    result = db.execute(
        delete(SemanticCache).where(SemanticCache.conversation_id == conversation_id)
    )
    db.commit()
    return result.rowcount or 0
