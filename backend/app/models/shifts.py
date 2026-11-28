from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .users import User


class Shift(Base):
    __tablename__ = "shifts"
    __table_args__ = (
        UniqueConstraint("id", "dispatcher_id", name="uq_shifts_id_dispatcher"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="time_order"),
        Index("uq_shifts_active_dispatcher", "dispatcher_id", unique=True, postgresql_where=text("ended_at IS NULL")),
        Index("ix_shifts_dispatcher_started", "dispatcher_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    dispatcher_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatcher: Mapped["User"] = relationship(lazy="raise")
