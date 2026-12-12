"""认证接口测试：注册、登录、当前用户。"""

from fastapi.testclient import TestClient

from my_first_api.main import app


def test_register_returns_token(session_factory):
    client = TestClient(app)
    res = client.post(
        "/auth/register",
        json={"username": "alice", "password": "123456"},
    )

    assert res.status_code == 201
    data = res.json()
    assert data["access_token"]
    assert data["token_type"] == "bearer"


def test_register_duplicate_username_returns_409(session_factory):
    client = TestClient(app)
    payload = {"username": "bob", "password": "123456"}
    client.post("/auth/register", json=payload)

    res = client.post("/auth/register", json=payload)
    assert res.status_code == 409


def test_login_success_and_wrong_password(session_factory):
    client = TestClient(app)
    client.post(
        "/auth/register",
        json={"username": "carol", "password": "123456"},
    )

    ok = client.post(
        "/auth/login",
        json={"username": "carol", "password": "123456"},
    )
    assert ok.status_code == 200
    assert ok.json()["access_token"]

    # 密码错误和用户不存在都返回 401，不泄露用户是否存在
    bad = client.post(
        "/auth/login",
        json={"username": "carol", "password": "wrong"},
    )
    assert bad.status_code == 401


def test_me_requires_valid_token(session_factory):
    client = TestClient(app)
    assert client.get("/auth/me").status_code == 401

    token = client.post(
        "/auth/register",
        json={"username": "dave", "password": "123456"},
    ).json()["access_token"]

    res = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert res.json()["username"] == "dave"
