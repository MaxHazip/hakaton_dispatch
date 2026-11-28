"""Import all ORM mappings so Alembic sees their metadata."""

from .base import Base
from .users import Department, User
from .shifts import Shift
from .calls import Call
from .transcripts import TranscriptSegment
from .triage import CallFact, TriageAssessment, TriageDecision
from .cards import CallCard
from .stress import StressAssessment
from .dashboard import DepartmentAggregate, Alert
from .audit import AuditLog
from .knowledge import KnowledgeDocument, KnowledgeChunk, KnowledgeEmbedding

__all__ = [
    "Base", "Department", "User", "Shift", "Call", "TranscriptSegment",
    "CallFact", "TriageAssessment", "TriageDecision", "CallCard", "StressAssessment",
    "DepartmentAggregate", "Alert", "AuditLog", "KnowledgeDocument", "KnowledgeChunk",
    "KnowledgeEmbedding",
]
