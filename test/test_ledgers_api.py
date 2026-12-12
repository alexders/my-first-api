"""账本接口测试：默认账本、增删改、用户隔离。"""

from fastapi.testclient import TestClient

from my_first_api.main import app


def _register_and_headers(client: TestClient, username: str) -> dict:
    res = client.post(
        "/auth/register",
        json={"username": username, "password": "123456"},
    )
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_new_user_has_default_ledger(session_factory):
    client = TestClient(app)
    headers = _register_and_headers(client, "ledger_user")

    res = client.get("/ledgers", headers=headers)

    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["name"] == "默认账本"


def test_create_and_rename_ledger(session_factory):
    client = TestClient(app)
    headers = _register_and_headers(client, "rename_user")

    created = client.post(
        "/ledgers", json={"name": "旅行账本"}, headers=headers
    )
    assert created.status_code == 201
    ledger_id = created.json()["id"]

    res = client.patch(
        f"/ledgers/{ledger_id}",
        json={"name": "出差账本"},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["name"] == "出差账本"


def test_cannot_delete_last_ledger(session_factory):
    client = TestClient(app)
    headers = _register_and_headers(client, "last_user")
    ledger_id = client.get("/ledgers", headers=headers).json()[0]["id"]

    res = client.delete(f"/ledgers/{ledger_id}", headers=headers)
    assert res.status_code == 400


def test_ledgers_are_isolated_between_users(session_factory):
    client = TestClient(app)

    headers_a = _register_and_headers(client, "user_a")
    client.post("/ledgers", json={"name": "A 的账本"}, headers=headers_a)

    headers_b = _register_and_headers(client, "user_b")
    names = [item["name"] for item in client.get("/ledgers", headers=headers_b).json()]

    assert "A 的账本" not in names
    assert "默认账本" in names


def test_ledgers_requires_token(session_factory):
    client = TestClient(app)
    assert client.get("/ledgers").status_code == 401
