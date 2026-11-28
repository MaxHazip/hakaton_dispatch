from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKeyConstraint, UniqueConstraint, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import QUALITY, STRESS_STATUS, STRESS_ZONE

if TYPE_CHECKING:
    from .shifts import Shift


class StressAssessment(Base):
    """Experimental workload result, not an employee medical diagnosis."""

    __tablename__ = "stress_assessments"
    __table_args__ = (
        ForeignKeyConstraint(["shift_id", "dispatcher_id"], ["shifts.id", "shifts.dispatcher_id"], name="fk_stress_assessments_shift_dispatcher"),
        UniqueConstraint("shift_id", "measured_at", name="uq_stress_assessments_shift_time"),
        UniqueConstraint("dispatcher_id", "revision", name="uq_stress_assessments_dispatcher_revision"),
        CheckConstraint("revision > 0", name="revision_positive"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("(status = 'ready' AND score IS NOT NULL AND zone <> 'unknown') OR (status <> 'ready' AND score IS NULL AND zone = 'unknown')", name="score_status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    shift_id: Mapped[UUID] = mapped_column()
    dispatcher_id: Mapped[UUID] = mapped_column()
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(STRESS_STATUS)
    score: Mapped[float | None] = mapped_column(Float)
    zone: Mapped[str] = mapped_column(STRESS_ZONE)
    factors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    method_version: Mapped[str] = mapped_column(Text)
    quality: Mapped[str] = mapped_column(QUALITY)
    shift: Mapped["Shift"] = relationship(lazy="raise")
