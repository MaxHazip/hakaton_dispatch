import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

TEST_PASSWORD = "synthetic-demo-password"


@pytest.fixture
def auth_context(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
        monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    from backend.app import main
    from backend.app.core import dependencies, security
    from backend.app.models import User
    from backend.app.services.auth import AuthService

    monkeypatch.setattr(security.settings, "SECRET_KEY", "unit-test-only-not-for-production-1234")
    monkeypatch.setattr(security.settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 60)

    user = User(id=uuid4(), department_id=uuid4(), login="dispatcher1", display_name="Диспетчер 1",
                role="dispatcher", password_hash=security.hash_password(TEST_PASSWORD), is_active=True)

    class FakeUsers:
        async def get_by_login(self, login):
            return user if user.login == login else None

        async def get_by_id(self, user_id):
            return user if user.id == user_id else None

    main.app.dependency_overrides[dependencies.get_auth_service] = lambda: AuthService(FakeUsers())
    try:
        with TestClient(main.app) as client:
            yield client, user, security, dependencies
    finally:
        main.app.dependency_overrides.pop(dependencies.get_auth_service, None)


def login(client):
    return client.post("/api/v1/auth/login", json={"login": "dispatcher1", "password": TEST_PASSWORD})


def test_login_and_me(auth_context):
    client, user, security, _ = auth_context
    response = login(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["token_type"] == "bearer" and data["expires_in"] == 3600
    assert security.decode_access_token(data["access_token"]) == user.id
    assert data["user"] == {"id": str(user.id), "display_name": user.display_name,
                            "role": user.role, "department_id": str(user.department_id)}
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200 and me.json() == data["user"]
    assert me.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("username,password", [("unknown", TEST_PASSWORD), ("dispatcher1", "wrong-password")])
def test_invalid_credentials(auth_context, username, password):
    client, *_ = auth_context
    response = client.post("/api/v1/auth/login", json={"login": username, "password": password})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert response.headers["www-authenticate"] == "Bearer"


def test_validation_does_not_echo_password(auth_context):
    client, *_ = auth_context
    password = "x" * 257
    response = client.post("/api/v1/auth/login", json={"login": "", "password": password})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert {d["path"] for d in response.json()["error"]["details"]} == {"login", "password"}
    assert password not in response.text


def test_missing_or_invalid_token(auth_context):
    client, *_ = auth_context
    for headers in ({}, {"Authorization": "Bearer invalid-token"}):
        response = client.get("/api/v1/users/me", headers=headers)
        assert response.status_code == 401 and response.json()["error"]["code"] == "AUTH_REQUIRED"


def test_expired_token(auth_context):
    client, user, security, _ = auth_context
    import jwt
    now = datetime.now(UTC)
    token = jwt.encode({"sub": str(user.id), "iat": now - timedelta(hours=2), "exp": now - timedelta(hours=1),
                        "iss": security.ISSUER, "aud": security.AUDIENCE, "type": "access"},
                       security.settings.SECRET_KEY, algorithm=security.ALGORITHM)
    response = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401 and response.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_disabled_user_denied_and_roles_read_from_db(auth_context):
    client, user, _, dependencies = auth_context
    token = login(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    user.role = "supervisor"
    response = client.get("/api/v1/users/me", headers=headers)
    assert response.json()["role"] == "supervisor"
    from backend.app.core.errors import AppError
    with pytest.raises(AppError) as exc:
        asyncio.run(dependencies.require_roles("dispatcher")(user))
    assert exc.value.status_code == 403
    user.is_active = False
    assert client.get("/api/v1/users/me", headers=headers).status_code == 401
    assert login(client).json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_demo_roster(auth_context):
    from backend.app.seed_demo import DEMO_USERS
    assert len(DEMO_USERS) == 6
    assert len({login for login, _, _ in DEMO_USERS}) == 6
    assert sum(role == "dispatcher" for _, _, role in DEMO_USERS) == 5
    assert sum(role == "supervisor" for _, _, role in DEMO_USERS) == 1


def test_seed_creates_hashes_and_skips_existing_accounts(auth_context):
    from unittest.mock import AsyncMock, MagicMock
    from sqlalchemy.dialects.postgresql import dialect
    from backend.app.models import Department, User
    from backend.app.seed_demo import DEMO_USERS, seed_demo
    from backend.app.core.security import verify_password

    department = Department(id=uuid4(), name="Демонстрационное отделение")
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[department] + [None] * 6)
    result = MagicMock()
    result.scalar_one_or_none.return_value = uuid4()
    session.execute = AsyncMock(return_value=result)
    created = asyncio.run(seed_demo(session))
    assert len(created) == 6 and len({c.password for c in created}) == 6
    inserts = session.execute.await_args_list[1:]
    for call, credential in zip(inserts, created):
        params = call.args[0].compile(dialect=dialect()).params
        assert params["login"] == credential.login
        assert verify_password(credential.password, params["password_hash"])

    session.scalar.side_effect = [department] + [User(id=uuid4(), department_id=department.id, login=login,
                                                      role=role, display_name=name, is_active=True)
                                                   for login, name, role in DEMO_USERS]
    session.execute.reset_mock()
    assert asyncio.run(seed_demo(session)) == []
    assert session.execute.await_count == 1  # Only the idempotent department insert.

    existing = [User(id=uuid4(), department_id=department.id, login=login,
                     role=role, display_name=name, is_active=True, password_hash="old")
                for login, name, role in DEMO_USERS]
    session.scalar.side_effect = [department] + existing
    reset = asyncio.run(seed_demo(session, reset_passwords=True))
    assert len(reset) == 6
    assert all(verify_password(cred.password, user.password_hash) for cred, user in zip(reset, existing))


def test_password_hash_and_invalid_hash(auth_context):
    _, _, security, _ = auth_context
    password_hash = security.hash_password(TEST_PASSWORD)
    assert password_hash != TEST_PASSWORD
    assert security.verify_password(TEST_PASSWORD, password_hash)
    assert not security.verify_password(TEST_PASSWORD, "not-a-hash")


def test_database_failure_uses_contract(auth_context):
    client, _, _, dependencies = auth_context
    from backend.app import main
    from backend.app.services.auth import AuthService

    class UnavailableUsers:
        async def get_by_login(self, _login):
            raise OSError("internal DB details must not be returned")

    main.app.dependency_overrides[dependencies.get_auth_service] = lambda: AuthService(UnavailableUsers())
    response = login(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert "internal DB details" not in response.text
