import json
from pathlib import Path
from threading import Event
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from backend.app.ai.ports import AIUnavailable
from backend.app.ai.triage import LocalTriage, ScenarioCorpus
from backend.app.ai.triage_models import Observations
from backend.app.schemas.models import Fact, TranscriptSegment, TriageInput


SCENARIOS = Path(__file__).resolve().parents[4] / "demo" / "scenarios"


def empty_observations(_):
    return Observations(symptoms=[], numbers=[], pressures=[])


def vector(text):
    return (1.0, 0.0) if "круж" in text.casefold() else (0.0, 1.0)


class LocalTriageTests(IsolatedAsyncioTestCase):
    def setUp(self):
        corpus = (SCENARIOS / "rag-corpus.v1.json").read_text(encoding="utf-8")
        self.corpus = ScenarioCorpus.model_validate_json(corpus)
        reference = json.loads((SCENARIOS / "triage-reference.v1.json").read_text(encoding="utf-8"))
        self.cases = {case["id"]: case for case in reference["cases"]}
        self.input = TriageInput.model_validate(self.cases["first_call"]["input"])

    async def test_wrong_number_and_invented_fact_are_filtered_against_literal_evidence(self):
        def inconsistent_model(turns):
            self.assertTrue(all(turn.speaker == "caller" for turn in turns))
            return Observations.model_validate({
                "numbers": [{"turn": 2, "quote": "Шестьдесят семь лет", "code": "age", "value": 66}],
                "symptoms": [{"turn": 4, "quote": "Нет, сознание не терял", "code": "chest_pain", "value": True}],
                "pressures": [{"turn": 3, "quote": "Сто пятьдесят на девяносто", "code": "blood_pressure",
                               "value": {"systolic": 105, "diastolic": 90}}],
            })

        result = await LocalTriage(self.corpus, vector, inconsistent_model).analyze(self.input)

        self.assertEqual(result.call_id, self.input.call_id)
        self.assertEqual(result.based_on_input_revision, self.input.input_revision)
        self.assertEqual(result.based_on_transcript_revision, self.input.transcript_revision)
        facts = {fact.code: fact.model_dump(mode="json") for fact in result.facts}
        expected = {fact["code"]: fact for fact in self.cases["first_call"]["expected_facts"]}
        self.assertEqual(facts, expected)
        self.assertEqual([question.id for question in result.questions], self.cases["first_call"]["expected_question_ids"])
        self.assertTrue(all(question.status == "answered" for question in result.questions))
        self.assertEqual(result.suggestion.status, "insufficient_data")
        self.assertIsNone(result.suggestion.priority)

    async def test_followup_answers_update_later_revision(self):
        adapter = LocalTriage(self.corpus, vector, empty_observations)
        first = TranscriptSegment(id=uuid4(), speaker="caller", start_ms=0, end_ms=2000,
                                  text="Мне 24 года. Есть одышка.")
        reply = TranscriptSegment(id=uuid4(), speaker="caller", start_ms=91000, end_ms=95000,
                                  text="Дышать стало трудно минут 15 назад. Говорить фразами цельными не может.")
        original = self.input.model_copy(update={"transcript": [first]})
        initial = await adapter.analyze(original)
        self.assertNotIn("onset_minutes", {fact.code for fact in initial.facts})
        updated = await adapter.analyze(original.model_copy(update={
            "transcript": [first, reply],
            "transcript_revision": original.transcript_revision + 1,
            "input_revision": original.input_revision + 1,
        }))
        facts = {fact.code: fact for fact in updated.facts}
        self.assertEqual(facts["age"].value, 24)
        self.assertEqual(facts["onset_minutes"].value, 15)
        self.assertIs(facts["can_speak_full_sentences"].value, False)
        self.assertIn(reply.id, facts["can_speak_full_sentences"].evidence_segment_ids)
        self.assertFalse({"onset_minutes", "can_speak_full_sentences"} & {
            question.fact_code for question in updated.questions if question.status != "answered"
        })

    async def test_pressure_continuation_with_filler_and_next_statement(self):
        texts = ["Здравствуйте, мужчина, 24 года, примерно давление.", "присутствует, 150 на 60. Боль в груди присутствует,"]
        turns = [TranscriptSegment(id=uuid4(), speaker="caller", start_ms=i * 8000,
                                   end_ms=i * 8000 + 7000, text=text) for i, text in enumerate(texts)]
        data = self.input.model_copy(update={"transcript": turns})
        adapter = LocalTriage(self.corpus, vector, empty_observations)
        result = await adapter.analyze(data)
        facts = {fact.code: fact for fact in result.facts}
        self.assertEqual(facts["blood_pressure"].value.model_dump(), {"systolic": 150, "diastolic": 60})
        self.assertEqual(facts["blood_pressure"].evidence_segment_ids, [turns[1].id])
        self.assertTrue(facts["chest_pain"].value)
        for text in ["Не уверен, 150 на 60.", "В комнате 150 на 60.", "150 на 60?"]:
            turns[1] = turns[1].model_copy(update={"text": text})
            result = await adapter.analyze(data.model_copy(update={"transcript": turns}))
            self.assertNotIn("blood_pressure", {fact.code for fact in result.facts})

    async def test_denied_complaints_cannot_select_a_nearest_scenario(self):
        def without_query(text):
            self.assertTrue(text.startswith("passage: "))
            return vector(text)

        adapter = LocalTriage(self.corpus, without_query, empty_observations)
        data = TriageInput.model_validate(self.cases["holdout_both_denied"]["input"])
        result = await adapter.analyze(data)

        self.assertEqual([(fact.code, fact.value) for fact in result.facts], [("dizziness", False), ("chest_pain", False)])
        self.assertFalse(result.questions)
        self.assertEqual(result.suggestion.status, "insufficient_data")

    async def test_catalog_matches_the_training_fixtures_even_with_missing_model_candidates(self):
        adapter = LocalTriage(self.corpus, vector, empty_observations)
        for name, case in self.cases.items():
            with self.subTest(case=name):
                result = await adapter.analyze(TriageInput.model_validate(case["input"]))
                expected = {fact["code"]: fact for fact in case["expected_facts"] if fact["status"] == "known"}
                self.assertEqual({fact.code: fact.model_dump(mode="json") for fact in result.facts}, expected)
                self.assertEqual([question.id for question in result.questions], case["expected_question_ids"])
                self.assertIsNone(result.suggestion.priority)

    async def test_low_confidence_unknown_and_hypothetical_inputs_offer_no_scenario(self):
        def must_not_extract(_):
            self.fail("Unsupported input unexpectedly reached the local model")

        adapter = LocalTriage(self.corpus, vector, must_not_extract)
        for text, confidence in (("Голова кружится.", 0.2), ("Если болит в груди, куда обращаться?", None),
                                 ("Не было боли в груди.", None), ("Алло, [неразборчиво].", None)):
            with self.subTest(text=text):
                data = self.input.model_copy(update={"transcript": [TranscriptSegment(
                    id=uuid4(), speaker="caller", start_ms=0, end_ms=1000, text=text, confidence=confidence,
                )]})
                result = await adapter.analyze(data)
                self.assertEqual(result.suggestion.status, "insufficient_data")
                self.assertFalse(result.facts)
                self.assertFalse(result.questions)

    async def test_conflicting_and_manually_corrected_facts(self):
        data = self.input.model_copy(deep=True)
        data.transcript.append(TranscriptSegment(id=uuid4(), speaker="caller", start_ms=29_000, end_ms=30_000,
                                                 text="Ему 62 года."))
        adapter = LocalTriage(self.corpus, vector, empty_observations)
        result = await adapter.analyze(data)
        age = next(fact for fact in result.facts if fact.code == "age")
        self.assertEqual((age.status, age.value, len(age.evidence_segment_ids)), ("conflict", None, 2))
        self.assertEqual(next(q for q in result.questions if q.fact_code == "age").status, "needs_review")

        data.manual_facts = [Fact(code="age", status="known", value=63, unit="years", source="dispatcher")]
        corrected = await adapter.analyze(data)
        self.assertNotIn("age", [fact.code for fact in corrected.facts])
        self.assertEqual(next(q for q in corrected.questions if q.fact_code == "age").status, "answered")

    async def test_optional_labelled_fact_is_evidence_bound_and_manual_wins(self):
        turn = TranscriptSegment(id=uuid4(), speaker="caller", start_ms=0, end_ms=1000,
                                 text="Удар головой: нет.")
        data = self.input.model_copy(update={"transcript": [turn]})
        def invented(_):
            return Observations.model_validate({"symptoms": [
                {"turn": 1, "quote": turn.text, "code": "head_impact", "value": True},
                {"turn": 1, "quote": turn.text, "code": "regained_consciousness", "value": True},
            ], "numbers": [], "pressures": []})
        adapter = LocalTriage(self.corpus, vector, invented, extract_only=True)
        result = await adapter.analyze(data)
        self.assertEqual([(f.code, f.value, f.evidence_segment_ids) for f in result.facts],
                         [("head_impact", False, [turn.id])])
        self.assertIsNone(result.suggestion.priority)
        data.manual_facts = [Fact(code="head_impact", status="known", value=True, source="dispatcher")]
        result = await adapter.analyze(data)
        self.assertFalse(result.facts)

    async def test_provider_failure_preserves_grounded_facts(self):
        def unavailable(_):
            raise AIUnavailable("test provider down")

        result = await LocalTriage(
            self.corpus,
            vector,
            unavailable,
        ).analyze(self.input)

        self.assertEqual(
            result.suggestion.status,
            "insufficient_data",
        )

        self.assertEqual(
            result.based_on_input_revision,
            self.input.input_revision,
        )

        self.assertIsNone(result.suggestion.priority)
        self.assertFalse(result.questions)

        facts = {
            fact.code: fact.model_dump(mode="json")
            for fact in result.facts
        }

        expected = {
            fact["code"]: fact
            for fact in self.cases["first_call"]["expected_facts"]
        }

        self.assertEqual(facts, expected)


    async def test_analysis_deadline_preserves_grounded_facts(self):
        release = Event()

        def blocked(turns):
            release.wait(1)
            return empty_observations(turns)

        adapter = LocalTriage(
            self.corpus,
            vector,
            blocked,
            timeout_seconds=0.02,
        )

        try:
            result = await adapter.analyze(self.input)

            self.assertEqual(
                result.suggestion.status,
                "insufficient_data",
            )

            self.assertIsNone(result.suggestion.priority)
            self.assertFalse(result.questions)

            facts = {
                fact.code: fact.model_dump(mode="json")
                for fact in result.facts
            }

            expected = {
                fact["code"]: fact
                for fact in self.cases["first_call"]["expected_facts"]
            }

            self.assertEqual(facts, expected)

        finally:
            release.set()


    async def test_approved_fixture_rule_requires_verified_values_on_current_turns(self):
        config = self.corpus.model_dump()
        config["review_status"] = "approved"
        config["scenarios"][0]["approved_rule"] = {
            "priority": "yellow", "when": {"age": 67}, "reason": "Метка тестового правила.",
        }
        adapter = LocalTriage(ScenarioCorpus.model_validate(config), vector, empty_observations)
        result = await adapter.analyze(self.input)
        self.assertEqual((result.suggestion.status, result.suggestion.priority), ("ready", "yellow"))
        self.assertEqual(len(result.suggestion.evidence_segment_ids), 2)

        data = self.input.model_copy(deep=True)
        data.transcript = [turn for turn in data.transcript if "Шестьдесят" not in turn.text]
        data.manual_facts = [Fact(code="age", status="known", value=67, unit="years", source="dispatcher")]
        unmatched = await adapter.analyze(data)
        self.assertIsNone(unmatched.suggestion.priority)
        self.assertEqual(unmatched.suggestion.status, "insufficient_data")

    async def test_long_repeated_dialogue(self):
        data = self.input.model_copy(deep=True)

        received_turns = []

        def extract(turns):
            received_turns.extend(turns)
            return empty_observations(turns)

        for index in range(120):
            data.transcript.append(
                TranscriptSegment(
                    id=uuid4(),
                    speaker="caller",
                    start_ms=60_000 + index * 3000,
                    end_ms=61_000 + index * 3000,
                    text="Кружится голова.",
                    confidence=0.95,
                )
            )

        adapter = LocalTriage(
            self.corpus,
            vector,
            extract,
        )

        result = await adapter.analyze(data)

        facts = {
            fact.code: fact
            for fact in result.facts
        }

        self.assertIn("dizziness", facts)
        self.assertEqual(
            facts["dizziness"].value,
            True,
        )

        # All repeated evidence remains available.
        self.assertGreaterEqual(
            len(facts["dizziness"].evidence_segment_ids),
            120,
        )

        # Only one identical turn reaches the LLM.
        repeated = [
            turn
            for turn in received_turns
            if turn.text == "Кружится голова."
        ]

        self.assertEqual(len(repeated), 1)

        self.assertLess(
            len(received_turns),
            len(data.transcript),
        )

        self.assertIsNone(
            result.suggestion.priority
        )

    async def test_long_unique_dialogue_has_bounded_model_input(self):
        data = self.input.model_copy(deep=True)

        received_turns = []

        def extract(turns):
            received_turns.extend(turns)
            return empty_observations(turns)

        for index in range(200):
            data.transcript.append(
                TranscriptSegment(
                    id=uuid4(),
                    speaker="caller",
                    start_ms=60_000 + index * 3000,
                    end_ms=61_000 + index * 3000,
                    text=(
                        f"Повтор сообщения номер {index}. "
                        "Кружится голова."
                    ),
                    confidence=0.95,
                )
            )

        adapter = LocalTriage(
            self.corpus,
            vector,
            extract,
        )

        result = await adapter.analyze(data)

        facts = {
            fact.code: fact
            for fact in result.facts
        }

        self.assertIn("dizziness", facts)
        self.assertIn("age", facts)

        self.assertIs(
            facts["dizziness"].value,
            True,
        )

        self.assertGreaterEqual(
            len(facts["dizziness"].evidence_segment_ids),
            200,
        )

        self.assertGreater(
            len(received_turns),
            0,
        )

        self.assertLessEqual(
            len(received_turns),
            20,
        )

        self.assertLessEqual(
            sum(
                len(turn.text) + 8
                for turn in received_turns
            ),
            1200,
        )

        self.assertIsNone(result.suggestion.priority)

    async def test_embedding_failure_preserves_facts(self):
        def failing_encoder(text):
            if text.startswith("query:"):
                raise AIUnavailable("Embedding unavailable")

            return vector(text)

        adapter = LocalTriage(
            self.corpus,
            failing_encoder,
            empty_observations,
        )

        result = await adapter.analyze(self.input)

        self.assertEqual(
            result.suggestion.status,
            "insufficient_data",
        )

        self.assertIsNone(result.suggestion.priority)
        self.assertFalse(result.questions)

        facts = {
            fact.code: fact.model_dump(mode="json")
            for fact in result.facts
        }

        expected = {
            fact["code"]: fact
            for fact in self.cases["first_call"]["expected_facts"]
        }

        self.assertEqual(facts, expected)
