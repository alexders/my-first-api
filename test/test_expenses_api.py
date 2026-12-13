"""账目管理接口测试：列表、合计、筛选、修改、删除、鉴权。"""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from my_first_api.main import app
from my_first_api.models import Expense


def _register(client: TestClient, username: str) -> dict:
    token = client.post(
        "/auth/register",
        json={"username": username, "password": "123456"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _setup(
    client: TestClient, session_factory, username: str
) -> tuple[dict, int, int]:
    """注册用户，返回 (headers, ledger_id, conversation_id)。"""
    headers = _register(client, username)
    ledger_id = client.get("/ledgers", headers=headers).json()[0]["id"]
    conversation = client.post(
        f"/chat/conversations?ledger_id={ledger_id}",
        json={"title": "测试"},
        headers=headers,
    ).json()
    return headers, ledger_id, conversation["id"]


def _seed(
    session_factory,
    ledger_id: int,
    conversation_id: int,
    amount: str = "32.00",
    category: str = "餐饮",
) -> int:
    db = session_factory()
    try:
        expense = Expense(
            conversation_id=conversation_id,
            ledger_id=ledger_id,
            amount=Decimal(amount),
            category=category,
            spent_at=date(2026, 12, 8),
        )
        db.add(expense)
        db.commit()
        db.refresh(expense)
        return expense.id
    finally:
        db.close()


def test_list_expenses_returns_total_and_filters_by_category(session_factory):
    client = TestClient(app)
    headers, ledger_id, conversation_id = _setup(client, session_factory, "exp_user")
    _seed(session_factory, ledger_id, conversation_id, "32.00", "餐饮")
    _seed(session_factory, ledger_id, conversation_id, "18.00", "交通")

    res = client.get(f"/expenses?ledger_id={ledger_id}", headers=headers)

    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 2
    assert Decimal(str(data["total"])) == Decimal("50.00")

    res = client.get(
        f"/expenses?ledger_id={ledger_id}&category=餐饮", headers=headers
    )
    data = res.json()
    assert data["count"] == 1
    assert data["items"][0]["category"] == "餐饮"
    assert Decimal(str(data["items"][0]["amount"])) == Decimal("32.00")


def test_update_expense_only_changes_given_fields(session_factory):
    client = TestClient(app)
    headers, ledger_id, conversation_id = _setup(
        client, session_factory, "exp_update"
    )
    expense_id = _seed(session_factory, ledger_id, conversation_id)

    res = client.patch(
        f"/expenses/{expense_id}",
        json={"amount": "40.00"},
        headers=headers,
    )

    assert res.status_code == 200
    data = res.json()
    assert Decimal(str(data["amount"])) == Decimal("40.00")
    # 没传的字段必须保持原样，验证 exclude_unset 生效
    assert data["category"] == "餐饮"
    assert data["spent_at"] == "2026-12-08"


def test_update_expense_rejects_non_positive_amount(session_factory):
    client = TestClient(app)
    headers, ledger_id, conversation_id = _setup(client, session_factory, "exp_zero")
    expense_id = _seed(session_factory, ledger_id, conversation_id)

    res = client.patch(
        f"/expenses/{expense_id}",
        json={"amount": "0"},
        headers=headers,
    )
    assert res.status_code == 422


def test_delete_expense_removes_row(session_factory):
    client = TestClient(app)
    headers, ledger_id, conversation_id = _setup(client, session_factory, "exp_del")
    expense_id = _seed(session_factory, ledger_id, conversation_id)

    res = client.delete(f"/expenses/{expense_id}", headers=headers)
    assert res.status_code == 204

    data = client.get(f"/expenses?ledger_id={ledger_id}", headers=headers).json()
    assert data["count"] == 0


def test_expenses_require_token(session_factory):
    client = TestClient(app)
    assert client.get("/expenses?ledger_id=1").status_code == 401


def test_cannot_access_other_users_expense(session_factory):
    client = TestClient(app)
    _headers_a, ledger_a, conv_a = _setup(client, session_factory, "owner")
    expense_id = _seed(session_factory, ledger_a, conv_a)

    headers_b = _register(client, "intruder")
    res = client.delete(f"/expenses/{expense_id}", headers=headers_b)
    assert res.status_code == 404
