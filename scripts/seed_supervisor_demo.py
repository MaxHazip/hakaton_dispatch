"""Create a separate, clearly synthetic supervisor showcase. Run once on demo DB."""
import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy import select

from backend.app.core.database import async_session_maker, engine
from backend.app.core.security import hash_password
from backend.app.models import Alert, Department, DepartmentAggregate, Shift, StressAssessment, User
from backend.app.repositories.dashboard import DashboardRepository
from backend.app.services.aggregates import bucket_time, episode_start, summarize
from backend.app.services.demo_roster import DEMO_DEPARTMENT, DEMO_LOGINS, DEMO_SUPERVISOR, FIXTURE_METHOD

SCORES = (
    (15, 20, 25, 30, 35),
    (20, 24, 29, 34, 38),
    (25, 28, 35, 54, 57),
    (30, 35, 55, 59, 62),
    (50, 55, 60, 75, 80),
    (58, 62, 65, 81, 86),
)
NAMES = ("Анна Сергеевна", "Дмитрий Андреевич", "Мария Викторовна", "Алексей Игоревич", "Елена Павловна")


def zone(score):
    return "red" if score >= 70 else "yellow" if score >= 40 else "green"


async def seed():
    now = bucket_time(datetime.now(UTC))
    times = [now - timedelta(minutes=5 * offset) for offset in range(5, -1, -1)]
    credentials = []
    async with async_session_maker.begin() as session:
        if await session.scalar(select(Department.id).where(Department.name == DEMO_DEPARTMENT)):
            raise RuntimeError("Showcase already exists; existing records and passwords were not changed.")
        department = Department(name=DEMO_DEPARTMENT)
        session.add(department)
        await session.flush()
        users, shifts = [], []
        for login, name in zip((*DEMO_LOGINS, DEMO_SUPERVISOR), (*NAMES, "Учебный супервайзер"), strict=True):
            password = token_urlsafe(18)
            user = User(department_id=department.id, login=login, display_name=name,
                        role="supervisor" if login == DEMO_SUPERVISOR else "dispatcher",
                        password_hash=await asyncio.to_thread(hash_password, password))
            session.add(user)
            await session.flush()
            credentials.append((login, password))
            if login != DEMO_SUPERVISOR:
                shift = Shift(dispatcher_id=user.id, started_at=now - timedelta(hours=1))
                session.add(shift)
                await session.flush()
                users.append(user)
                shifts.append(shift)
        for revision, (at, scores) in enumerate(zip(times, SCORES, strict=True), 1):
            for user, shift, score in zip(users, shifts, scores, strict=True):
                user.stress_revision = revision
                session.add(StressAssessment(
                    dispatcher_id=user.id, shift_id=shift.id, measured_at=at, revision=revision,
                    status="ready", score=float(score), zone=zone(score), quality="unavailable",
                    method_version=FIXTURE_METHOD, factors=[{
                        "code": "synthetic_fixture", "contribution": float(score),
                        "explanation": "Синтетическое значение для проверки интерфейса, не результат анализа речи."
                    }]))
        await session.flush()
        repo = DashboardRepository(session)
        history = []
        alert_created = False
        for at in times:
            observations, calls = await repo.observations(department.id, at)
            summary = summarize(department.id, at, observations, calls,
                                history[-1].active_dispatchers if history else None)
            session.add(DepartmentAggregate(**summary.model_dump()))
            episode = episode_start(summary, reversed(history))
            if episode is not None and not alert_created:
                session.add(Alert(department_id=department.id, episode_started_at=episode, created_at=at,
                                  status="new", kind="department_overload",
                                  message="Синтетическое учебное оповещение: проверка интерфейса."))
                alert_created = True
            history.append(summary)
        department.dashboard_revision = len(history)
    print("Created 5 fictional dispatchers, 30 measurements, 6 aggregates; alert:", alert_created)
    print("Synthetic showcase credentials (store locally):")
    for login, password in credentials:
        print(f"{login}: {password}")


async def main():
    try:
        await seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    if not args.demo:
        parser.error("Use --demo only on the synthetic local database.")
    asyncio.run(main())
