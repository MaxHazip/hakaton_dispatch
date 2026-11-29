"""Rule gate for the synthetic prototype. No model-generated category is trusted."""
from collections.abc import Mapping

from backend.app.ai.triage import ScenarioCorpus
from backend.app.ai.triage_facts import ground_facts
from backend.app.schemas.facts import FACT_FIELDS, valid_fact_value
from backend.app.schemas.models import Fact, ScenarioScript, TriageInput, TriageSuggestion
from backend.app.services.script_validation import scenario_version


def _equal(left, right):
    return type(left) is type(right) and left == right


def verified_priority(data: TriageInput, facts: list[Fact], corpus: ScenarioCorpus,
                      script: ScenarioScript, allowed: Mapping[str, str]) -> TriageSuggestion | None:
    if corpus.review_status != "approved" or data.protocol_version != corpus.protocol_version:
        return None
    scenario = next((s for s in corpus.scenarios if s.id == script.scenario_id), None)
    if scenario is None or scenario.approved_rule is None:
        return None
    version = scenario_version(corpus.protocol_version, scenario)
    if script.scenario_version != version or allowed.get(scenario.id) != version:
        return None
    rule = scenario.approved_rule
    conditions = {**rule.when, scenario.primary_fact_code: True}
    by_code = {f.code: f for f in facts}
    manual = {f.code: f for f in data.manual_facts}
    # Re-ground literal evidence independently. Conservative: contradictions
    # or missing evidence in any current usable caller turn block publication.
    grounded = {}
    for turn in data.transcript:
        if turn.speaker != "caller" or (turn.confidence is not None and turn.confidence < .5):
            continue
        for code, values in ground_facts(turn.text).items():
            grounded.setdefault(code, []).extend((value, turn.id) for value in values)
    evidence = []
    for code, expected in conditions.items():
        if code not in FACT_FIELDS or not valid_fact_value(code, expected):
            return None
        fact = by_code.get(code)
        if fact is None or fact.source != "ai" or fact.status != "known" or not _equal(fact.value, expected):
            return None
        correction = manual.get(code)
        if correction is not None and (correction.status != "known" or not _equal(correction.value, expected)):
            return None
        entries = grounded.get(code, [])
        if not entries or any(not _equal(value, expected) for value, _ in entries):
            return None
        matches = [sid for _, sid in entries if sid in fact.evidence_segment_ids]
        if not matches:
            return None
        evidence.extend(matches)
    return TriageSuggestion(status="ready", priority=rule.priority, reasons=[rule.reason],
                            evidence_segment_ids=list(dict.fromkeys(evidence)),
                            protocol_version=data.protocol_version)
