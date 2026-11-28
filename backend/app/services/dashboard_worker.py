import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select

from backend.app.core.database import async_session_maker
from backend.app.models import Department
from backend.app.services.dashboard import DashboardService
from backend.app.services.demo_roster import DEMO_DEPARTMENT

logger = logging.getLogger(__name__)


async def aggregate_once():
    async with async_session_maker() as session:
        ids = (await session.scalars(select(Department.id).where(Department.name != DEMO_DEPARTMENT))).all()
    now = datetime.now(UTC)
    for department_id in ids:
        async with async_session_maker() as session:
            await DashboardService(session).publish_bucket(department_id, now)


async def aggregate_loop():
    while True:
        try:
            await aggregate_once()
        except Exception as exc:
            # The next tick retries; do not log private measurements.
            logger.warning("Department aggregation failed: %s", type(exc).__name__)
        await asyncio.sleep(15)
