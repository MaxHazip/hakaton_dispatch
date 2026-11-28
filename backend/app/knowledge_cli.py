"""Offline operator CLI for importing synthetic reference material only."""
import argparse
import asyncio
from pathlib import Path

from backend.app.core.database import async_session_maker, engine
from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery
from backend.app.services.knowledge import KnowledgeService


async def run(action: str, path: Path) -> None:
    try:
        async with async_session_maker() as session:
            service = KnowledgeService(session)
            if action == "import":
                data = ReferenceImport.model_validate_json(path.read_text(encoding="utf-8"))
                print(await service.import_reference(data))
            else:
                data = ReferenceQuery.model_validate_json(path.read_text(encoding="utf-8"))
                for hit in await service.search(data):
                    print(hit.model_dump_json())
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("import", "search"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--demo", action="store_true", help="Confirm synthetic, local reference data only")
    args = parser.parse_args()
    if not args.demo:
        parser.error("Confirm local synthetic data with --demo")
    asyncio.run(run(args.action, args.path))
