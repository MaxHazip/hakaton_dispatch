from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models import Shift


class ShiftRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def current(self, dispatcher_id: UUID) -> Shift | None:
        return await self.session.scalar(select(Shift).where(
            Shift.dispatcher_id == dispatcher_id, Shift.ended_at.is_(None)))

    async def owned(self, dispatcher_id: UUID, shift_id: UUID) -> Shift | None:
        return await self.session.scalar(select(Shift).where(Shift.id == shift_id, Shift.dispatcher_id == dispatcher_id))

    async def add(self, shift: Shift) -> None:
        self.session.add(shift)
        await self.session.flush()
