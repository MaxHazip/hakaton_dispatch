from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import SPEAKER

if TYPE_CHECKING:
    from .calls import Call


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        CheckConstraint("start_ms >= 0 AND end_ms > start_ms", name="valid_interval"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint("length(text) > 0", name="nonempty_text"),
        Index("ix_transcript_segments_call_start", "call_id", "start_ms", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID] = mapped_column(ForeignKey("calls.id"))
    speaker: Mapped[str] = mapped_column(SPEAKER)
    text: Mapped[str] = mapped_column(String(4000))
    start_ms: Mapped[int] = mapped_column()
    end_ms: Mapped[int] = mapped_column()
    confidence: Mapped[float | None] = mapped_column(Float)
    call: Mapped["Call"] = relationship(lazy="raise")
