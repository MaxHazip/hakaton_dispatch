import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest


@pytest.mark.parametrize("department_name,login,allowed", [
    ("Витрина СМП (синтетические данные)", "showcase_supervisor", True),
    ("Обычное отделение", "showcase_supervisor", False),
    ("Витрина СМП (синтетические данные)", "other_supervisor", False),
])
def test_demo_roster_is_scoped(monkeypatch, department_name, login, allowed):
    import os
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app.services import demo_roster
    from backend.app.services.dashboard import DashboardService
    service = DashboardService(MagicMock())
    department = SimpleNamespace(id=uuid4(), name=department_name)
    user = SimpleNamespace(id=uuid4(), login=login)
    @asynccontextmanager
    async def supervisor(*args, **kwargs):
        yield user, department
    service.supervisor = supervisor
    mock = AsyncMock(return_value="fixture")
    monkeypatch.setattr(demo_roster, "load_demo_roster", mock)
    result = asyncio.run(service.demo_roster(user.id))
    assert result == ("fixture" if allowed else None)
    if allowed:
        mock.assert_awaited_once_with(service.session, department.id)
    else:
        mock.assert_not_awaited()
