from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import ROLE


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (CheckConstraint("dashboard_revision >= 0", name="dashboard_revision_nonnegative"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    dashboard_revision: Mapped[int] = mapped_column(server_default=text("0"))


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("stress_revision >= 0", name="stress_revision_nonnegative"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.id"), index=True)
    login: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(ROLE)
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    stress_revision: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    department: Mapped[Department] = relationship(lazy="raise")
