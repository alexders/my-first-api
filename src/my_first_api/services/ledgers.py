"""账本：按用户隔离的增删改查。"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Ledger


def list_ledgers(db: Session, user_id: int) -> list[Ledger]:
    """只返回当前用户的账本，新的在前。"""
    stmt = (
        select(Ledger)
        .where(Ledger.user_id == user_id)
        .order_by(Ledger.id.desc())
    )
    return list(db.scalars(stmt).all())


def create_ledger(db: Session, user_id: int, name: str) -> Ledger:
    ledger = Ledger(user_id=user_id, name=name)
    db.add(ledger)
    db.commit()
    db.refresh(ledger)
    return ledger

def update_ledger(
    db: Session, user_id: int, ledger_id: int, name: str
) -> Ledger | None:
    """不属于当前用户的账本一律当作不存在。"""
    ledger = db.get(Ledger, ledger_id)
    if ledger is None or ledger.user_id != user_id:
        return None
    ledger.name = name
    db.commit()
    db.refresh(ledger)
    return ledger

def delete_ledger(db: Session, user_id: int, ledger_id: int) -> str:
    """返回 ok / not_found / last_one，最后一个账本不允许删。"""
    ledger = db.get(Ledger, ledger_id)
    if ledger is None or ledger.user_id != user_id:
        return "not_found"
    total = db.scalar(
        select(func.count()).select_from(Ledger).where(Ledger.user_id == user_id)
    )
    if total is not None and total <= 1:
        return "last_one"
    db.delete(ledger)
    db.commit()
    return "ok"

def get_ledger(db: Session, user_id: int, ledger_id: int) -> Ledger | None:
    """只能取到自己名下的账本，别人的当作不存在。"""
    ledger =db.get(Ledger, ledger_id)
    if ledger is None or ledger.user_id != user_id:
        return  None
    return  ledger