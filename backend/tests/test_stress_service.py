import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest


def test_personal_history_and_late_result(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app.core.errors import AppError
    from backend.app.schemas.models import StressInput, StressResult, Workload
    from backend.app.services.stress import StressService

    user = SimpleNamespace(id=uuid4(), stress_revision=2)
    shift = SimpleNamespace(id=uuid4(), started_at=datetime.now(UTC)-timedelta(minutes=5))

    class Dispatch:
        @asynccontextmanager
        async def transaction(self, *_args, **_kwargs):
            yield user

    class Shifts:
        async def current(self, _): return shift
        async def owned(self, _, shift_id): return shift if shift_id == shift.id else None

    class Stress:
        rows = []
        async def latest(self, *_): return self.rows[-1] if self.rows else None
        async def history(self, *_): return self.rows
        def add(self, row): self.rows.append(row)

    service = StressService(Dispatch(), Shifts(), Stress())
    data = StressInput(dispatcher_id=user.id, workload=Workload(shift_id=shift.id, measured_at=datetime.now(UTC),
        shift_elapsed_seconds=300, calls_last_60m=0, calls_this_shift=0, active_call_seconds=0, high_priority_calls_last_60m=0))
    result = StressResult(status="unavailable", score=None, zone="unknown", method_version="test", quality="unavailable")

    async def scenario():
        assert (await service.current(user.id)).current is None
        assert await service.record(data, result)
        assert not await service.record(data, result)
        current = await service.current(user.id)
        assert current.revision == 3 and current.current.result.score is None
        assert len((await service.history(user.id, shift.id)).points) == 1
        with pytest.raises(AppError) as exc:
            await service.history(user.id, uuid4())
        assert exc.value.status_code == 404
    asyncio.run(scenario())
