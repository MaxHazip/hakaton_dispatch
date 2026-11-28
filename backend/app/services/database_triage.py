"""Retrieve synthetic data-entry questions from PostgreSQL, preserving facts on search failure."""
import asyncio
import logging
from collections.abc import Awaitable, Callable

from backend.app.ai.triage import LocalTriage, Scenario, ScenarioCorpus
from backend.app.schemas.models import Question, ScriptStep, TriageInput, TriageOutput, TriageSuggestion
from backend.app.services.script_validation import scenario_version, question_status

logger = logging.getLogger(__name__)


class DatabaseTriage:
    def __init__(self, local: LocalTriage, corpus: ScenarioCorpus,
                 search: Callable[[tuple[float, ...]], Awaitable[list[Scenario]]], *, search_timeout: float = 3):
        self.local, self.corpus, self.search, self.search_timeout = local, corpus, search, search_timeout

    async def analyze(self, data: TriageInput) -> TriageOutput:
        output = await self.local.analyze(data)
        if output.suggestion.status == "unavailable" or data.protocol_version != self.corpus.protocol_version:
            return output
        effective = {fact.code: fact for fact in output.facts}
        effective.update({fact.code: fact for fact in data.manual_facts if fact.source == "dispatcher"})
        applicable = {s.id for s in self.corpus.scenarios
                      if (fact := effective.get(s.primary_fact_code)) is not None
                      and fact.status == "known" and fact.value is True}
        if not applicable:
            logger.info('Catalogue lookup skipped: no confirmed primary complaint')
            return output.model_copy(update={'suggestion': output.suggestion.model_copy(update={'reasons': ['Не подтверждена жалоба, для которой есть сценарий в каталоге.']})})
        text = " ".join(turn.text for turn in data.transcript
                        if turn.speaker == "caller" and (turn.confidence is None or turn.confidence >= .5))
        if not text:
            text = " ".join(sorted(applicable))
        try:
            async with asyncio.timeout(self.search_timeout):
                vector = await asyncio.to_thread(self.local.query_vector, text)
                hits = await self.search(vector)
        except Exception as exc:
            logger.warning("Catalogue search unavailable: %s", type(exc).__name__)
            return output.model_copy(update={'suggestion': output.suggestion.model_copy(update={'reasons': ['Поиск в базе знаний недоступен.']})})
        candidates = [s for s in hits if s.id in applicable]
        if not candidates:
            logger.info('Catalogue lookup: no applicable verified hits')
            return output.model_copy(update={'suggestion': output.suggestion.model_copy(update={'reasons': ['В индексе нет подходящего проверенного шаблона. Проверьте индексацию.']})})
        scenario = candidates[0]
        logger.info('Catalogue lookup succeeded: scenario=%s', scenario.id)
        questions = [Question(id=step.id, text=step.text, fact_code=step.fact_code,
                              status=question_status(effective.get(step.fact_code))) for step in scenario.steps]
        questions.sort(key=lambda question: question.status == "answered")
        steps = [ScriptStep(id=q.id, order=i, kind="question", text=q.text,
                            status="completed" if q.status == "answered" else "pending")
                 for i, q in enumerate(questions, 1)]
        return TriageOutput(call_id=data.call_id, based_on_input_revision=data.input_revision,
            based_on_transcript_revision=data.transcript_revision, facts=output.facts,
            scenario_id=scenario.id, scenario_version=scenario_version(self.corpus.protocol_version, scenario),
            questions=questions, script_steps=steps,
            suggestion=TriageSuggestion(status="insufficient_data", priority=None,
                protocol_version=data.protocol_version,
                reasons=["Найден синтетический шаблон сбора данных из PostgreSQL."]))


async def search_catalog(corpus: ScenarioCorpus, vector: tuple[float, ...]) -> list[Scenario]:
    from backend.app.core.database import async_session_maker
    from backend.app.services.catalog_index import build_catalog_query, verified_hits
    from backend.app.services.knowledge import KnowledgeService

    async with async_session_maker() as session:
        hits = await KnowledgeService(session).search(build_catalog_query(corpus, vector))
    return verified_hits(corpus, hits)
