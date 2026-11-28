from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models import KnowledgeChunk, KnowledgeDocument, KnowledgeEmbedding
from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery


def search_statement(query: ReferenceQuery):
    # PostgreSQL must filter model and dimensions before evaluating cosine distance.
    # A materialized CTE prevents optimizer pushdown across mixed-dimension vectors.
    source = KnowledgeDocument.source_url == query.source_url if query.source_url else KnowledgeDocument.source_url.like("demo://%")
    filtered = (select(KnowledgeDocument.id.label("document_id"), KnowledgeChunk.id.label("chunk_id"),
        KnowledgeDocument.source_url, KnowledgeDocument.version, KnowledgeDocument.title,
        KnowledgeChunk.position, KnowledgeChunk.section, KnowledgeChunk.content, KnowledgeEmbedding.embedding)
        .select_from(KnowledgeEmbedding)
        .join(KnowledgeChunk, KnowledgeChunk.id == KnowledgeEmbedding.chunk_id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(source, KnowledgeDocument.version == query.version,
               KnowledgeEmbedding.model_name == query.model_name, KnowledgeEmbedding.dimensions == query.dimensions)
        .cte("matching_reference_vectors").prefix_with("MATERIALIZED", dialect="postgresql"))
    distance = filtered.c.embedding.cosine_distance(query.embedding).label("distance")
    return (select(filtered.c.document_id, filtered.c.chunk_id, filtered.c.source_url, filtered.c.version,
                   filtered.c.title, filtered.c.position, filtered.c.section, filtered.c.content, distance)
            .order_by(distance, filtered.c.chunk_id).limit(query.limit))


class KnowledgeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def ensure_document(self, data: ReferenceImport):
        await self.session.execute(insert(KnowledgeDocument).values(title=data.title, source_url=data.source_url,
            version=data.version).on_conflict_do_nothing(index_elements=[KnowledgeDocument.source_url, KnowledgeDocument.version]))
        return await self.session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source_url == data.source_url,
            KnowledgeDocument.version == data.version).with_for_update())

    async def chunks(self, document_id: UUID):
        return (await self.session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
                                          .order_by(KnowledgeChunk.position))).all()

    async def add_chunks(self, document_id: UUID, data: ReferenceImport):
        rows = [KnowledgeChunk(document_id=document_id, position=chunk.position, content=chunk.content, section=chunk.section)
                for chunk in data.chunks]
        self.session.add_all(rows)
        await self.session.flush()
        return rows

    async def embedding(self, chunk_id: UUID, model_name: str, dimensions: int):
        return await self.session.get(KnowledgeEmbedding, (chunk_id, model_name, dimensions))

    def add_embedding(self, chunk_id: UUID, data: ReferenceImport, vector: list[float]):
        self.session.add(KnowledgeEmbedding(chunk_id=chunk_id, model_name=data.model_name,
                                            dimensions=data.dimensions, embedding=vector))

    async def search(self, query: ReferenceQuery):
        return (await self.session.execute(search_statement(query))).mappings().all()
