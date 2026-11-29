"""Versioned synthetic question catalogue stored in pgvector; no clinical advice."""
import hashlib
import json
from collections.abc import Callable, Sequence

from backend.app.ai.triage import Scenario, ScenarioCorpus
from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery, ReferenceHit
from backend.app.services.scenario_index import DIMENSIONS, MODEL

CATALOG_SOURCE = "demo://question-catalog"


def scenario_payload(scenario: Scenario) -> str:
    return json.dumps(scenario.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def catalog_version(corpus: ScenarioCorpus) -> str:
    payload = json.dumps(corpus.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"{corpus.protocol_version}:{hashlib.sha256(payload.encode()).hexdigest()}"


def build_catalog_index(corpus: ScenarioCorpus, encode: Callable[[str], Sequence[float]]) -> ReferenceImport:
    return ReferenceImport(synthetic=True, source_url=CATALOG_SOURCE,
        title="Синтетический каталог вопросов", version=catalog_version(corpus),
        model_name=MODEL, dimensions=DIMENSIONS,
        chunks=[{"position": i, "section": scenario.id, "content": scenario_payload(scenario),
                 "embedding": list(encode("passage: " + scenario.retrieval_text))}
                for i, scenario in enumerate(corpus.scenarios)])


def build_catalog_query(corpus: ScenarioCorpus, vector: Sequence[float]) -> ReferenceQuery:
    return ReferenceQuery(source_url=CATALOG_SOURCE, model_name=MODEL, dimensions=DIMENSIONS,
        version=catalog_version(corpus), embedding=list(vector), limit=min(20, len(corpus.scenarios)))


def verified_hits(corpus: ScenarioCorpus, hits: list[ReferenceHit]) -> list[Scenario]:
    expected = {item.id: scenario_payload(item) for item in corpus.scenarios}
    result = []
    seen = set()
    for hit in hits:
        if (hit.source_url != CATALOG_SOURCE or hit.version != catalog_version(corpus)
                or hit.section in seen or hit.section not in expected
                or hit.content != expected[hit.section]):
            continue
        result.append(Scenario.model_validate_json(hit.content))
        seen.add(hit.section)
    return result
