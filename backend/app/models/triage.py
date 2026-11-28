from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base
from .enums import ANALYSIS_STATUS, FACT_SOURCE, FACT_STATUS, PRIORITY

if TYPE_CHECKING:
    from .calls import Call
    from .users import User


class CallFact(Base):
    __tablename__ = "call_facts"
    __table_args__ = (
        CheckConstraint("(status = 'known') = (value IS NOT NULL) AND (value IS NULL OR jsonb_typeof(value) <> 'null')", name="known_value"),
        CheckConstraint("source <> 'ai' OR status <> 'known' OR cardinality(evidence_segment_ids) > 0", name="ai_evidence"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code_format"),
    )

    call_id: Mapped[UUID] = mapped_column(ForeignKey("calls.id"), primary_key=True)
    code: Mapped[str] = mapped_column(String(80), primary_key=True)
    status: Mapped[str] = mapped_column(FACT_STATUS)
    value: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    unit: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(FACT_SOURCE)
    evidence_segment_ids: Mapped[list[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), server_default=text("'{}'::uuid[]"))
    call: Mapped["Call"] = relationship(lazy="raise")


class TriageAssessment(Base):
    __tablename__ = "triage_assessments"
    __table_args__ = (
        UniqueConstraint("call_id", "revision", name="uq_triage_assessments_call_revision"),
        CheckConstraint("revision >= 0 AND based_on_transcript_revision >= 0 AND based_on_input_revision >= 0", name="revisions_nonnegative"),
        CheckConstraint("priority IS NULL OR (status = 'ready' AND protocol_version IS NOT NULL AND length(protocol_version) > 0 AND cardinality(reasons) > 0 AND cardinality(evidence_segment_ids) > 0)", name="priority_evidence"),
        CheckConstraint("(scenario_id IS NULL) = (scenario_version IS NULL) AND (scenario_id IS NOT NULL OR script_steps = '[]'::jsonb)", name="scenario_script_pair"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID] = mapped_column(ForeignKey("calls.id"))
    revision: Mapped[int] = mapped_column()
    based_on_transcript_revision: Mapped[int] = mapped_column()
    based_on_input_revision: Mapped[int] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(ANALYSIS_STATUS)
    priority: Mapped[str | None] = mapped_column(PRIORITY)
    protocol_version: Mapped[str | None] = mapped_column(Text)
    reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    evidence_segment_ids: Mapped[list[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), server_default=text("'{}'::uuid[]"))
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    scenario_id: Mapped[str | None] = mapped_column(String(80))
    scenario_version: Mapped[str | None] = mapped_column(String(200))
    script_steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    call: Mapped["Call"] = relationship(lazy="raise")


class TriageDecision(Base):
    """Append-only human decisions. Latest call_revision is the current decision."""

    __tablename__ = "triage_decisions"
    __table_args__ = (
        UniqueConstraint("call_id", "call_revision", name="uq_triage_decisions_call_revision"),
        CheckConstraint("reviewed_analysis_revision >= 0 AND call_revision > 0", name="revisions_valid"),
        CheckConstraint("length(reason) > 0", name="reason_nonempty"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID] = mapped_column(ForeignKey("calls.id"))
    call_revision: Mapped[int] = mapped_column()
    priority: Mapped[str] = mapped_column(PRIORITY)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    reviewed_analysis_revision: Mapped[int] = mapped_column()
    reason: Mapped[str] = mapped_column(String(500))
    call: Mapped["Call"] = relationship(lazy="raise")
    decider: Mapped["User"] = relationship(lazy="raise")
