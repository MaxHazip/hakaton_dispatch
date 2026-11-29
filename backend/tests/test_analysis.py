import asyncio
import os
from uuid import uuid4

import pytest

from backend.app.schemas.models import Fact, TranscriptSegment, TriageInput, TriageOutput, TriageSuggestion


@pytest.fixture
def analysis(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app.services import analysis
    return analysis


def snapshot():
    return TriageInput(call_id=uuid4(), transcript_revision=1, input_revision=1,
                       protocol_version="demo-data-entry-v1", manual_facts=[], transcript=[
                           TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 30 лет", start_ms=0, end_ms=100)])


def result(data):
    return TriageOutput(call_id=data.call_id, based_on_transcript_revision=data.transcript_revision,
                        based_on_input_revision=data.input_revision, questions=[],
                        suggestion=TriageSuggestion(status="insufficient_data", priority=None), facts=[
                            Fact(code="age", source="ai", status="known", value=30,
                                 evidence_segment_ids=[data.transcript[0].id])])


def test_speech_schedules_analysis_only_after_transaction(analysis, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from backend.app.schemas.models import SpeechBatch
    from backend.app.services import speech

    data = snapshot()
    dispatcher = uuid4()
    row = SimpleNamespace(id=data.call_id, shift_id=uuid4(), status="active", source="dual_channel",
                          speech_status="open", revision=0, transcript_revision=0, analysis_input_revision=0)
    events = []
    class Session:
        async def get(self, *_): return None
        def add(self, _): events.append("insert")
        async def flush(self): pass
    @asynccontextmanager
    async def maker(): yield Session()
    class Dispatch:
        def __init__(self, *_): pass
        @asynccontextmanager
        async def transaction(self, *_):
            yield object()
            events.append("commit")
        def audit(self, *_args, **_kwargs): pass
    class Calls:
        def __init__(self, *_): pass
        async def owned(self, *_): return row
    class Coordinator:
        def schedule(self, user_id, call_id):
            assert (user_id, call_id) == (dispatcher, data.call_id)
            events.append("schedule")
    monkeypatch.setattr(speech, "async_session_maker", maker)
    monkeypatch.setattr(speech, "DispatchRepository", Dispatch)
    monkeypatch.setattr(speech, "CallRepository", Calls)
    store = speech.SpeechStore(dispatcher, data.call_id, Coordinator())
    assert asyncio.run(store.transition("open", [SpeechBatch(call_id=data.call_id, final_segments=data.transcript)]))
    assert events == ["insert", "commit", "schedule"]
    assert row.transcript_revision == row.analysis_input_revision == 1


def test_local_ai_smoke_checks_synthetic_fact(analysis):
    from scripts.check_demo_ai import check
    class Port:
        async def analyze(self, data): return result(data)
    asyncio.run(check(Port()))


@pytest.mark.parametrize("error", ["call", "revision", "transcript", "evidence", "duplicate", "source", "type", "unit", "code"])
def test_reject_invalid_output(analysis, error):
    data = snapshot()
    output = result(data)
    fact = output.facts[0]
    if error == "call": output.call_id = uuid4()
    if error == "revision": output.based_on_input_revision += 1
    if error == "transcript": output.based_on_transcript_revision += 1
    if error == "evidence": fact.evidence_segment_ids = [uuid4()]
    if error == "duplicate": output.facts.append(fact)
    if error == "source": fact.source = "dispatcher"
    if error == "type": fact.value = True
    if error == "unit": fact.unit = "mmHg"
    if error == "code": fact.code = "unexpected"
    with pytest.raises(ValueError):
        analysis.validated_facts(data, output)


def test_valid_output(analysis):
    data = snapshot()
    assert analysis.validated_facts(data, result(data))[0].unit == "years"


def test_coalesces_latest_revision(analysis):
    async def scenario():
        original = snapshot()
        started, release = asyncio.Event(), asyncio.Event()
        class Store:
            current = original
            applied = []
            async def input(self, *_): return self.current
            async def apply(self, _, data, facts):
                if data.input_revision != self.current.input_revision:
                    return False
                self.applied.append((data.input_revision, facts))
                return True
        class Port:
            revisions = []
            async def analyze(self, data):
                self.revisions.append(data.input_revision)
                if data.input_revision == 1:
                    started.set()
                    await release.wait()
                return result(data)
        store, port = Store(), Port()
        coordinator = analysis.AnalysisCoordinator(port, store)
        dispatcher = uuid4()
        coordinator.schedule(dispatcher, original.call_id)
        await started.wait()
        store.current = original.model_copy(update={"input_revision": 2})
        coordinator.schedule(dispatcher, original.call_id)
        coordinator.schedule(dispatcher, original.call_id)
        release.set()
        await asyncio.wait_for(asyncio.gather(*coordinator.tasks.values()), 2)
        assert port.revisions == [1, 2]
        assert [revision for revision, _ in store.applied] == [2]
        await coordinator.close()
    asyncio.run(scenario())


def test_timeout_marks_unavailable(analysis):
    async def scenario():
        data = snapshot()
        class Port:
            async def analyze(self, data): await asyncio.sleep(10)
        class Store:
            applied = []
            async def input(self, *_): return data
            async def apply(self, _, data, facts): self.applied.append(facts)
        store = Store()
        coordinator = analysis.AnalysisCoordinator(Port(), store, timeout=0.01)
        coordinator.schedule(uuid4(), data.call_id)
        await asyncio.wait_for(asyncio.gather(*coordinator.tasks.values()), 2)
        assert store.applied == [None]
        await coordinator.close()
    asyncio.run(scenario())


def test_recover_pending_after_restart(analysis):
    async def scenario():
        data = snapshot()
        user = uuid4()
        class Store:
            applied = []
            async def pending(self): return [(user, data.call_id)]
            async def input(self, *_): return data
            async def apply(self, _, current, facts): self.applied.append((current.input_revision, facts))
        class Port:
            async def analyze(self, data): return result(data)
        store = Store()
        coordinator = analysis.AnalysisCoordinator(Port(), store)
        await coordinator.recover_once()
        await coordinator.recover_once()
        assert len(coordinator.tasks) == 1
        await asyncio.gather(*coordinator.tasks.values())
        assert len(store.applied) == 1 and store.applied[0][0] == 1
        await coordinator.close()
    asyncio.run(scenario())


def test_retry_unavailable_invalidates_revision_without_changing_facts(analysis):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from backend.app.schemas.models import AnalysisRetry
    from backend.app.services.calls import CallService

    async def scenario():
        call_id, user_id = uuid4(), uuid4()
        row = SimpleNamespace(id=call_id, status="active", revision=4, analysis_input_revision=2)
        audit = []
        class Dispatch:
            @asynccontextmanager
            async def transaction(self, *_): yield object()
            def audit(self, _, event, *_args, **_kwargs): audit.append(event)
        class Calls:
            async def owned(self, *_): return row
        class Service(CallService):
            async def _detail(self, call):
                return SimpleNamespace(suggestion=SimpleNamespace(status="unavailable" if call.revision == 4 else "pending"))
        service = Service(Dispatch(), None, Calls())
        detail = await service.retry_analysis(user_id, call_id, AnalysisRetry(expected_revision=4))
        assert detail.suggestion.status == "pending"
        assert (row.revision, row.analysis_input_revision) == (5, 3)
        assert audit == ["analysis.retry_requested"]
    asyncio.run(scenario())


def test_store_rechecks_revision_and_preserves_manual_fact(analysis, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    async def scenario():
        data = snapshot()
        call = SimpleNamespace(id=data.call_id, status="active", transcript_revision=1,
                               analysis_input_revision=2, analyzed_input_revision=None,
                               analysis_revision=0, analyzed_transcript_revision=None, revision=3)
        manual = SimpleNamespace(code="age", source="dispatcher", value=42)
        old = SimpleNamespace(code="chest_pain", source="ai", value=False)
        class Session:
            added, deleted = [], []
            async def scalars(self, *_): return SimpleNamespace(all=lambda: [manual, old])
            def add(self, row): self.added.append(row)
            async def delete(self, row): self.deleted.append(row)
        session = Session()
        @asynccontextmanager
        async def maker(): yield session
        class Calls:
            def __init__(self, *_): pass
            async def owned(self, *_): return call
        class Dispatch:
            def __init__(self, *_): pass
            @asynccontextmanager
            async def transaction(self, *_): yield object()
            def audit(self, *_args, **_kwargs): pass
        monkeypatch.setattr(analysis, "async_session_maker", maker)
        monkeypatch.setattr(analysis, "CallRepository", Calls)
        monkeypatch.setattr(analysis, "DispatchRepository", Dispatch)
        store = analysis.AnalysisStore()
        dispatcher = uuid4()

        # 1. Пытаемся сохранить устаревший анализ.
        validated = analysis.validate_analysis(
            data,
            result(data),
        )

        assert not await store.apply(
            dispatcher, data, validated
        )

        assert not session.added
        assert not session.deleted

        # 2. Формируем анализ актуальной ревизии.
        data = data.model_copy(
            update={"input_revision": 2}
        )

        validated = analysis.validate_analysis(
            data,
            result(data),
        )

        assert await store.apply(
            dispatcher, data, validated
        )

        # 3. Проверяем сохранение ручного факта.
        assert manual.value == 42
        assert session.deleted == [old]

        assert len(session.added) == 1
        assert session.added[0].priority is None

        assert call.analyzed_input_revision == 2
        assert call.revision == 4

        # 4. Проверяем защиту от повторного сохранения.
        assert not await store.apply(
            dispatcher, data, validated
        )

        # A failed analysis must not delete previously extracted facts.
        call.analysis_input_revision = 3
        data = data.model_copy(update={"input_revision": 3})

        session.deleted.clear()
        session.added.clear()

        assert await store.apply(dispatcher, data, None)

        assert session.deleted == []
        assert manual.value == 42
        assert call.analyzed_input_revision == 3
        assert len(session.added) == 1
        assert session.added[0].status == "unavailable"

        # Reanalyzing a manual correction can return a partial set of fields.
        call.analysis_input_revision = 4
        data = data.model_copy(update={"input_revision": 4})
        assert await store.apply(dispatcher, data, analysis.validate_analysis(data, result(data)))
        assert not session.deleted
        assert manual.value == 42 and old.value is False

    asyncio.run(scenario())

def test_validate_analysis_without_catalog(analysis):

    data = snapshot()

    validated = analysis.validate_analysis(
        data,
        result(data),
    )

    assert validated is not None
    assert len(validated.facts) == 1

    assert validated.script.questions == []
    assert validated.script.script.scenario_id is None
    assert validated.script.script.script_steps == []


def test_validate_analysis_unavailable(analysis):

    data = snapshot()
    output = result(data)

    output.suggestion.status = "unavailable"

    assert analysis.validate_analysis(
        data,
        output,
    ) is None


def test_invalid_script_preserves_facts(analysis):

    from backend.app.ai.triage import ScenarioCorpus

    data = snapshot()
    output = result(data)

    corpus = ScenarioCorpus.model_validate({
        "protocol_version": data.protocol_version,
        "review_status": "draft",
        "scenarios": [
            {
                "id": "dizziness",
                "title": "Учебный шаблон",
                "primary_fact_code": "dizziness",
                "retrieval_text": "Головокружение",
                "steps": [
                    {
                        "id": "q_age",
                        "kind": "question",
                        "fact_code": "age",
                        "text": "Сколько вам лет?",
                    },
                ],
            },
        ],
    })

    output.scenario_id = "dizziness"
    output.scenario_version = "wrong-version"

    validated = analysis.validate_analysis(
        data=data,
        output=output,
        corpus=corpus,
        allowed_versions={
            "dizziness": "expected-version",
        },
    )

    assert validated is not None
    assert len(validated.facts) == 1
    assert validated.facts[0].value == 30
    assert validated.script.questions == []


def test_valid_analysis_preserves_script(analysis):

    from backend.app.ai.triage import ScenarioCorpus
    from backend.app.schemas.models import ScriptStep

    from backend.app.services.script_validation import (
        scenario_version,
    )

    data = snapshot()

    data.manual_facts.append(
        Fact(
            code="dizziness",
            source="dispatcher",
            status="known",
            value=True,
        )
    )

    corpus = ScenarioCorpus.model_validate({
        "protocol_version": data.protocol_version,
        "review_status": "draft",
        "scenarios": [
            {
                "id": "dizziness",
                "title": "Учебный шаблон",
                "primary_fact_code": "dizziness",
                "retrieval_text": "Головокружение",
                "steps": [
                    {
                        "id": "q_age",
                        "kind": "question",
                        "fact_code": "age",
                        "text": "Сколько вам лет?",
                    },
                ],
            },
        ],
    })

    version = scenario_version(
        corpus.protocol_version,
        corpus.scenarios[0],
    )

    output = result(data)

    output.scenario_id = "dizziness"
    output.scenario_version = version

    output.script_steps = [
        ScriptStep(
            id="q_age",
            order=1,
            kind="question",
            text="Сколько вам лет?",
            status="pending",
        )
    ]

    validated = analysis.validate_analysis(
        data=data,
        output=output,
        corpus=corpus,
        allowed_versions={
            "dizziness": version,
        },
    )

    assert validated is not None

    assert (
        validated.script.script.scenario_id
        == "dizziness"
    )

    assert (
        validated.script.script.script_steps[0].status
        == "completed"
    )

    assert (
        validated.script.questions[0].status
        == "answered"
    )

def test_rule_gate_ignores_provider_priority_and_requires_pinned_fixture(analysis):
    from backend.app.ai.triage import ScenarioCorpus
    from backend.app.schemas.models import ScriptStep
    from backend.app.services.script_validation import scenario_version

    data = snapshot()
    data.transcript[0].text = "Мне 30 лет. Кружится голова."
    output = result(data)
    output.facts.append(Fact(code="dizziness", source="ai", status="known",
                             value=True, evidence_segment_ids=[data.transcript[0].id]))
    # Arbitrary test label only. This is not a clinical classification rule.
    corpus = ScenarioCorpus.model_validate({
        "protocol_version": data.protocol_version, "review_status": "approved",
        "scenarios": [{"id": "dizziness", "title": "Fixture", "retrieval_text": "Fixture",
                       "primary_fact_code": "dizziness",
                       "steps": [{"id": "q_age", "kind": "question", "fact_code": "age", "text": "Fixture question"}],
                       "approved_rule": {"priority": "yellow", "when": {"age": 30}, "reason": "Synthetic test label"}}],
    })
    version = scenario_version(corpus.protocol_version, corpus.scenarios[0])
    versions = {"dizziness": version}
    output.scenario_id, output.scenario_version = "dizziness", version
    output.script_steps = [ScriptStep(id="q_age", order=1, kind="question", text="Fixture question", status="completed")]
    output.suggestion = TriageSuggestion(status="ready", priority="red", reasons=["Untrusted provider label"],
        protocol_version=data.protocol_version, evidence_segment_ids=[data.transcript[0].id])
    assert analysis.validate_analysis(data, output, corpus, versions).suggestion is None
    assert analysis.validate_analysis(data, output, corpus, versions, {"dizziness": "wrong"}).suggestion is None
    validated = analysis.validate_analysis(data, output, corpus, versions, versions)
    assert validated.suggestion.priority == "yellow"
    assert validated.suggestion.reasons == ["Synthetic test label"]
    assert validated.suggestion.evidence_segment_ids == [data.transcript[0].id]

    data.manual_facts = [Fact(code="age", status="known", source="dispatcher", value=31)]
    assert analysis.validate_analysis(data, output, corpus, versions, versions).suggestion is None
    data.manual_facts = []
    data.transcript.append(TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 31 год.", start_ms=100, end_ms=200))
    assert analysis.validate_analysis(data, output, corpus, versions, versions).suggestion is None
    data.transcript.pop()
    data.transcript[0].speaker = "dispatcher"
    assert analysis.validate_analysis(data, output, corpus, versions, versions).suggestion is None
