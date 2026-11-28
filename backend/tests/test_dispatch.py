import asyncio
import os
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import dialect


@pytest.fixture
def dispatch_context(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
        monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    from backend.app import main
    from backend.app.core import dependencies, security
    from backend.app.models import User
    from backend.app.services.auth import AuthService
    from backend.app.services.calls import CallService
    from backend.app.services.shifts import ShiftService

    monkeypatch.setattr(security.settings, "SECRET_KEY", "unit-test-only-not-for-production-1234")
    department = uuid4()
    users = [User(id=uuid4(), department_id=department, role=role, is_active=True, stress_revision=0,
                  login=f"demo{i}", display_name=f"Demo {i}")
             for i, role in enumerate(("dispatcher", "dispatcher", "supervisor"))]
    users_by_id = {u.id: u for u in users}

    class FakeUsers:
        async def get_by_id(self, user_id):
            return users_by_id.get(user_id)

    class FakeDispatch:
        def __init__(self):
            self.audits = []
            self.lock = asyncio.Lock()

        @asynccontextmanager
        async def transaction(self, dispatcher_id, *, write=True):
            async with self.lock:
                yield users_by_id[dispatcher_id]

        def audit(self, user, action, target_id, **kwargs):
            self.audits.append((user.id, action, target_id, kwargs))

    class FakeShifts:
        def __init__(self):
            self.rows = {}

        async def current(self, dispatcher_id):
            return next((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and r.ended_at is None), None)

        async def owned(self, dispatcher_id, shift_id):
            row = self.rows.get(shift_id)
            return row if row is not None and row.dispatcher_id == dispatcher_id else None

        async def add(self, shift):
            shift.id = uuid4()
            self.rows[shift.id] = shift

    class FakeCalls:
        def __init__(self):
            self.rows = {}

        async def active(self, dispatcher_id):
            return next((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and r.status == "active"), None)

        async def owned(self, dispatcher_id, call_id):
            row = self.rows.get(call_id)
            return row if row is not None and row.dispatcher_id == dispatcher_id else None

        async def add(self, call):
            call.id = uuid4()
            self.rows[call.id] = call

        async def page(self, dispatcher_id, limit, offset, status):
            rows = sorted((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and
                           (status is None or r.status == status)), key=lambda r: (r.started_at, r.id), reverse=True)
            return [(row, None) for row in rows[offset:offset+limit]], len(rows)

        async def transcript(self, _call_id):
            return []

        async def facts(self, _call_id):
            return []

        async def assessment(self, _call_id, _revision):
            return None

        async def decision(self, _call_id):
            return None

    dispatch, shifts, calls = FakeDispatch(), FakeShifts(), FakeCalls()
    overrides = {
        dependencies.get_auth_service: lambda: AuthService(FakeUsers()),
        dependencies.get_shift_service: lambda: ShiftService(dispatch, shifts, calls),
        dependencies.get_call_service: lambda: CallService(dispatch, shifts, calls),
    }
    main.app.dependency_overrides.update(overrides)
    headers = [{"Authorization": f"Bearer {security.create_access_token(u.id)[0]}"} for u in users]
    try:
        with TestClient(main.app) as client:
            yield client, headers, users, dispatch
    finally:
        for key in overrides:
            main.app.dependency_overrides.pop(key, None)


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def test_shift_start_end_and_duplicate(dispatch_context):
    client, (owner, _, _), users, dispatch = dispatch_context
    assert client.get("/api/v1/shifts/current", headers=owner).json() is None
    started = client.post("/api/v1/shifts/start", headers=owner)
    assert started.status_code == 201
    shift = started.json()
    assert shift["dispatcher_id"] == str(users[0].id) and shift["ended_at"] is None
    assert client.get("/api/v1/shifts/current", headers=owner).json() == shift
    error(client.post("/api/v1/shifts/start", headers=owner), 409, "SHIFT_ACTIVE")
    ended = client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]})
    assert ended.status_code == 200 and ended.json()["ended_at"] is not None
    error(client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}), 409, "SHIFT_REQUIRED")
    assert client.get("/api/v1/shifts/current", headers=owner).json() is None
    assert [a[1] for a in dispatch.audits] == ["shift.started", "shift.ended"]
    assert users[0].stress_revision == 2


def test_manual_call_lifecycle_and_shift_guard(dispatch_context):
    client, (owner, _, _), _, dispatch = dispatch_context
    error(client.post("/api/v1/calls", headers=owner, json={"source": "manual"}), 409, "SHIFT_REQUIRED")
    shift = client.post("/api/v1/shifts/start", headers=owner).json()
    response = client.post("/api/v1/calls", headers=owner, json={"source": "manual"})
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["speech_status"] == "complete" and detail["revision"] == 0
    assert detail["call"]["confirmed_priority"] is None and detail["suggestion"]["priority"] is None
    assert detail["call"]["shift_id"] == shift["id"]
    call_id = detail["call"]["id"]
    error(client.post("/api/v1/calls", headers=owner, json={"source": "manual"}), 409, "CALL_ACTIVE")
    error(client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}), 409, "CALL_ACTIVE")
    assert client.get(f"/api/v1/calls/{call_id}", headers=owner).json() == detail
    path = f"/api/v1/calls/{call_id}/cancel"
    error(client.post(path, headers=owner, json={"expected_revision": 1, "reason": "Тест"}), 409, "REVISION_CONFLICT")
    cancelled = client.post(path, headers=owner, json={"expected_revision": 0, "reason": "Учебная отмена"})
    assert cancelled.status_code == 200 and cancelled.json()["call"]["status"] == "cancelled"
    assert cancelled.json()["revision"] == 1 and cancelled.json()["call"]["ended_at"] is not None
    error(client.post(path, headers=owner, json={"expected_revision": 1, "reason": "Тест"}), 409, "CALL_NOT_ACTIVE")
    assert client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}).status_code == 200
    assert [a[1] for a in dispatch.audits] == ["shift.started", "call.created", "call.cancelled", "shift.ended"]


def test_ownership_roles_and_pagination(dispatch_context):
    client, (owner, other, supervisor), _, _ = dispatch_context
    error(client.get("/api/v1/shifts/current"), 401, "AUTH_REQUIRED")
    error(client.post("/api/v1/shifts/start", headers=supervisor), 403, "FORBIDDEN")
    error(client.get("/api/v1/calls", headers=supervisor), 403, "FORBIDDEN")
    shift = client.post("/api/v1/shifts/start", headers=owner).json()
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "dual_channel"}).json()
    call_id = detail["call"]["id"]
    assert detail["speech_status"] == "open"
    error(client.post("/api/v1/shifts/end", headers=other, json={"shift_id": shift["id"]}), 404, "NOT_FOUND")
    error(client.get(f"/api/v1/calls/{call_id}", headers=other), 404, "NOT_FOUND")
    error(client.post(f"/api/v1/calls/{call_id}/cancel", headers=other,
                      json={"expected_revision": 0, "reason": "Тест"}), 404, "NOT_FOUND")
    assert client.get("/api/v1/calls", headers=other).json()["total"] == 0
    assert client.get("/api/v1/calls?limit=1&offset=0&status=active", headers=owner).json()["total"] == 1
    assert client.get("/api/v1/calls?limit=1&offset=1", headers=owner).json()["items"] == []
    error(client.get("/api/v1/calls?limit=0", headers=owner), 422, "VALIDATION_ERROR")
    cancelled = client.post(f"/api/v1/calls/{call_id}/cancel", headers=owner,
                            json={"expected_revision": 0, "reason": "Учебная отмена"})
    assert cancelled.json()["speech_status"] == "failed"


def test_dispatch_transaction_commits_and_rolls_back(dispatch_context):
    from backend.app.core.errors import AppError
    from backend.app.repositories.dispatch import DispatchRepository
    _, _, users, _ = dispatch_context
    session = MagicMock()
    session.scalar = AsyncMock(return_value=users[0])
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    repository = DispatchRepository(session)

    async def run():
        async with repository.transaction(users[0].id):
            pass
        with pytest.raises(AppError):
            async with repository.transaction(users[0].id):
                raise AppError(409, "SHIFT_ACTIVE", "Тест")
        async with repository.transaction(users[0].id, write=False):
            pass

    asyncio.run(run())
    assert session.commit.await_count == 2
    assert session.rollback.await_count == 1
    assert "FOR UPDATE" in str(session.scalar.await_args_list[0].args[0].compile(dialect=dialect()))
    assert "FOR SHARE" in str(session.scalar.await_args_list[2].args[0].compile(dialect=dialect()))
