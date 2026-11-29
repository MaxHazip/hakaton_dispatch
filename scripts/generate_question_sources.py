"""Generate only provenance metadata for the versioned demo catalogue."""
import argparse
import json
from pathlib import Path

from backend.app.ai.triage import ScenarioCorpus
from backend.app.services.script_validation import scenario_version

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "demo/scenarios/rag-corpus.v1.json"
OUTPUT = ROOT / "frontend/src/question-sources.generated.json"


def render() -> str:
    corpus = ScenarioCorpus.model_validate_json(CORPUS.read_bytes())
    entries = [{
        "id": scenario.id,
        "version": scenario_version(corpus.protocol_version, scenario),
        "protocolVersion": corpus.protocol_version,
        "title": scenario.title,
        "sourceFile": scenario.draft_source.filename if scenario.draft_source else None,
        "sourceSha256": scenario.draft_source.sha256 if scenario.draft_source else None,
    } for scenario in corpus.scenarios]
    return json.dumps(entries, ensure_ascii=False, indent=2) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != expected:
            parser.exit(1, "Question source registry is stale\n")
    else:
        OUTPUT.write_text(expected, encoding="utf-8")


if __name__ == "__main__":
    main()
