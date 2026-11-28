import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import dialect

from backend.app.repositories.knowledge import search_statement
from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery
from backend.app.services.knowledge import KnowledgeService, ReferenceConflict

ROOT = Path(__file__).resolve().parents[2]


def document():
    return ReferenceImport.model_validate_json((ROOT / "demo/knowledge/reference.json").read_text())


def test_query_filters_model_dimension_and_version_before_cosine():
    query = ReferenceQuery(model_name="demo-v1", dimensions=3, version="demo-v1", embedding=[1, 0, 0])
    compiled = search_statement(query).compile(dialect=dialect())
    sql = str(compiled)
    assert "MATERIALIZED" in sql and "<=>" in sql
    assert "knowledge_embeddings.model_name" in sql and "knowledge_embeddings.dimensions" in sql
    assert "knowledge_documents.version" in sql and "knowledge_documents.source_url LIKE" in sql
    assert compiled.params["dimensions_1"] == 3
    assert "demo-v1" in compiled.params.values()


def test_scenario_index_uses_only_versioned_retrieval_text():
    from backend.app.ai.triage import ScenarioCorpus
    from backend.app.services.scenario_index import build_index, build_query, SOURCE, MODEL, index_version
    corpus = ScenarioCorpus.model_validate_json((ROOT / "demo/scenarios/rag-corpus.v1.json").read_bytes())
    texts = []
    def encode(text):
        texts.append(text)
        return [1.0] + [0.0] * 383
    data = build_index(corpus, encode)
    assert texts == ["passage: " + item.retrieval_text for item in corpus.scenarios]
    assert data.source_url == SOURCE and data.model_name == MODEL and data.dimensions == 384
    assert [(item.section, item.content) for item in data.chunks] == [(s.id, s.retrieval_text) for s in corpus.scenarios]
    query = build_query(corpus, [1.0] + [0.0] * 383)
    assert query.version == data.version and query.source_url == SOURCE
    compiled = search_statement(query).compile(dialect=dialect())
    assert "knowledge_documents.source_url =" in str(compiled)
    assert SOURCE in compiled.params.values()
    modified = corpus.model_copy(deep=True)
    modified.scenarios[0].retrieval_text += " Учебная правка."
    assert index_version(modified) != index_version(corpus)


@pytest.mark.parametrize("embedding", [[0, 0, 0], [1, 0], [True, 1, 1], [float("inf"), 1, 1], [1e100, 1, 1]])
def test_invalid_vectors_rejected(embedding):
    with pytest.raises(ValidationError):
        ReferenceQuery(model_name="demo-v1", dimensions=3, version="demo-v1", embedding=embedding)


def test_only_explicit_synthetic_import_and_unique_positions():
    data = document().model_dump()
    with pytest.raises(ValidationError):
        ReferenceImport.model_validate(data | {"synthetic": False})
    with pytest.raises(ValidationError):
        ReferenceImport.model_validate(data | {"source_url": "https://example.org/real"})
    with pytest.raises(ValidationError):
        ReferenceImport.model_validate(data | {"chunks": [data["chunks"][0]] * 2})


def test_idempotent_import_and_immutable_version():
    data = document()
    session = MagicMock()
    session.commit, session.rollback = AsyncMock(), AsyncMock()
    service = KnowledgeService(session)
    doc_id = uuid4()
    rows = [SimpleNamespace(id=uuid4(), position=c.position, content=c.content, section=c.section) for c in data.chunks]
    service.repo.ensure_document = AsyncMock(return_value=SimpleNamespace(id=doc_id, title=data.title))
    service.repo.chunks = AsyncMock(side_effect=[[], rows, rows])
    service.repo.add_chunks = AsyncMock(return_value=rows)
    service.repo.embedding = AsyncMock(side_effect=[None] * len(rows) + [SimpleNamespace(embedding=c.embedding) for c in data.chunks])
    service.repo.add_embedding = MagicMock()

    async def run():
        assert await service.import_reference(data) == doc_id
        assert await service.import_reference(data) == doc_id
        assert service.repo.add_chunks.await_count == 1
        assert service.repo.add_embedding.call_count == len(rows)
        changed = data.model_dump()
        changed["chunks"][0]["content"] = "Изменённый учебный текст"
        with pytest.raises(ReferenceConflict):
            await service.import_reference(ReferenceImport.model_validate(changed))
        assert session.commit.await_count == 2 and session.rollback.await_count == 1
    asyncio.run(run())
