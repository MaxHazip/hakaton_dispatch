"""Transactional synthetic reference storage, separate from embedding generation."""
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.repositories.knowledge import KnowledgeRepository
from backend.app.schemas.knowledge import ReferenceHit, ReferenceImport, ReferenceQuery, normalize_vector


class ReferenceConflict(ValueError):
    """Import attempted to change an immutable reference version."""


class KnowledgeService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = KnowledgeRepository(session)

    async def import_reference(self, data: ReferenceImport) -> UUID:
        """Caller supplies precomputed vectors. Same version and content is idempotent."""
        data = ReferenceImport.model_validate(data.model_dump())
        try:
            document = await self.repo.ensure_document(data)
            if document is None or document.title != data.title:
                raise ReferenceConflict("Document version metadata differs")
            chunks = await self.repo.chunks(document.id)
            if not chunks:
                chunks = await self.repo.add_chunks(document.id, data)
            expected = {chunk.position: (chunk.content, chunk.section) for chunk in data.chunks}
            actual = {chunk.position: (chunk.content, chunk.section) for chunk in chunks}
            if actual != expected:
                raise ReferenceConflict("Reference content differs; import a new version")
            vectors = {chunk.position: chunk.embedding for chunk in data.chunks}
            for chunk in chunks:
                existing = await self.repo.embedding(chunk.id, data.model_name, data.dimensions)
                if existing is None:
                    self.repo.add_embedding(chunk.id, data, vectors[chunk.position])
                elif normalize_vector(list(existing.embedding), data.dimensions) != vectors[chunk.position]:
                    raise ReferenceConflict("Embedding differs; use a new model version")
            await self.session.commit()
            return document.id
        except BaseException:
            await self.session.rollback()
            raise

    async def search(self, query: ReferenceQuery) -> list[ReferenceHit]:
        query = ReferenceQuery.model_validate(query.model_dump())
        return [ReferenceHit.model_validate(dict(row)) for row in await self.repo.search(query)]
