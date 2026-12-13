"""支出查询：按日期范围和类别精确查询。"""

import logging
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Expense, Ledger

logger = logging.getLogger(__name__)


def query_expense(
    db: Session,
    ledger_id: int,
    date_from: date,
    date_to: date,
    category: str | None = None,
) -> list[Expense]:
    """按日期范围查支出，可按类别过滤。"""
    stmt = (
        select(Expense)
        .where(Expense.ledger_id == ledger_id)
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
    ledger_id: int,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Expense]:
    """账目管理页用：按会话列出支出，可按类别和日期过滤，新的在前。"""
    stmt = select(Expense).where(Expense.ledger_id == ledger_id)
    if category:
        stmt = stmt.where(Expense.category == category)
    if date_from:
        stmt = stmt.where(Expense.spent_at >= date_from)
    if date_to:
        stmt = stmt.where(Expense.spent_at <= date_to)
    stmt = stmt.order_by(Expense.spent_at.desc(), Expense.id.desc())
    return list(db.scalars(stmt).all())


def delete_expense(db: Session,user_id: int, expense_id: int) -> bool:
    """只能删自己账本里的账"""
    expense =get_expense_for_user(db,user_id,expense_id)
    if expense is None:
        return False
    db.delete(expense)
    db.commit()
    return True

def update_expense(db: Session, user_id: int,expense_id: int, data: dict) -> Expense | None:
    """只能改自己账本里的账，不存在或不属于返回 None。"""
    expense =get_expense_for_user(db,user_id,expense_id)
    if expense is None:
        return None
    for key, value in data.items():
        setattr(expense, key, value)
    db.commit()
    db.refresh(expense)
    return expense

def get_expense_for_user(
        db:Session,
        user_id:int,
        expense_id:int
) ->   Expense | None:
    """通过账本归属判断这笔账是否属于当前用户。"""
    stmt=(
        select(Expense)
        .join(Ledger,Ledger.id == Expense.ledger_id)
        .where(Expense.id == expense_id)
        .where(Ledger.user_id == user_id)
    )
    return db.scalars(stmt).first()
