from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import ALERT_KIND, ALERT_STATUS

if TYPE_CHECKING:
    from .users import Department, User


class DepartmentAggregate(Base):
    __tablename__ = "department_aggregates"
    __table_args__ = (
        UniqueConstraint("department_id", "measured_at", name="uq_department_aggregates_department_time"),
        CheckConstraint("active_dispatchers >= 0 AND calls_this_shift_total >= 0", name="counts_nonnegative"),
        CheckConstraint("mean_score IS NULL OR mean_score BETWEEN 0 AND 100", name="mean_score_range"),
        CheckConstraint("suppressed OR active_dispatchers >= 5", name="minimum_group"),
        CheckConstraint(
            "(suppressed AND green_count IS NULL AND yellow_count IS NULL AND red_count IS NULL AND unknown_count IS NULL AND mean_score IS NULL) OR "
            "(NOT suppressed AND green_count IS NOT NULL AND yellow_count IS NOT NULL AND red_count IS NOT NULL AND unknown_count IS NOT NULL "
            "AND green_count >= 0 AND yellow_count >= 0 AND red_count >= 0 AND unknown_count >= 0 "
            "AND green_count + yellow_count + red_count + unknown_count = active_dispatchers)", name="privacy_counts"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.id"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    active_dispatchers: Mapped[int] = mapped_column()
    calls_this_shift_total: Mapped[int] = mapped_column()
    green_count: Mapped[int | None] = mapped_column()
    yellow_count: Mapped[int | None] = mapped_column()
    red_count: Mapped[int | None] = mapped_column()
    unknown_count: Mapped[int | None] = mapped_column()
    mean_score: Mapped[float | None] = mapped_column(Float)
    suppressed: Mapped[bool] = mapped_column()
    department: Mapped["Department"] = relationship(lazy="raise")


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("department_id", "kind", "episode_started_at", name="uq_alerts_department_episode"),
        CheckConstraint("(status = 'acknowledged') = (acknowledged_at IS NOT NULL)", name="ack_status"),
        CheckConstraint("(acknowledged_at IS NULL) = (acknowledged_by IS NULL)", name="ack_actor"),
        CheckConstraint("acknowledged_at IS NULL OR acknowledged_at >= created_at", name="ack_time"),
        Index("ix_alerts_department_created", "department_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    episode_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(ALERT_STATUS, server_default="new")
    kind: Mapped[str] = mapped_column(ALERT_KIND, server_default="department_overload")
    message: Mapped[str] = mapped_column(Text)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    department: Mapped["Department"] = relationship(lazy="raise")
    acknowledger: Mapped["User | None"] = relationship("User", lazy="raise")
