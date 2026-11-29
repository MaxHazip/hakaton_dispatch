"""Bounded audio consumer. Acknowledgements are issued by the intake, not ASR."""
import asyncio
import logging
from time import monotonic
from backend.app.schemas.models import AudioChunk, Speaker, WSTranscriptPartial
from backend.app.ai.ports import SpeechPort
from backend.app.websocket.audio_buffer import AudioBuffer

logger = logging.getLogger(__name__)


class SpeechWorker:
    def __init__(
        self,
        buffer: AudioBuffer,
        store,
        port: SpeechPort,
        timeout: float = 30,
        preview_enabled: bool = True,
    ):
        self.buffer = buffer
        self.store = store
        self.port = port
        self.timeout = timeout
        self.preview_enabled = preview_enabled

        self.partials: dict[Speaker, WSTranscriptPartial] = {}
        self.partial_changed = asyncio.Event()
        self.metrics = dict(processed=0, queue_lag_max_ms=0.0, push_max_ms=0.0, db_max_ms=0.0,
                            preview_max_ms=0.0, preview_skipped_chunks=0)

    def track_ms(self, key: str, started: float) -> None:
        self.metrics[key] = max(self.metrics[key], round((monotonic() - started) * 1000, 1))

    def publish_partial(self, result: WSTranscriptPartial) -> None:
        if self.partials.get(result.speaker) != result:
            self.partials[result.speaker] = result
            self.partial_changed.set()

    async def read_partial(self, chunk: AudioChunk, *, allow_inference: bool) -> WSTranscriptPartial | None:
        preview = getattr(self.port, "preview", None)
        if preview is None:
            return None

        started = monotonic()
        try:
            async with asyncio.timeout(self.timeout):
                return await preview(chunk.call_id, chunk.speaker, allow_inference=allow_inference)
        except Exception as exc:
            logger.warning("Partial recognition failed: %s", type(exc).__name__)
            return WSTranscriptPartial(call_id=chunk.call_id, speaker=chunk.speaker)
        finally:
            if allow_inference:
                self.track_ms("preview_max_ms", started)

    async def run(self):
        call_id = self.buffer.call_id
        stage = "open"
        draining = False
        try:
            async with asyncio.timeout(self.timeout):
                await self.port.open(call_id)
            while True:
                if self.buffer.ended and self.buffer.queue.empty():
                    break
                try:
                    stage = "push"
                    chunk = await asyncio.wait_for(self.buffer.queue.get(), timeout=0.25)
                except TimeoutError:
                    continue
                try:
                    started = monotonic()
                    enqueued = self.buffer.enqueued_at.pop((chunk.speaker, chunk.seq), started)
                    self.track_ms("queue_lag_max_ms", enqueued)
                    async with asyncio.timeout(self.timeout):
                        batches = await self.port.push(chunk)
                    self.track_ms("push_max_ms", started)

                    cleared = None
                    previous = self.partials.get(chunk.speaker)
                    if not self.buffer.ended and previous is not None and previous.text:
                        cleared = await self.read_partial(chunk, allow_inference=False)
                        if cleared is not None:
                            # Invalidate the old frame before committing the new snapshot.
                            self.partials.pop(chunk.speaker)
                    if batches or (self.buffer.ended and not draining):
                        started = monotonic()
                        ending = self.buffer.ended
                        committed = await self.store.transition("draining" if ending else "open", batches)
                        self.track_ms("db_max_ms", started)
                        if not committed:
                            return
                        draining = ending
                    self.metrics["processed"] += 1

                    if not self.buffer.ended and self.preview_enabled:
                        oldest = next(iter(self.buffer.enqueued_at.values()), monotonic())
                        allow_preview = self.buffer.queue.qsize() <= 4 and monotonic() - oldest < 0.5
                        if not allow_preview:
                            self.metrics["preview_skipped_chunks"] += 1
                        result = cleared if cleared is not None else await self.read_partial(
                            chunk, allow_inference=allow_preview,
                        )
                        if result is not None and not self.buffer.ended and (
                            not result.text or self.buffer.queue.qsize() <= 4
                        ):
                            self.publish_partial(result)

                finally:
                    self.buffer.queue.task_done()
            if not draining and not await self.store.transition("draining"):
                return
            stage = "flush"
            async with asyncio.timeout(self.timeout):
                batches = await self.port.flush(call_id)
            await self.store.transition("complete", batches)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # No raw audio or provider exception details in logs or client responses.
            logger.warning("Speech adapter failed at %s: %s", stage, type(exc).__name__)
            self.buffer.end()
            await self.store.transition("failed")
        finally:
            self.partials.clear()
            self.partial_changed.set()
            self.buffer.end()
            try:
                async with asyncio.timeout(5):
                    await self.port.close(call_id)
            except Exception:
                pass
            while not self.buffer.queue.empty():
                self.buffer.queue.get_nowait()
                self.buffer.queue.task_done()
            self.buffer.enqueued_at.clear()
