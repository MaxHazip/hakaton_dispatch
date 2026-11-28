"""Bounded audio consumer. Acknowledgements are issued by the intake, not ASR."""
import asyncio
import logging

from backend.app.ai.ports import SpeechPort
from backend.app.websocket.audio_buffer import AudioBuffer

logger = logging.getLogger(__name__)


class SpeechWorker:
    def __init__(self, buffer: AudioBuffer, store, port: SpeechPort, timeout: float = 30):
        self.buffer, self.store, self.port = buffer, store, port
        self.timeout = timeout

    async def run(self):
        call_id = self.buffer.call_id
        stage = "open"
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
                    async with asyncio.timeout(self.timeout):
                        batches = await self.port.push(chunk)
                    if not await self.store.transition("draining" if self.buffer.ended else "open", batches):
                        return
                finally:
                    self.buffer.queue.task_done()
            if not await self.store.transition("draining"):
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
            self.buffer.end()
            try:
                async with asyncio.timeout(5):
                    await self.port.close(call_id)
            except Exception:
                pass
            while not self.buffer.queue.empty():
                self.buffer.queue.get_nowait()
                self.buffer.queue.task_done()
