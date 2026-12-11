"""支出查询：按日期范围和类别精确查询。"""

import logging
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Expense

logger = logging.getLogger(__name__)


def query_expense(
    db: Session,
    conversation_id: int,
    date_from: date,
    date_to: date,
    category: str | None = None,
) -> list[Expense]:
    """按日期范围查支出，可按类别过滤。"""
    stmt = (
        select(Expense)
        .where(Expense.conversation_id == conversation_id)
        .where(Expense.spent_at >= date_from)
        .where(Expense.spent_at <= date_to)
        .order_by(Expense.spent_at, Expense.id)
    )
    if category:
        stmt = stmt.where(Expense.category == category)
    return list(db.scalars(stmt).all())


def format_expense(rows: list[Expense]) -> str:
    """把查询结果格式化成模型能读的文本，带合计。"""
    if not rows:
        return "没有查询到支出记录。"
    lines = [
        f"- {r.spent_at} {r.category} {r.amount} 元"
        + (f"（{r.note}）" if r.note else "")
        for r in rows
    ]
    total = sum((r.amount for r in rows), Decimal(0))
    lines.append(f"合计：{total} 元")
    return "\n".join(lines)


def list_expenses(
    db: Session,
    conversation_id: int,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Expense]:
    """账目管理页用：按会话列出支出，可按类别和日期过滤，新的在前。"""
    stmt = select(Expense).where(Expense.conversation_id == conversation_id)
    if category:
        stmt = stmt.where(Expense.category == category)
    if date_from:
        stmt = stmt.where(Expense.spent_at >= date_from)
    if date_to:
        stmt = stmt.where(Expense.spent_at <= date_to)
    stmt = stmt.order_by(Expense.spent_at.desc(), Expense.id.desc())
    return list(db.scalars(stmt).all())


def delete_expense(db: Session, expense_id: int) -> bool:
    """删除一笔支出，不存在返回 False。"""
    expense = db.get(Expense, expense_id)
    if expense is None:
        return False
    db.delete(expense)
    db.commit()
    return True

def update_expense(db: Session, expense_id: int, data: dict) -> Expense | None:
    """按传入字段部分更新，不存在返回 None。"""
    expense = db.get(Expense, expense_id)
    if expense is None:
        return None
    for key, value in data.items():
        setattr(expense, key, value)
    db.commit()
    db.refresh(expense)
    return expense