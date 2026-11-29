import asyncio
import os
from unittest.mock import AsyncMock

import pytest


def test_configured_ai_lifespan_connects_ports(monkeypatch, tmp_path):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app import main
    from backend.app.ai.speech import FasterWhisperSpeech
    from backend.app.ai.triage import ScenarioCorpus
    from backend.app.services.analysis import PROTOCOL
    from backend.app.services.database_triage import DatabaseTriage
    from backend.app.services.script_validation import scenario_version
    from uuid import uuid4

    fake_triage = object()
    seen = []
    def load(corpus_path, model_dir, **kwargs):
        corpus = ScenarioCorpus.model_validate_json(corpus_path.read_bytes())
        assert corpus.protocol_version == PROTOCOL and corpus.review_status == "draft"
        assert model_dir == tmp_path
        assert kwargs['extract_only'] is True
        return fake_triage
    async def measure(port, cache, interval):
        seen.append((port, cache, interval))
        await asyncio.Event().wait()
    monkeypatch.setattr(main, "create_local_triage", load)
    monkeypatch.setattr(main, "measurement_loop", measure)
    warmup = AsyncMock()
    monkeypatch.setattr(FasterWhisperSpeech, "warmup", warmup)
    monkeypatch.setattr(main.settings, "ASR_PROVIDER", "whisper")
    monkeypatch.setattr(main.settings, "ASR_MODEL_PATH", tmp_path)
    monkeypatch.setattr(main.settings, "AI_E5_MODEL_PATH", tmp_path)
    monkeypatch.setattr(main.settings, "DEMO_STRESS_DISPATCHER_IDS", [uuid4()])
    monkeypatch.setattr(main.settings, "DASHBOARD_AGGREGATION_ENABLED", False)
    monkeypatch.setattr(main.app.state, "speech_port_factory", None, raising=False)
    monkeypatch.setattr(main.app.state, "stress_port_factory", None, raising=False)
    monkeypatch.setattr(main.app.state, "triage_port_factory", None, raising=False)

    async def scenario():
        async with main.lifespan(main.app):
            coordinator = main.app.state.analysis_coordinator
            assert isinstance(coordinator.port, DatabaseTriage)
            assert coordinator.port.local is fake_triage
            assert coordinator.corpus == coordinator.port.corpus
            assert coordinator.allowed_versions == {
                item.id: scenario_version(coordinator.corpus.protocol_version, item)
                for item in coordinator.corpus.scenarios
                if item.id in {"dizziness", "chest_pain", "breathing_complaint", "consciousness_loss_report"}
            }
            assert coordinator.allowed_versions
            assert type(main.app.state.speech_port_factory()) is FasterWhisperSpeech
            warmup.assert_awaited_once()
            await asyncio.sleep(0)
            from backend.app.ai.stress import ExperimentalStress
            assert isinstance(seen[0][0], ExperimentalStress)
        assert main.app.state.analysis_coordinator is None
    asyncio.run(scenario())


@pytest.mark.parametrize("available", [True, False])
def test_gigaam_lifespan_selects_only_gigaam(monkeypatch, tmp_path, available):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app import main
    from backend.app.ai.gigaam_speech import GigaAMSpeech
    from backend.app.ai.ports import AIUnavailable
    from backend.app.ai.speech import FasterWhisperSpeech

    whisper_warmup = AsyncMock()
    gigaam_warmup = AsyncMock(side_effect=None if available else AIUnavailable("worker unavailable"))
    monkeypatch.setattr(FasterWhisperSpeech, "warmup", whisper_warmup)
    monkeypatch.setattr(GigaAMSpeech, "warmup", gigaam_warmup)
    monkeypatch.setattr(main.settings, "ASR_PROVIDER", "gigaam")
    monkeypatch.setattr(main.settings, "ASR_MODEL_PATH", tmp_path)
    monkeypatch.setattr(main.settings, "AI_E5_MODEL_PATH", None)
    monkeypatch.setattr(main.settings, "DEMO_STRESS_DISPATCHER_IDS", [])
    monkeypatch.setattr(main.settings, "DASHBOARD_AGGREGATION_ENABLED", False)
    monkeypatch.setattr(main.app.state, "speech_port_factory", None, raising=False)
    monkeypatch.setattr(main.app.state, "triage_port_factory", None, raising=False)

    async def scenario():
        async with main.lifespan(main.app):
            gigaam_warmup.assert_awaited_once()
            whisper_warmup.assert_not_awaited()
            if available:
                assert type(main.app.state.speech_port_factory()) is GigaAMSpeech
            else:
                assert main.app.state.speech_port_factory is None
        assert main.app.state.speech_port_factory is None

    asyncio.run(scenario())
