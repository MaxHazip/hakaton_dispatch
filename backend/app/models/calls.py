from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import CALL_SOURCE, CALL_STATUS, SPEECH_STATUS

if TYPE_CHECKING:
    from .shifts import Shift


class Call(Base):
    __tablename__ = "calls"
    __table_args__ = (
        ForeignKeyConstraint(["shift_id", "dispatcher_id"], ["shifts.id", "shifts.dispatcher_id"], name="fk_calls_shift_dispatcher"),
        CheckConstraint("(status = 'active') = (ended_at IS NULL)", name="status_end_time"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="time_order"),
        CheckConstraint("revision >= 0 AND transcript_revision >= 0 AND analysis_revision >= 0 AND analysis_input_revision >= 0", name="revisions_nonnegative"),
        CheckConstraint("analyzed_transcript_revision IS NULL OR analyzed_transcript_revision BETWEEN 0 AND transcript_revision", name="analyzed_transcript_revision"),
        CheckConstraint("analyzed_input_revision IS NULL OR analyzed_input_revision BETWEEN 0 AND analysis_input_revision", name="analyzed_input_revision"),
        Index("uq_calls_active_dispatcher", "dispatcher_id", unique=True, postgresql_where=text("status = 'active'")),
        Index("ix_calls_dispatcher_started", "dispatcher_id", "started_at", "id"),
        Index("ix_calls_shift_started", "shift_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    shift_id: Mapped[UUID] = mapped_column()
    dispatcher_id: Mapped[UUID] = mapped_column()
    status: Mapped[str] = mapped_column(CALL_STATUS, server_default="active")
    source: Mapped[str] = mapped_column(CALL_SOURCE, server_default="demo_replay")
    speech_status: Mapped[str] = mapped_column(SPEECH_STATUS, server_default="open")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    callback_phone: Mapped[str | None] = mapped_column(String(32))
    location: Mapped[str | None] = mapped_column(String(500))
    revision: Mapped[int] = mapped_column(server_default=text("0"))
    transcript_revision: Mapped[int] = mapped_column(server_default=text("0"))
    analysis_revision: Mapped[int] = mapped_column(server_default=text("0"))
    analysis_input_revision: Mapped[int] = mapped_column(server_default=text("0"))
    analyzed_transcript_revision: Mapped[int | None] = mapped_column()
    analyzed_input_revision: Mapped[int | None] = mapped_column()
    shift: Mapped["Shift"] = relationship(lazy="raise")
