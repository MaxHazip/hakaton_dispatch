"""Explicit local pgvector indexing and retrieval smoke check using synthetic catalogue text."""
import argparse
import asyncio

from backend.app.ai.triage import ScenarioCorpus
from backend.app.ai.triage_models import E5Encoder
from backend.app.core.config import ROOT_DIR, settings
from backend.app.core.database import async_session_maker, engine
from backend.app.services.knowledge import KnowledgeService
from backend.app.services.scenario_index import build_index, build_query
from backend.app.services.catalog_index import build_catalog_index, build_catalog_query, verified_hits


async def run(action: str):
    if settings.AI_E5_MODEL_PATH is None:
        raise RuntimeError("Set AI_E5_MODEL_PATH in .env")
    corpus = ScenarioCorpus.model_validate_json((ROOT_DIR / "demo/scenarios/rag-corpus.v1.json").read_bytes())
    try:
        encoder = await asyncio.to_thread(E5Encoder, settings.AI_E5_MODEL_PATH)
        if action == "index":
            data = await asyncio.to_thread(build_index, corpus, encoder.encode)
            async with async_session_maker() as session:
                document_id = await KnowledgeService(session).import_reference(data)
            print(f"Indexed {len(data.chunks)} synthetic retrieval texts: {document_id}")
            catalog = await asyncio.to_thread(build_catalog_index, corpus, encoder.encode)
            async with async_session_maker() as session:
                catalog_id = await KnowledgeService(session).import_reference(catalog)
            print(f"Indexed {len(catalog.chunks)} synthetic question scenarios: {catalog_id}")
        else:
            for scenario in corpus.scenarios:
                vector = await asyncio.to_thread(encoder.encode, "query: " + scenario.retrieval_text)
                async with async_session_maker() as session:
                    hits = await KnowledgeService(session).search(build_query(corpus, vector))
                if not hits or not any(hit.section == scenario.id and hit.content == scenario.retrieval_text for hit in hits):
                    raise RuntimeError("Indexed text missing from retrieval results; run index first")
                async with async_session_maker() as session:
                    catalog_hits = await KnowledgeService(session).search(build_catalog_query(corpus, vector))
                if scenario.id not in {item.id for item in verified_hits(corpus, catalog_hits)}:
                    raise RuntimeError("Question catalogue missing; run index first")
                print(f"{scenario.id}: retrieved; top={hits[0].section}; catalogue OK")
            print("RAG OK: synthetic index retrieval only, not scenario applicability or urgency.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("index", "check"))
    parser.add_argument("--demo", action="store_true", help="Confirm local synthetic data only")
    args = parser.parse_args()
    if not args.demo:
        parser.error("Use --demo with the local synthetic database")
    asyncio.run(run(args.action))
