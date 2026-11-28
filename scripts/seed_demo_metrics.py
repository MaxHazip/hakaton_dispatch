import argparse
import asyncio

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy import select

from backend.app.core.database import (
    async_session_maker,
    engine,
)
from backend.app.core.security import hash_password
from backend.app.models import (
    Alert,
    Department,
    DepartmentAggregate,
    Shift,
    StressAssessment,
    User,
)
from backend.app.repositories.dashboard import (
    DashboardRepository,
)
from backend.app.services.aggregates import (
    bucket_time,
    episode_start,
    summarize,
)


DEPARTMENT_NAME = "Синтетическое учебное подразделение"

METHOD_VERSION = "synthetic-fixture-v1"

SCORES = [
    [15, 20, 25, 30, 35],
    [20, 24, 29, 34, 38],
    [25, 28, 35, 54, 57],
    [30, 35, 55, 59, 62],
    [50, 55, 60, 75, 80],
    [58, 62, 65, 81, 86],
]


def get_zone(score: float) -> str:
    if score >= 70:
        return "red"

    if score >= 40:
        return "yellow"

    return "green"


async def seed_metrics():
    now = bucket_time(datetime.now(UTC))

    timestamps = [
        now - timedelta(minutes=5 * offset)
        for offset in range(5, -1, -1)
    ]

    credentials = []

    async with async_session_maker.begin() as session:

        existing = await session.scalar(
            select(Department).where(
                Department.name == DEPARTMENT_NAME
            )
        )

        if existing is not None:
            raise RuntimeError(
                "Учебное подразделение уже существует. "
                "Повторное заполнение запрещено."
            )

        department = Department(
            name=DEPARTMENT_NAME,
        )

        session.add(department)
        await session.flush()

        dispatchers = []
        shifts = []

        for i in range(1, 7):

            role = (
                "dispatcher"
                if i <= 5
                else "supervisor"
            )

            login = (
                f"metrics_dispatcher{i}"
                if i <= 5
                else "metrics_supervisor"
            )

            password = token_urlsafe(18)

            user = User(
                department_id=department.id,
                login=login,
                display_name=(
                    f"Учебный диспетчер {i}"
                    if i <= 5
                    else "Учебный супервайзер"
                ),
                role=role,
                password_hash=await asyncio.to_thread(
                    hash_password,
                    password,
                ),
            )

            session.add(user)
            await session.flush()

            credentials.append((login, password))

            if role == "dispatcher":

                shift = Shift(
                    dispatcher_id=user.id,
                    started_at=now - timedelta(hours=1),
                )

                session.add(shift)
                await session.flush()

                dispatchers.append(user)
                shifts.append(shift)

        # Создаём синтетическую историю измерений.
        for revision, (measured_at, scores) in enumerate(
            zip(timestamps, SCORES),
            start=1,
        ):

            for user, shift, score in zip(
                dispatchers,
                shifts,
                scores,
            ):

                user.stress_revision = revision

                assessment = StressAssessment(
                    dispatcher_id=user.id,
                    shift_id=shift.id,
                    measured_at=measured_at,
                    revision=revision,
                    status="ready",
                    score=float(score),
                    zone=get_zone(score),
                    quality="unavailable",
                    method_version=METHOD_VERSION,
                    factors=[
                        {
                            "code": "synthetic_fixture",
                            "contribution": float(score),
                            "explanation": (
                                "Искусственное учебное значение "
                                "для проверки интерфейса."
                            ),
                        }
                    ],
                )

                session.add(assessment)

        await session.flush()

        # Используем существующий механизм агрегации.
        repo = DashboardRepository(session)
        summaries = []
        alert_created = False

        for measured_at in timestamps:

            observations, calls = await repo.observations(
                department.id,
                measured_at,
            )

            summary = summarize(
                department.id,
                measured_at,
                observations,
                calls,
                previous_count=(
                    summaries[-1].active_dispatchers
                    if summaries
                    else None
                ),
            )

            session.add(
                DepartmentAggregate(
                    **summary.model_dump()
                )
            )

            episode = episode_start(
                summary,
                reversed(summaries),
            )

            if episode is not None and not alert_created:

                session.add(
                    Alert(
                        department_id=department.id,
                        episode_started_at=episode,
                        created_at=measured_at,
                        status="new",
                        kind="department_overload",
                        message=(
                            "Синтетическое учебное оповещение "
                            "для проверки интерфейса."
                        ),
                    )
                )

                alert_created = True

            summaries.append(summary)

        department.dashboard_revision = len(summaries)

    # Выводим пароли только после успешного коммита.
    print("Synthetic metrics created successfully.")

    print(f"Dispatchers: {len(dispatchers)}")
    print(f"Stress assessments: {len(SCORES) * 5}")
    print(f"Aggregates: {len(summaries)}")
    print(f"Alert created: {alert_created}")

    print("\nSynthetic account credentials:")

    for login, password in credentials:
        print(f"{login}: {password}")


async def main():
    try:
        await seed_metrics()
    finally:
        await engine.dispose()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--demo",
        action="store_true",
    )

    args = parser.parse_args()

    if not args.demo:
        parser.error(
            "Use --demo only with a synthetic database"
        )

    asyncio.run(main())
