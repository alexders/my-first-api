"""账目管理：列表、修改与删除，全部要求登录。"""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette import status

from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import ExpenseList, ExpensePublic, ExpenseUpdate
from ..services import expenses as service
from ..services import ledgers as ledger_service

router = APIRouter(prefix="/expenses", tags=["expenses"])


@router.get("", response_model=ExpenseList)
def list_expenses(
        ledger_id: int,
        category: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
):
    if (
        ledger_service.get_ledger(db, ledger_id=ledger_id, user_id=user.id)
        is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="未找到账本"
        )

    rows = service.list_expenses(db, ledger_id, category, date_from, date_to)
    total = sum((row.amount for row in rows), Decimal(0))
    return ExpenseList(
        items=[ExpensePublic.model_validate(row) for row in rows],
        total=total,
        count=len(rows),
    )


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(
    expense_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除一笔支出，只能删自己账本里的。"""
    if not service.delete_expense(db, user.id, expense_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

@router.patch("/{expense_id}", response_model=ExpensePublic)
def update_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),

):
    data = payload.model_dump(exclude_unset=True)
    expense = service.update_expense(db, user.id, expense_id, data)
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )
    return expense