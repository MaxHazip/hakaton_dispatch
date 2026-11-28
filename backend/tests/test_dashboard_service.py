import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest


def configure(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")


def test_alert_ack_is_idempotent_and_scoped(monkeypatch):
    configure(monkeypatch)
    from backend.app.core.errors import AppError
    from backend.app.services.dashboard import DashboardService
    department = SimpleNamespace(id=uuid4(), dashboard_revision=4)
    user = SimpleNamespace(id=uuid4())
    row = SimpleNamespace(id=uuid4(), department_id=department.id, created_at=datetime.now(UTC),
        status="new", kind="department_overload", message="Учебный групповой сигнал", acknowledged_at=None, acknowledged_by=None)
    session = MagicMock()
    service = DashboardService(session)

    @asynccontextmanager
    async def supervisor(*_, **__):
        yield user, department
    service.supervisor = supervisor
    service.repo.alert = AsyncMock(side_effect=lambda dep, aid: row if dep == department.id and aid == row.id else None)

    async def scenario():
        first = await service.acknowledge(user.id, row.id)
        second = await service.acknowledge(user.id, row.id)
        assert first == second and first.status == "acknowledged"
        assert department.dashboard_revision == 5
        assert row.acknowledged_by == user.id
        assert session.add.call_count == 1
        with pytest.raises(AppError) as exc:
            await service.acknowledge(user.id, uuid4())
        assert exc.value.status_code == 404
    asyncio.run(scenario())


def test_bucket_publish_once_and_alert_dedup(monkeypatch):
    configure(monkeypatch)
    from backend.app.models import Alert, DepartmentAggregate
    from backend.app.services.aggregates import summarize
    from backend.app.services.dashboard import DashboardService
    department = SimpleNamespace(id=uuid4(), dashboard_revision=0)
    at = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    observations = [('green', 20)] * 3 + [('red', 80)] * 2
    session = MagicMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    service = DashboardService(session)
    service.repo.department = AsyncMock(return_value=department)
    first = summarize(department.id, at, observations, 4)
    second = summarize(department.id, at + timedelta(minutes=5), observations, 5)
    service.repo.latest = AsyncMock(side_effect=[first, second, second])
    service.repo.observations = AsyncMock(return_value=(observations, 5))
    service.repo.previous = AsyncMock(side_effect=[[first], [second, first]])
    service.repo.episode = AsyncMock(side_effect=[None, object()])

    async def scenario():
        assert await service.publish_bucket(department.id, second.measured_at)
        assert not await service.publish_bucket(department.id, second.measured_at)
        assert await service.publish_bucket(department.id, at + timedelta(minutes=10))
        rows = [c.args[0] for c in session.add.call_args_list]
        assert sum(isinstance(row, DepartmentAggregate) for row in rows) == 2
        alerts = [row for row in rows if isinstance(row, Alert)]
        assert len(alerts) == 1 and alerts[0].episode_started_at == at
        assert department.dashboard_revision == 2
    asyncio.run(scenario())


def test_role_isolation_rest(monkeypatch):
    configure(monkeypatch)
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.core import dependencies
    user = SimpleNamespace(id=uuid4(), role="dispatcher")
    app.dependency_overrides[dependencies.get_current_user] = lambda: user
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/dashboard/summary").status_code == 403
            assert client.get("/api/v1/alerts").status_code == 403
            user.role = "supervisor"
            assert client.get("/api/v1/stress/me").status_code == 403
            assert client.get(f"/api/v1/stress/me/history?shift_id={uuid4()}").status_code == 403
    finally:
        app.dependency_overrides.pop(dependencies.get_current_user, None)
