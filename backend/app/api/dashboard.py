from uuid import UUID

from fastapi import APIRouter, Response

from backend.app.core.dependencies import DashboardServiceDep, SupervisorUser
from backend.app.schemas.models import Alert, AlertPage, Dashboard, ErrorResponse

from backend.app.services.demo_roster import DemoRoster

router = APIRouter(prefix="/api/v1", tags=["Dashboard"], responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 503)})


@router.get("/dashboard/summary", response_model=Dashboard)
async def summary(user: SupervisorUser, service: DashboardServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.dashboard(user.id)


# Isolated showcase extension, not part of the production v1 contract.
@router.get("/dashboard/demo-roster", response_model=DemoRoster | None, include_in_schema=False)
async def demo_roster(user: SupervisorUser, service: DashboardServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.demo_roster(user.id)


@router.get("/alerts", response_model=AlertPage)
async def alerts(user: SupervisorUser, service: DashboardServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.alerts(user.id)


@router.post("/alerts/{alert_id}/ack", response_model=Alert)
async def acknowledge(alert_id: UUID, user: SupervisorUser, service: DashboardServiceDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.acknowledge(user.id, alert_id)
