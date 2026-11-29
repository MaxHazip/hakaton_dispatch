"""Check local E5/Qwen and the backend validation boundary with a synthetic text."""
import asyncio
from uuid import uuid4

from backend.app.ai.triage import create_local_triage
from backend.app.ai.triage_models import LocalOllama
from backend.app.core.config import ROOT_DIR, settings
from backend.app.schemas.models import TranscriptSegment, TriageInput
from backend.app.services.analysis import PROTOCOL, validated_facts


async def check(port):
    segment = TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 30 лет.", start_ms=0, end_ms=1000)
    data = TriageInput(call_id=uuid4(), transcript_revision=1, input_revision=1,
                       protocol_version=PROTOCOL, transcript=[segment], manual_facts=[])
    async with asyncio.timeout(settings.AI_ANALYSIS_TIMEOUT_SECONDS):
        output = await port.analyze(data)
    if output.suggestion.status == "unavailable":
        raise RuntimeError("Local model unavailable; verify Ollama and timeout")
    facts = validated_facts(data, output)
    if not any(f.code == "age" and f.status == "known" and f.value == 30
               and segment.id in f.evidence_segment_ids for f in facts):
        raise RuntimeError("Expected synthetic age fact was not extracted")


async def main():
    if settings.AI_E5_MODEL_PATH is None:
        raise RuntimeError("Set AI_E5_MODEL_PATH in .env")
    provider = LocalOllama(settings.AI_OLLAMA_URL, model=settings.AI_OLLAMA_MODEL,
                           timeout_seconds=settings.AI_ANALYSIS_TIMEOUT_SECONDS - 2)
    probe = TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 30 лет.", start_ms=0, end_ms=1000)
    observed = await asyncio.to_thread(provider.extract, [probe])
    if not any(item.code == "age" and item.value == 30 and item.turn == 1
               and item.quote in probe.text for item in observed.numbers):
        raise RuntimeError("Ollama did not return the expected literal age observation")
    print(f"Ollama OK: {settings.AI_OLLAMA_MODEL}, structured JSON and quote validated")
    port = await asyncio.to_thread(create_local_triage, ROOT_DIR / "demo/scenarios/rag-corpus.v1.json",
                                   settings.AI_E5_MODEL_PATH, ollama_url=settings.AI_OLLAMA_URL,
                                   ollama_model=settings.AI_OLLAMA_MODEL,
                                   ollama_timeout=settings.AI_ANALYSIS_TIMEOUT_SECONDS - 2,
                                   analysis_timeout=settings.AI_ANALYSIS_TIMEOUT_SECONDS - 1)
    await check(port)
    print("AI OK: synthetic age fact 30 and evidence validated. No database writes.")


if __name__ == "__main__":
    asyncio.run(main())
