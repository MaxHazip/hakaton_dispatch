import asyncio
from datetime import UTC, datetime
from uuid import UUID

from backend.app.core.errors import AppError
from backend.app.ai.ports import StressPort
from backend.app.models import StressAssessment
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.repositories.stress import StressRepository
from backend.app.schemas.models import PersonalStress, StressHistory, StressInput, StressPoint, StressResult


def point(row) -> StressPoint:
    return StressPoint(measured_at=row.measured_at, result=StressResult.model_validate(row, from_attributes=True))


class StressService:
    def __init__(self, dispatch: DispatchRepository, shifts: ShiftRepository, stress: StressRepository):
        self.dispatch, self.shifts, self.stress = dispatch, shifts, stress

    async def current(self, dispatcher_id: UUID) -> PersonalStress:
        async with self.dispatch.transaction(dispatcher_id, write=False) as user:
            shift = await self.shifts.current(dispatcher_id)
            row = await self.stress.latest(dispatcher_id, shift.id) if shift else None
            return PersonalStress(shift_id=shift.id if shift else None, current=point(row) if row else None,
                                  revision=user.stress_revision)

    async def history(self, dispatcher_id: UUID, shift_id: UUID) -> StressHistory:
        async with self.dispatch.transaction(dispatcher_id, write=False):
            if await self.shifts.owned(dispatcher_id, shift_id) is None:
                raise AppError(404, "NOT_FOUND", "Смена не найдена")
            rows = await self.stress.history(dispatcher_id, shift_id)
            return StressHistory(shift_id=shift_id, points=[point(row) for row in rows])

    async def build_input(self, dispatcher_id: UUID, acoustics=None) -> StressInput | None:
        """Read workload and optional synthetic replay features under the dispatcher lock."""
        async with self.dispatch.transaction(dispatcher_id, write=False):
            shift = await self.shifts.current(dispatcher_id)
            if shift is None:
                return None
            features = None
            if acoustics is not None:
                call_id = await self.stress.active_demo_call(dispatcher_id, shift.id)
                if call_id is not None:
                    features = acoustics.get(dispatcher_id, shift.id, call_id)
            return StressInput(dispatcher_id=dispatcher_id, workload=await self.stress.workload(dispatcher_id, shift, datetime.now(UTC)), acoustics=features)

    async def record(self, input_data: StressInput, result: StressResult) -> bool:
        """Internal AI boundary; reject stale results, never accept a score from public REST."""
        result = StressResult.model_validate(result.model_dump())
        if result.status == "ready" and not result.factors:
            raise ValueError("Ready result requires an explanation")
        async with self.dispatch.transaction(input_data.dispatcher_id) as user:
            shift = await self.shifts.current(user.id)
            measured_at = input_data.workload.measured_at
            if shift is None or shift.id != input_data.workload.shift_id or not shift.started_at <= measured_at <= datetime.now(UTC):
                return False
            latest = await self.stress.latest(user.id, shift.id)
            if latest is not None and latest.measured_at >= measured_at:
                return False
            user.stress_revision += 1
            self.stress.add(StressAssessment(shift_id=shift.id, dispatcher_id=user.id, measured_at=measured_at,
                revision=user.stress_revision, **result.model_dump(mode="json")))
            return True

    async def measure(self, dispatcher_id: UUID, port: StressPort, acoustics=None, timeout: float = 5) -> bool:
        data = await self.build_input(dispatcher_id, acoustics)
        if data is None:
            return False
        # No DB transaction held while external AI is running.
        try:
            async with asyncio.timeout(timeout):
                result = await port.analyze(data.model_copy(deep=True))
            result = StressResult.model_validate(result.model_dump())
            if result.status == "ready" and not result.factors:
                raise ValueError("Ready result requires an explanation")
        except Exception:
            result = StressResult(status="unavailable", score=None, zone="unknown",
                                  method_version="adapter-unavailable", quality="unavailable")
        return await self.record(data, result)
