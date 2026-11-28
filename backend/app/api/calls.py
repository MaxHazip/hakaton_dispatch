from uuid import UUID

from fastapi import APIRouter, Query, Response

from backend.app.core.dependencies import CallServiceDep, DispatcherUser
from backend.app.schemas.models import CallCancel, CallCreate, CallDetail, CallPage, CallStatus, ErrorResponse

router = APIRouter(prefix="/api/v1/calls", tags=["Calls"],
                   responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 503)})


@router.post("", status_code=201, response_model=CallDetail)
async def create(body: CallCreate, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.create(user.id, body)


@router.get("", response_model=CallPage)
async def list_calls(user: DispatcherUser, service: CallServiceDep, response: Response,
                     limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                     status: CallStatus | None = None):
    response.headers["Cache-Control"] = "no-store"
    return await service.list(user.id, limit, offset, status)


@router.get("/{call_id}", response_model=CallDetail)
async def get(call_id: UUID, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.get(user.id, call_id)


@router.post("/{call_id}/cancel", response_model=CallDetail)
async def cancel(call_id: UUID, body: CallCancel, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.cancel(user.id, call_id, body)
