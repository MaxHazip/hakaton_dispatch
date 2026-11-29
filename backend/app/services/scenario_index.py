"""Offline indexing of draft synthetic retrieval texts; no rules or decisions."""
import hashlib
import json
from collections.abc import Callable, Sequence

from backend.app.ai.triage import ScenarioCorpus
from backend.app.schemas.knowledge import ReferenceImport, ReferenceQuery

SOURCE = "demo://scenario-corpus"
MODEL = "intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx-int8"
DIMENSIONS = 384


def index_version(corpus: ScenarioCorpus) -> str:
    """Hash retrieval content, not unpublished rule or question content."""
    payload = [(item.id, item.retrieval_text) for item in corpus.scenarios]
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return f"{corpus.protocol_version}:{digest}"


def build_index(corpus: ScenarioCorpus, encode: Callable[[str], Sequence[float]]) -> ReferenceImport:
    return ReferenceImport(synthetic=True, source_url=SOURCE, title="Учебный индекс сценариев",
                           version=index_version(corpus), model_name=MODEL, dimensions=DIMENSIONS,
                           chunks=[{"position": i, "section": scenario.id, "content": scenario.retrieval_text,
                                    "embedding": list(encode("passage: " + scenario.retrieval_text))}
                                   for i, scenario in enumerate(corpus.scenarios)])


def build_query(corpus: ScenarioCorpus, vector: Sequence[float]) -> ReferenceQuery:
    return ReferenceQuery(source_url=SOURCE, model_name=MODEL, dimensions=DIMENSIONS,
                          version=index_version(corpus), embedding=list(vector), limit=min(20, len(corpus.scenarios)))
