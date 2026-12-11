"""账目管理：列表与删除。"""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette import status

from ..db import get_db
from ..schemas import ExpenseList, ExpensePublic, ExpenseUpdate
from ..services import expenses as service

router = APIRouter(prefix="/expenses", tags=["expenses"])


@router.get("", response_model=ExpenseList)
def list_expenses(
    conversation_id: int,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    """按会话列支出，支持类别和日期过滤，合计由服务端计算。"""
    rows = service.list_expenses(db, conversation_id, category, date_from, date_to)
    total = sum((row.amount for row in rows), Decimal(0))
    return ExpenseList(
        items=[ExpensePublic.model_validate(row) for row in rows],
        total=total,
        count=len(rows),
    )


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(expense_id: int, db: Session = Depends(get_db)):
    """删除一笔支出，不存在返回 404。"""
    if not service.delete_expense(db, expense_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

@router.patch("/{expense_id}", response_model=ExpensePublic)
def update_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    db: Session = Depends(get_db),
):
    """部分更新一笔支出，不存在返回 404。"""
    data = payload.model_dump(exclude_unset=True)
    expense = service.update_expense(db, expense_id, data)
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )
    return expense