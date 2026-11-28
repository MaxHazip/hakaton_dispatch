"""Versioned reference documents and embeddings (no call or employee data)."""

from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (UniqueConstraint("source_url", "version", name="uq_knowledge_documents_source_version"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(String(200))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "position", name="uq_knowledge_chunks_document_position"),
        CheckConstraint("position >= 0 AND length(content) > 0", name="valid_chunk"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("knowledge_documents.id"))
    position: Mapped[int] = mapped_column()
    content: Mapped[str] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(Text)
    document: Mapped[KnowledgeDocument] = relationship(lazy="raise")


class KnowledgeEmbedding(Base):
    __tablename__ = "knowledge_embeddings"
    __table_args__ = (
        CheckConstraint("dimensions > 0 AND vector_dims(embedding) = dimensions", name="dimension_match"),
        Index("ix_knowledge_embeddings_model_dimensions", "model_name", "dimensions"),
    )

    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("knowledge_chunks.id"), primary_key=True)
    model_name: Mapped[str] = mapped_column(String(200), primary_key=True)
    dimensions: Mapped[int] = mapped_column(primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(VECTOR())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    chunk: Mapped[KnowledgeChunk] = relationship(lazy="raise")
