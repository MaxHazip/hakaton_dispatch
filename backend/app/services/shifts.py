from datetime import UTC, datetime
from uuid import UUID

from backend.app.core.errors import AppError
from backend.app.models import Shift
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import Shift as ShiftDTO


def shift_dto(shift: Shift) -> ShiftDTO:
    return ShiftDTO.model_validate(shift, from_attributes=True)


class ShiftService:
    def __init__(self, dispatch: DispatchRepository, shifts: ShiftRepository, calls: CallRepository):
        self.dispatch, self.shifts, self.calls = dispatch, shifts, calls

    async def current(self, dispatcher_id: UUID) -> ShiftDTO | None:
        async with self.dispatch.transaction(dispatcher_id, write=False):
            shift = await self.shifts.current(dispatcher_id)
            return shift_dto(shift) if shift else None

    async def start(self, dispatcher_id: UUID) -> ShiftDTO:
        async with self.dispatch.transaction(dispatcher_id) as user:
            if await self.shifts.current(dispatcher_id):
                raise AppError(409, "SHIFT_ACTIVE", "Смена уже открыта")
            shift = Shift(dispatcher_id=dispatcher_id, started_at=datetime.now(UTC))
            await self.shifts.add(shift)
            user.stress_revision += 1
            self.dispatch.audit(user, "shift.started", shift.id)
            return shift_dto(shift)

    async def end(self, dispatcher_id: UUID, shift_id: UUID) -> ShiftDTO:
        async with self.dispatch.transaction(dispatcher_id) as user:
            shift = await self.shifts.owned(dispatcher_id, shift_id)
            if shift is None:
                raise AppError(404, "NOT_FOUND", "Смена не найдена")
            if shift.ended_at is not None:
                raise AppError(409, "SHIFT_REQUIRED", "Смена уже завершена")
            if await self.calls.active(dispatcher_id):
                raise AppError(409, "CALL_ACTIVE", "Завершите активный вызов перед закрытием смены")
            shift.ended_at = max(datetime.now(UTC), shift.started_at)
            user.stress_revision += 1
            self.dispatch.audit(user, "shift.ended", shift.id)
            return shift_dto(shift)
