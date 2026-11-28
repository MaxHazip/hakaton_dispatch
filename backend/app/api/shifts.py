from fastapi import APIRouter, Response

from backend.app.core.dependencies import DispatcherUser, ShiftServiceDep
from backend.app.schemas.models import ErrorResponse, Shift, ShiftEnd

router = APIRouter(prefix="/api/v1/shifts", tags=["Shifts"],
                   responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 503)})


@router.get("/current", response_model=Shift | None)
async def current(user: DispatcherUser, service: ShiftServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.current(user.id)


@router.post("/start", status_code=201, response_model=Shift)
async def start(user: DispatcherUser, service: ShiftServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.start(user.id)


@router.post("/end", response_model=Shift)
async def end(body: ShiftEnd, user: DispatcherUser, service: ShiftServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.end(user.id, body.shift_id)
