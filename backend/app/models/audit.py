from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AuditLog(Base):
    """Minimal metadata. Never persist raw audio, tokens or full medical payloads here."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("revision_before IS NULL OR revision_before >= 0", name="before_nonnegative"),
        CheckConstraint("revision_after IS NULL OR revision_after >= 0", name="after_nonnegative"),
        Index("ix_audit_logs_call_created", "call_id", "created_at"),
        Index("ix_audit_logs_actor_created", "actor_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    call_id: Mapped[UUID | None] = mapped_column(ForeignKey("calls.id"))
    department_id: Mapped[UUID | None] = mapped_column(ForeignKey("departments.id"))
    action: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[UUID | None] = mapped_column()
    fact_code: Mapped[str | None] = mapped_column(String(80))
    reason: Mapped[str | None] = mapped_column(String(500))
    revision_before: Mapped[int | None] = mapped_column()
    revision_after: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
