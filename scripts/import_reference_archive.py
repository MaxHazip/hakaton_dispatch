"""Import/search review-only educational Markdown drafts; never activate clinical rules."""
import argparse
import asyncio
from pathlib import Path

from backend.app.services.reference_archive import load_archive, version, EVALUATION


async def run(args):
    drafts = load_archive(args.archive)
    print(f"Draft scenarios: {len(drafts)}; version: {version(drafts)}")
    if args.action == "inspect":
        for draft in drafts:
            print(f"{draft.id}: {draft.title} ({draft.filename})")
        print("PDFs excluded; RAG evaluation examples excluded from index.")
        return

    from backend.app.ai.triage_models import E5Encoder
    from backend.app.core.config import settings
    from backend.app.core.database import async_session_maker, engine
    from backend.app.services.knowledge import KnowledgeService
    from backend.app.services.reference_archive import build_index, build_query

    try:
        if settings.AI_E5_MODEL_PATH is None:
            raise RuntimeError("Set AI_E5_MODEL_PATH in .env")
        encoder = await asyncio.to_thread(E5Encoder, settings.AI_E5_MODEL_PATH)
        if args.action == "index":
            data = await asyncio.to_thread(build_index, drafts, encoder.encode)
            async with async_session_maker() as session:
                document_id = await KnowledgeService(session).import_reference(data)
            print(f"Indexed {len(data.chunks)} review-only drafts: {document_id}")
        else:
            passed = 0
            for draft in drafts:
                vector = await asyncio.to_thread(encoder.encode, "query: " + draft.retrieval_text)
                async with async_session_maker() as session:
                    hits = await KnowledgeService(session).search(build_query(drafts, vector))
                if not any(hit.section == draft.id and hit.content == draft.payload() for hit in hits):
                    raise RuntimeError(f"Missing exact indexed payload for {draft.id}")
                passed += 1
                print(f"{draft.id}: found in top-{len(hits)}; top={hits[0].section}")
            print(f"Retrieval smoke check: {passed}/{len(drafts)} (not clinical accuracy or independent evaluation)")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "index", "check"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    if args.action != "inspect" and not args.demo:
        parser.error("Use --demo on a local synthetic database")
    asyncio.run(run(args))
