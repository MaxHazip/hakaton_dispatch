from uuid import UUID

from fastapi import APIRouter, Response

from backend.app.core.dependencies import DispatcherUser, StressServiceDep
from backend.app.schemas.models import ErrorResponse, PersonalStress, StressHistory

router = APIRouter(prefix="/api/v1/stress", tags=["Stress"], responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 503)})


@router.get("/me", response_model=PersonalStress)
async def current(user: DispatcherUser, service: StressServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.current(user.id)


@router.get("/me/history", response_model=StressHistory)
async def history(shift_id: UUID, user: DispatcherUser, service: StressServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.history(user.id, shift_id)
