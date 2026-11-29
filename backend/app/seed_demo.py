"""Explicit, repeatable seeding of synthetic hackathon accounts only."""
import argparse
import asyncio
from dataclasses import dataclass, field
from secrets import token_urlsafe

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import async_session_maker, engine
from backend.app.core.security import hash_password
from backend.app.models import Department, User

DEPARTMENT_NAME = "Демонстрационное отделение"
DEMO_USERS = tuple((f"dispatcher{i}", f"Диспетчер {i}", "dispatcher") for i in range(1, 6)) + (
    ("supervisor", "Руководитель", "supervisor"),
)


@dataclass(frozen=True)
class DemoCredential:
    login: str
    password: str = field(repr=False)


async def seed_demo(session: AsyncSession, *, reset_passwords: bool = False) -> list[DemoCredential]:
    """Caller owns the transaction; existing credentials change only by explicit opt-in."""
    await session.execute(insert(Department).values(name=DEPARTMENT_NAME).on_conflict_do_nothing(index_elements=[Department.name]))
    department = await session.scalar(select(Department).where(Department.name == DEPARTMENT_NAME))
    if department is None:
        raise RuntimeError("Demo department was not created")

    created = []
    for login, display_name, role in DEMO_USERS:
        existing = await session.scalar(select(User).where(User.login == login))
        if existing is None:
            password = token_urlsafe(18)
            result = await session.execute(
                insert(User).values(department_id=department.id, login=login, display_name=display_name,
                                    role=role, password_hash=await asyncio.to_thread(hash_password, password))
                .on_conflict_do_nothing(index_elements=[User.login]).returning(User.id)
            )
            if result.scalar_one_or_none() is not None:
                created.append(DemoCredential(login, password))
                continue
            existing = await session.scalar(select(User).where(User.login == login))
        if existing is None or existing.department_id != department.id or existing.role != role:
            raise RuntimeError(f"Demo login {login} is already assigned to a different account")
        if reset_passwords:
            password = token_urlsafe(18)
            existing.password_hash = await asyncio.to_thread(hash_password, password)
            created.append(DemoCredential(login, password))
    return created


async def main(reset_passwords: bool = False) -> None:
    try:
        async with async_session_maker.begin() as session:
            created = await seed_demo(session, reset_passwords=reset_passwords)
        if created:
            print("Synthetic account credentials (passwords shown once; store securely):")
            for credential in created:
                print(f"{credential.login}: {credential.password}")
        else:
            print("Demo accounts already exist; no passwords changed.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Confirm this is a local synthetic demo database")
    parser.add_argument("--reset-passwords", action="store_true", help="Explicitly rotate credentials for all synthetic demo accounts")
    args = parser.parse_args()
    if not args.demo:
        parser.error("Use --demo only for a synthetic demonstration database")
    asyncio.run(main(args.reset_passwords))
