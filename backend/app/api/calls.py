from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from backend.app.core.dependencies import CallServiceDep, DispatcherUser
from backend.app.core.errors import AppError
from backend.app.schemas.models import (AnalysisRetry, CallCancel, CallCard, CallCreate, CallDetail, CallFinish, CallPage,
                                       CallStatus, Code, ContactEdit, ErrorResponse, FactEdit, TriageEdit)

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


@router.patch("/{call_id}/contact", response_model=CallDetail)
async def edit_contact(call_id: UUID, body: ContactEdit, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.edit_contact(user.id, call_id, body)


@router.patch("/{call_id}/facts/{code}", response_model=CallDetail)
async def edit_fact(call_id: UUID, code: Code, body: FactEdit, user: DispatcherUser, service: CallServiceDep, response: Response, request: Request):
    response.headers["Cache-Control"] = "no-store"
    detail = await service.edit_fact(user.id, call_id, code, body)
    coordinator = getattr(request.app.state, "analysis_coordinator", None)
    if coordinator is not None:
        coordinator.schedule(user.id, call_id)
    return detail


@router.patch("/{call_id}/triage", response_model=CallDetail)
async def confirm_decision(call_id: UUID, body: TriageEdit, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.confirm_decision(user.id, call_id, body)


@router.post("/{call_id}/analysis/retry", response_model=CallDetail)
async def retry_analysis(call_id: UUID, body: AnalysisRetry, user: DispatcherUser, service: CallServiceDep, response: Response, request: Request):
    response.headers["Cache-Control"] = "no-store"
    # Resolve ownership even when the adapter is unavailable.
    await service.get(user.id, call_id)
    coordinator = getattr(request.app.state, "analysis_coordinator", None)
    if coordinator is None:
        raise AppError(503, "ANALYSIS_UNAVAILABLE", "AI-анализ не подключён")
    detail = await service.retry_analysis(user.id, call_id, body)
    if not coordinator.schedule(user.id, call_id):
        raise AppError(503, "ANALYSIS_BUSY", "Очередь анализа занята; сохранённые данные не потеряны", retryable=True)
    return detail


@router.post("/{call_id}/finish", response_model=CallCard)
async def finish(call_id: UUID, body: CallFinish, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.finish(user.id, call_id, body)


@router.get("/{call_id}/card", response_model=CallCard)
async def get_card(call_id: UUID, user: DispatcherUser, service: CallServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.get_card(user.id, call_id)
