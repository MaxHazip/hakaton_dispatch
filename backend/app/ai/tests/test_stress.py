from pathlib import Path
import unittest

from backend.app.ai.stress import ExperimentalStress
from backend.app.schemas.models import AcousticFeatures, Baseline, StressInput


FIXTURE = Path(__file__).resolve().parents[4] / "contracts" / "examples" / "stress-input.json"


class ExperimentalStressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = ExperimentalStress()
        self.data = StressInput.model_validate_json(FIXTURE.read_text(encoding="utf-8"))

    async def test_short_shift_with_poor_audio_has_no_score(self):
        result = await self.adapter.analyze(self.data)
        self.assertEqual((result.status, result.zone, result.score, result.quality),
                         ("insufficient_data", "unknown", None, "low"))

    async def test_workload_can_be_scored_without_audio(self):
        data = self.data
        data.acoustics = None
        data.workload.shift_elapsed_seconds = 8 * 3600
        data.workload.calls_last_60m = 12
        data.workload.calls_this_shift = 40
        data.workload.active_call_seconds = 900
        data.workload.high_priority_calls_last_60m = 4

        result = await self.adapter.analyze(data)

        self.assertEqual((result.status, result.zone, result.score, result.quality),
                         ("ready", "red", 75, "unavailable"))
        self.assertIn("workload_only", {factor.code for factor in result.factors})
        self.assertEqual(sum(factor.contribution for factor in result.factors), result.score)

    async def test_voice_is_compared_to_the_supplied_individual_baseline(self):
        data = self.data
        data.workload.active_call_seconds = 120
        data.acoustics = AcousticFeatures(
            window_start_ms=0, window_end_ms=30_000, voiced_seconds=12,
            speech_rate_wpm=150, pitch_median_hz=210, pause_ratio=0.45, quality="good",
        )
        data.baseline = Baseline(
            speech_rate_wpm=100, pitch_median_hz=150, pause_ratio=0.2, sample_seconds=60,
        )

        result = await self.adapter.analyze(data)

        self.assertEqual((result.status, result.zone, result.score, result.quality),
                         ("ready", "yellow", 40.14, "good"))
        scores = {factor.code: factor.contribution for factor in result.factors}
        self.assertEqual(scores["speech_rate_above_baseline"], 9)
        self.assertEqual(scores["pitch_above_baseline"], 8)
        self.assertEqual(scores["pause_ratio_above_baseline"], 8)
        self.assertNotIn("workload_only", scores)

        data.workload.active_call_seconds = 0
        result = await self.adapter.analyze(data)
        self.assertEqual((result.status, result.score), ("insufficient_data", None))

    async def test_good_quality_without_a_baseline_does_not_increase_the_score(self):
        data = self.data
        data.workload.shift_elapsed_seconds = 3600
        data.workload.active_call_seconds = 120
        data.acoustics = AcousticFeatures(
            window_start_ms=0, window_end_ms=30_000, voiced_seconds=12,
            speech_rate_wpm=220, pitch_median_hz=330, quality="good",
        )

        result = await self.adapter.analyze(data)

        data.acoustics = None
        workload_only = await self.adapter.analyze(data)
        self.assertEqual(result.score, workload_only.score)
        self.assertEqual(result.zone, "green")
        self.assertEqual(result.quality, "low")
        self.assertEqual(result.factors, workload_only.factors)
