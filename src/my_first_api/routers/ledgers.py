"""账本管理接口，全部要求登录。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette import status

from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import LedgerCreate, LedgerPublic, LedgerUpdate
from ..services import ledgers as service

router = APIRouter(prefix="/ledgers", tags=["ledgers"])

@router.get("", response_model=list[LedgerPublic])
def list_ledgers(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.list_ledgers(db, user.id)

@router.post(
    "",
    response_model=LedgerPublic,
    status_code=status.HTTP_201_CREATED,
)
def create_ledger(
    payload: LedgerCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.create_ledger(db, user.id, payload.name)

@router.patch("/{ledger_id}", response_model=LedgerPublic)
def update_ledger(
    ledger_id: int,
    payload: LedgerUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ledger = service.update_ledger(db, user.id, ledger_id, payload.name)
    if ledger is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ledger not found",
        )
    return ledger

@router.delete("/{ledger_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ledger(
    ledger_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = service.delete_ledger(db, user.id, ledger_id)
    if result == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ledger not found",
        )
    if result == "last_one":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="至少保留一个账本",
        )
