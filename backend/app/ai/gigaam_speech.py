"""Local GigaAM adapter retaining the existing PCM window and SpeechPort contracts.

First integration: each completed utterance is decoded independently. No model
state is shared across callers; incremental packet inference is inside the
local worker, not yet across WebSocket messages.
"""
import asyncio
import json
import logging
import time
from http.client import HTTPConnection, HTTPException
from uuid import UUID, uuid5

from backend.app.ai.ports import AIUnavailable
from backend.app.ai.speech import FasterWhisperSpeech, _Window
from backend.app.schemas.models import Speaker, TranscriptSegment

logger = logging.getLogger(__name__)


class GigaAMSpeech(FasterWhisperSpeech):
    """Reuse the established windowing, deduplication and acoustic bookkeeping.

    Override all model operations; no Whisper model is loaded.
    """
    def __init__(self, *, port: int = 8766, timeout_seconds: float = 45,
                 window_ms: int = 8000, end_silence_ms: int = 650):
        super().__init__("gigaam-local", device="cpu", compute_type="float32",
                         window_ms=window_ms, end_silence_ms=end_silence_ms)
        self._port = port
        self._timeout = timeout_seconds

    def _request(self, method: str, path: str, pcm: bytes | None = None) -> dict:
        connection = HTTPConnection("127.0.0.1", self._port, timeout=self._timeout)
        try:
            headers = {"Content-Type": "application/octet-stream"} if pcm is not None else {}
            connection.request(method, path, body=pcm, headers=headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    raise AIUnavailable("Local GigaAM request failed")
                result = json.loads(response.read(65536))
            if not isinstance(result, dict):
                raise AIUnavailable("Invalid GigaAM response")
            return result
        except (OSError, HTTPException, ValueError) as exc:
            raise AIUnavailable("Local GigaAM unavailable") from exc
        finally:
            connection.close()

    async def warmup(self) -> None:
        result = await asyncio.to_thread(self._request, "GET", "/health")
        if result.get("status") != "ok" or result.get("model") != "v4_rnnt":
            raise AIUnavailable("Unexpected GigaAM worker")

    def _transcribe(self, call_id: UUID, speaker: Speaker, window: _Window,
                    *, preview: bool = False) -> list[TranscriptSegment]:
        if not window.pcm or window.end_ms <= window.start_ms:
            return []
        started = time.perf_counter()
        result = self._request("POST", "/transcribe", window.pcm)
        text = result.get("text")
        if not isinstance(text, str) or len(text) > 4000:
            raise AIUnavailable("Invalid GigaAM transcript")
        text = text.strip()
        logger.info("ASR provider=gigaam speaker=%s audio=%.3fs processing=%.3fs empty=%s",
                    speaker, (window.end_ms - window.start_ms) / 1000,
                    time.perf_counter() - started, not text)
        if not text:
            return []
        return [TranscriptSegment(
            id=uuid5(call_id, f"{speaker}:{window.start_ms}:{window.end_ms}"),
            speaker=speaker, text=text, start_ms=window.start_ms, end_ms=window.end_ms,
        )]
