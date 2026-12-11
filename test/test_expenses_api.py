"""账目管理接口测试：列表、合计、筛选、删除。"""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from my_first_api.main import app
from my_first_api.models import Conversation, Expense


def _new_conversation(session_factory) -> int:
    db = session_factory()
    try:
        conversation = Conversation(title="账目测试")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation.id
    finally:
        db.close()


def _seed(
    session_factory,
    conversation_id: int,
    amount: str = "32.00",
    category: str = "餐饮",
    spent_at: date = date(2026, 12, 8),
) -> int:
    db = session_factory()
    try:
        expense = Expense(
            conversation_id=conversation_id,
            amount=Decimal(amount),
            category=category,
            spent_at=spent_at,
        )
        db.add(expense)
        db.commit()
        db.refresh(expense)
        return expense.id
    finally:
        db.close()


def test_list_expenses_returns_total_and_filters_by_category(session_factory):
    conversation_id = _new_conversation(session_factory)
    _seed(session_factory, conversation_id, amount="32.00", category="餐饮")
    _seed(session_factory, conversation_id, amount="18.00", category="交通")

    client = TestClient(app)
    res = client.get("/expenses", params={"conversation_id": conversation_id})

    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 2
    assert Decimal(str(data["total"])) == Decimal("50.00")

    res = client.get(
        "/expenses",
        params={"conversation_id": conversation_id, "category": "餐饮"},
    )
    data = res.json()
    assert data["count"] == 1
    assert data["items"][0]["category"] == "餐饮"
    assert Decimal(str(data["items"][0]["amount"])) == Decimal("32.00")


def test_delete_expense_removes_row(session_factory):
    conversation_id = _new_conversation(session_factory)
    expense_id = _seed(session_factory, conversation_id)

    client = TestClient(app)
    res = client.delete(f"/expenses/{expense_id}")
    assert res.status_code == 204

    data = client.get(
        "/expenses", params={"conversation_id": conversation_id}
    ).json()
    assert data["count"] == 0


def test_delete_missing_expense_returns_404(session_factory):
    client = TestClient(app)
    res = client.delete("/expenses/999999")
    assert res.status_code == 404

def test_update_expense_only_changes_given_fields(session_factory):
    conversation_id = _new_conversation(session_factory)
    expense_id = _seed(session_factory, conversation_id,amount="32.00", category="餐饮")

    client = TestClient(app)
    res =client.patch(f"/expenses/{expense_id}", json={"amount": "40.00"})
    data = res.json()
    assert  Decimal(str(data["amount"])) == Decimal("40.00")
    # 没传的字段必须保持原样，验证 exclude_unset 生效
    assert data["category"] == "餐饮"
    assert data["spent_at"] == "2026-12-08"

def test_update_expense_rejects_non_positive_amount(session_factory):
    conversation_id = _new_conversation(session_factory)
    expense_id = _seed(session_factory, conversation_id)

    client = TestClient(app)
    res = client.patch(f"/expenses/{expense_id}", json={"amount": "0"})
    assert res.status_code == 422


def test_update_missing_expense_returns_404(session_factory):
    client = TestClient(app)
    res = client.patch("/expenses/999999", json={"amount": "10.00"})
    assert res.status_code == 404

