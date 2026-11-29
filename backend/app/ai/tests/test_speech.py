import asyncio
import base64
import sys
import unittest
from importlib.util import find_spec
from math import pi, sin
from threading import get_ident
from types import ModuleType, SimpleNamespace
from uuid import uuid4

from backend.app.ai.ports import AIUnavailable
from backend.app.ai.speech import FasterWhisperSpeech
from backend.app.schemas.models import AudioChunk, Speaker


def chunk(call_id, speaker: Speaker, seq, start_ms, duration_ms, *, voiced=False):
    amplitude = {"dispatcher": 1000, "caller": 2000}[speaker] if voiced else 0
    sample = amplitude.to_bytes(2, "little", signed=True) + (-amplitude).to_bytes(2, "little", signed=True)
    pcm = sample * (8 * duration_ms)
    return AudioChunk(
        call_id=call_id,
        speaker=speaker,
        seq=seq,
        start_ms=start_ms,
        pcm_s16le_b64=base64.b64encode(pcm).decode("ascii"),
    )


class KnownSpeechModel:
    def __init__(self, model, *, device, compute_type):
        pass

    def transcribe(self, audio, *, language, **kwargs):
        assert language == "ru"
        text = " У отца кружится голова. " if max(audio) > 0.05 else " Скорая помощь. "
        return iter([SimpleNamespace(start=-0.25, end=30.0, text=text)]), None


@unittest.skipUnless(find_spec("numpy"), "Requires NumPy from the Faster Whisper runtime")
class SpeechPortTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_transcription(self):
        await self.speech.open(self.call_id)

        self.addAsyncCleanup(
            self.speech.close,
            self.call_id,
        )

        # Первая секунда речи.
        batches = await self.speech.push(
            chunk(
                self.call_id,
                "caller",
                0,
                0,
                1000,
                voiced=True,
            )
        )

        # Окончательной реплики ещё нет.
        self.assertEqual(batches, [])

        partial = await self.speech.preview(
            self.call_id,
            "caller",
        )

        self.assertIsNotNone(partial)

        self.assertEqual(
            partial.type,
            "transcript.partial",
        )

        self.assertEqual(partial.speaker, "caller")
        self.assertTrue(partial.text)

        # Без нового аудио повторного результата нет.
        self.assertIsNone(
            await self.speech.preview(
                self.call_id,
                "caller",
            )
        )

        # Добавляем ещё секунду речи.
        await self.speech.push(
            chunk(
                self.call_id,
                "caller",
                1,
                1000,
                1000,
                voiced=True,
            )
        )

        updated = await self.speech.preview(
            self.call_id,
            "caller",
        )

        self.assertIsNotNone(updated)
        self.assertEqual(updated.start_ms, 0)

        # Добавляем паузу для завершения реплики.
        final = await self.speech.push(
            chunk(
                self.call_id,
                "caller",
                2,
                2000,
                1000,
            )
        )

        self.assertEqual(len(final), 1)
        self.assertTrue(final[0].final_segments)

        # Предварительный текст должен очиститься.
        cleared = await self.speech.preview(
            self.call_id,
            "caller",
        )

        self.assertIsNotNone(cleared)
        self.assertEqual(cleared.text, "")

        # Повторная финализация не создаёт дубликаты.
        self.assertEqual(
            await self.speech.flush(self.call_id),
            [],
        )

    async def test_partial_cadence_and_overload_clear_are_per_speaker(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        for seq in range(4):
            for speaker in ("caller", "dispatcher"):
                await self.speech.push(chunk(self.call_id, speaker, seq, seq * 250, 250, voiced=True))
                if seq < 3:
                    self.assertIsNone(await self.speech.preview(self.call_id, speaker))

        self.assertIsNone(await self.speech.preview(self.call_id, "caller", allow_inference=False))
        self.assertTrue((await self.speech.preview(self.call_id, "caller")).text)
        self.assertTrue((await self.speech.preview(self.call_id, "dispatcher")).text)
        for seq in range(4, 7):
            await self.speech.push(chunk(self.call_id, "caller", seq, seq * 250, 250, voiced=True))
            if seq < 6:
                self.assertIsNone(await self.speech.preview(self.call_id, "caller"))
        self.assertTrue((await self.speech.preview(self.call_id, "caller")).text)

        await self.speech.push(chunk(self.call_id, "caller", 7, 1750, 700))
        cleared = await self.speech.preview(self.call_id, "caller", allow_inference=False)
        self.assertEqual((cleared.start_ms, cleared.text), (0, ""))
        self.assertIsNone(await self.speech.preview(self.call_id, "dispatcher"))

    async def test_low_confidence_loop_does_not_reach_final_transcript(self):
        repeated = "I cannot. I cannot. I cannot."

        class RepetitionModel(KnownSpeechModel):
            def transcribe(self, audio, **options):
                assert options.get("no_repeat_ngram_size", 0) == 0
                return iter([
                    SimpleNamespace(start=0, end=.4, text=repeated, avg_logprob=-1.5, compression_ratio=3),
                    SimpleNamespace(start=.4, end=.8, text=repeated, avg_logprob=-.2, compression_ratio=3),
                ]), None

        self.provider.WhisperModel = RepetitionModel
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True))
        batch, = await self.speech.flush(self.call_id)
        self.assertEqual([(segment.start_ms, segment.text) for segment in batch.final_segments], [(400, repeated)])

    async def test_isolated_subtitle_credit_is_dropped_without_losing_speech(self):
        class CreditModel(KnownSpeechModel):
            def transcribe(self, audio, **kwargs):
                return iter([
                    SimpleNamespace(start=0, end=.2, text="Редактор субтитров Н.Закомолдина"),
                    SimpleNamespace(start=.2, end=.4, text="Редактор субтитров И.Бойкова"),
                    SimpleNamespace(start=.4, end=.6, text="Корректор субтитров А. Б. Иванова."),
                    SimpleNamespace(start=.6, end=1, text="Алло, возраст 23."),
                ]), None

        self.provider.WhisperModel = CreditModel
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True))
        preview = await self.speech.preview(self.call_id, "caller")
        self.assertEqual(preview.text, "Алло, возраст 23.")
        batch, = await self.speech.flush(self.call_id)
        self.assertEqual([s.text for s in batch.final_segments], [preview.text])

    async def test_low_confidence_closing_credit_is_ignored(self):
        class CreditModel(KnownSpeechModel):
            def transcribe(self, audio, **kwargs):
                return iter([
                    SimpleNamespace(start=0, end=.4, text="Продолжение следует.", avg_logprob=-1.2),
                    SimpleNamespace(start=.4, end=1, text="Продолжение следует.", avg_logprob=-.2),
                ]), None

        self.provider.WhisperModel = CreditModel
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True))
        batch, = await self.speech.flush(self.call_id)
        self.assertEqual([(s.start_ms, s.text) for s in batch.final_segments], [(400, "Продолжение следует.")])

    def setUp(self):
        self.provider = ModuleType("faster_whisper")
        self.provider.WhisperModel = KnownSpeechModel
        previous_provider = sys.modules.get("faster_whisper")
        if previous_provider is None:
            self.addCleanup(sys.modules.pop, "faster_whisper", None)
        else:
            self.addCleanup(sys.modules.__setitem__, "faster_whisper", previous_provider)
        sys.modules["faster_whisper"] = self.provider
        self.speech = FasterWhisperSpeech("test-model", device="cpu", compute_type="int8")
        self.call_id = uuid4()

    async def test_silence_finalizes_known_russian_speech_within_received_audio(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)

        silence = chunk(self.call_id, "dispatcher", 0, 0, 500)
        voice = chunk(self.call_id, "dispatcher", 1, 900, 500, voiced=True)
        end = chunk(self.call_id, "dispatcher", 2, 1400, 800)

        self.assertEqual(await self.speech.push(silence), [])
        self.assertEqual(await self.speech.push(voice), [])
        batch, = await self.speech.push(end)
        segment, = batch.final_segments
        self.assertEqual(batch.call_id, self.call_id)
        self.assertEqual(segment.speaker, "dispatcher")
        self.assertEqual(segment.text, "Скорая помощь.")
        self.assertEqual(segment.start_ms, 900)
        self.assertLessEqual(segment.end_ms, 2200)
        self.assertGreaterEqual(segment.end_ms, 1400)
        self.assertIsNone(segment.confidence)
        self.assertEqual(await self.speech.flush(self.call_id), [])

    async def test_configured_decoder_options_are_forwarded(self):
        options = []
        class InspectModel(KnownSpeechModel):
            def transcribe(self, audio, **kwargs):
                options.append(kwargs)
                return super().transcribe(audio, **kwargs)

        self.provider.WhisperModel = InspectModel
        self.speech = FasterWhisperSpeech("test-model", device="cpu", compute_type="int8", beam_size=7, hotwords="возраст давление")
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True))
        await self.speech.preview(self.call_id, "caller")
        await self.speech.flush(self.call_id)
        self.assertEqual([call["beam_size"] for call in options], [1, 7])
        self.assertEqual(options[1]["hotwords"], "возраст давление")
        self.assertFalse(options[1]["condition_on_previous_text"])

    async def test_resending_audio_does_not_repeat_a_final_segment(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)

        voice = chunk(self.call_id, "caller", 0, 0, 500, voiced=True)
        end = chunk(self.call_id, "caller", 1, 500, 1000)

        with self.assertRaisesRegex(ValueError, "AUDIO_SEQ_GAP"):
            await self.speech.push(end)
        self.assertEqual(await self.speech.push(voice), [])
        with self.assertRaisesRegex(ValueError, "AUDIO_SEQ_CONFLICT"):
            await self.speech.push(chunk(self.call_id, "caller", 0, 0, 500))
        with self.assertRaisesRegex(ValueError, "overlap"):
            await self.speech.push(chunk(self.call_id, "caller", 1, 450, 1000))
        self.assertEqual(len(await self.speech.push(end)), 1)
        self.assertEqual(await self.speech.push(voice), [])
        self.assertEqual(await self.speech.push(end), [])
        self.assertEqual(await self.speech.flush(self.call_id), [])

    async def test_acoustics_use_only_dispatcher_audio_and_expire_with_the_window(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        tone = b"".join(
            int(4000 * sin(2 * pi * index / 80)).to_bytes(2, "little", signed=True)
            for index in range(80)
        ) * 200
        encoded_tone = base64.b64encode(tone).decode("ascii")
        updates = []
        for seq in range(40):
            caller = chunk(self.call_id, "caller", seq, seq * 1000, 1000)
            caller.pcm_s16le_b64 = encoded_tone
            batches = await self.speech.push(caller)
            self.assertTrue(all(batch.dispatcher_acoustics is None for batch in batches))

            dispatcher = chunk(self.call_id, "dispatcher", seq, seq * 1000, 1000)
            if seq < 10:
                dispatcher.pcm_s16le_b64 = encoded_tone
            batches = await self.speech.push(dispatcher)
            updates.extend(batch.dispatcher_acoustics for batch in batches if batch.dispatcher_acoustics is not None)

        first, second = updates
        self.assertEqual(first.speaker, "dispatcher")
        self.assertEqual((first.features.window_start_ms, first.features.window_end_ms), (0, 30_000))
        self.assertEqual((first.features.quality, first.features.voiced_seconds), ("good", 10))
        self.assertAlmostEqual(first.features.pitch_median_hz, 200, delta=5)
        self.assertEqual(first.features.pause_ratio, 0.667)
        self.assertEqual((second.features.window_start_ms, second.features.window_end_ms), (10_000, 40_000))
        self.assertEqual(second.features.quality, "unavailable")
        self.assertIsNone(second.features.pitch_median_hz)

    async def test_endpoint_preserves_quiet_audio_contiguous_with_the_speech_onset(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)

        await self.speech.push(chunk(self.call_id, "dispatcher", 0, 0, 120))
        await self.speech.push(chunk(self.call_id, "dispatcher", 1, 120, 500, voiced=True))
        batch, = await self.speech.flush(self.call_id)
        segment, = batch.final_segments
        self.assertEqual((segment.start_ms, segment.end_ms), (0, 620))

    async def test_continuous_speech_finalizes_at_a_bounded_window(self):
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)

        segments = []

        # Передаём 10 секунд непрерывной речи.
        for seq in range(10):
            frame = chunk(
                self.call_id,
                "caller",
                seq,
                seq * 1000,
                1000,
                voiced=True,
            )

            batches = await self.speech.push(frame)

            if seq == 7:
                self.assertEqual(len(batches), 1)
                self.assertEqual(
                    len(batches[0].final_segments), 1
                )
            else:
                self.assertEqual(batches, [])

            for batch in batches:
                segments.extend(batch.final_segments)

        # Проверяем реплики, полученные до завершения звонка.
        self.assertEqual(
            [(s.start_ms, s.end_ms) for s in segments],
            [
                (0, 8000),
            ],
        )

        # Обрабатываем остаток речи.
        remaining = await self.speech.flush(self.call_id)

        self.assertEqual(len(remaining), 1)
        segments.extend(remaining[0].final_segments)

        self.assertEqual(
            [(s.start_ms, s.end_ms) for s in segments],
            [
                (0, 8000),
                (8000, 10000),
            ],
        )

        # Проверяем отсутствие дубликатов.
        self.assertEqual(
            len({s.id for s in segments}),
            len(segments),
        )

        # Повторное завершение не должно создавать реплики.
        self.assertEqual(
            await self.speech.flush(self.call_id),
            [],
        )

    async def test_custom_window_is_used_by_the_stream(self):
        self.speech = FasterWhisperSpeech("test-model", device="cpu", compute_type="int8",
                                         window_ms=2500, end_silence_ms=400)
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        self.assertEqual(await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True)), [])
        self.assertEqual(await self.speech.push(chunk(self.call_id, "caller", 1, 1000, 1000, voiced=True)), [])
        batch, = await self.speech.push(chunk(self.call_id, "caller", 2, 2000, 1000, voiced=True))
        self.assertEqual((batch.final_segments[0].start_ms, batch.final_segments[0].end_ms), (0, 2500))
        tail, = await self.speech.push(chunk(self.call_id, "caller", 3, 3000, 400))
        self.assertEqual(tail.final_segments[0].start_ms, 2500)

    async def test_flush_preserves_roles_and_ids_when_the_same_call_is_replayed(self):
        dispatcher = chunk(self.call_id, "dispatcher", 0, 200, 400, voiced=True)
        caller = chunk(self.call_id, "caller", 0, 100, 500, voiced=True)

        async def replay():
            await self.speech.open(self.call_id)
            try:
                self.assertEqual(await self.speech.push(dispatcher), [])
                self.assertEqual(await self.speech.push(caller), [])
                batch, = await self.speech.flush(self.call_id)
                self.assertEqual(await self.speech.flush(self.call_id), [])
                return batch.final_segments
            finally:
                await self.speech.close(self.call_id)

        first, second = await replay()
        self.assertEqual(
            (first.speaker, first.text, first.start_ms, first.end_ms),
            ("caller", "У отца кружится голова.", 100, 600),
        )
        self.assertEqual(
            (second.speaker, second.text, second.start_ms, second.end_ms),
            ("dispatcher", "Скорая помощь.", 200, 600),
        )
        self.assertNotEqual(first.id, second.id)
        self.assertEqual([first.id, second.id], [segment.id for segment in await replay()])
        with self.assertRaisesRegex(ValueError, "not open"):
            await self.speech.push(caller)

    async def test_model_load_and_lazy_inference_failures_are_reported_as_unavailable(self):
        class BrokenLoad:
            def __init__(self, *args, **kwargs):
                raise OSError("weights unavailable")

        self.provider.WhisperModel = BrokenLoad
        with self.assertRaises(AIUnavailable):
            await self.speech.open(self.call_id)

        class RetryableInference(KnownSpeechModel):
            failed = False

            def transcribe(self, audio, **options):
                recognized, info = super().transcribe(audio, **options)

                def segments():
                    yield from recognized
                    if not self.failed:
                        self.failed = True
                        raise RuntimeError("decoder unavailable")

                return segments(), info

        self.provider.WhisperModel = RetryableInference
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 500, voiced=True))
        end = chunk(self.call_id, "caller", 1, 500, 1000)
        with self.assertRaises(AIUnavailable):
            await self.speech.push(end)
        batch, = await self.speech.push(end)
        self.assertEqual(len(batch.final_segments), 1)

    async def test_warmup_and_call_lifecycles_share_one_model_off_the_event_loop(self):
        loop_thread = get_ident()
        initialized = False

        class OneLoadModel(KnownSpeechModel):
            def __init__(self, model, *, device, compute_type):
                nonlocal initialized
                assert get_ident() != loop_thread
                assert (model, device, compute_type) == ("test-model", "cpu", "int8")
                assert not initialized
                initialized = True

            def transcribe(self, audio, **options):
                assert get_ident() != loop_thread
                return super().transcribe(audio, **options)

        self.provider.WhisperModel = OneLoadModel
        await asyncio.gather(self.speech.warmup(), self.speech.warmup())
        for call_id in [self.call_id, uuid4()]:
            await self.speech.open(call_id)
            try:
                await self.speech.push(chunk(call_id, "dispatcher", 0, 0, 200, voiced=True))
                self.assertEqual(len(await self.speech.flush(call_id)), 1)
            finally:
                await self.speech.close(call_id)

    async def test_cuda_startup_failure_switches_to_cpu(self):
        devices = []

        class Model(KnownSpeechModel):
            def __init__(self, model, *, device, compute_type):
                devices.append((device, compute_type))
                if device == "cuda":
                    raise RuntimeError("CUDA initialization failed")

        self.provider.WhisperModel = Model
        self.speech = FasterWhisperSpeech("test-model", device="cuda", compute_type="float16", cpu_fallback=True)
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        self.assertEqual(devices, [("cuda", "float16"), ("cpu", "int8")])
        self.assertTrue(self.speech.fallback_active)
        self.assertEqual(self.speech.device, "cpu")
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 1000, voiced=True))
        self.assertIsNone(await self.speech.preview(self.call_id, "caller"))
        self.assertEqual(len((await self.speech.flush(self.call_id))[0].final_segments), 1)

    async def test_cuda_inference_failure_retries_window_once_without_duplicate_segments(self):
        devices = []

        class Model(KnownSpeechModel):
            def __init__(self, model, *, device, compute_type):
                self.device = device
                devices.append((device, compute_type))

            def transcribe(self, audio, **options):
                recognized, info = super().transcribe(audio, **options)
                if self.device == "cuda" and max(audio) > 0:
                    def broken():
                        yield from recognized
                        raise RuntimeError("CUDA inference failed")
                    return broken(), info
                return recognized, info

        self.provider.WhisperModel = Model
        self.speech = FasterWhisperSpeech("test-model", device="cuda", compute_type="float16", cpu_fallback=True)
        await self.speech.open(self.call_id)
        self.addAsyncCleanup(self.speech.close, self.call_id)
        await self.speech.push(chunk(self.call_id, "caller", 0, 0, 500, voiced=True))
        batch, = await self.speech.flush(self.call_id)
        self.assertEqual(len(batch.final_segments), 1)
        self.assertEqual(devices, [("cuda", "float16"), ("cpu", "int8")])
        self.assertEqual(await self.speech.flush(self.call_id), [])
