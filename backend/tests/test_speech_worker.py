import asyncio
import base64
from uuid import uuid4

from backend.app.schemas.models import AudioChunk, SpeechBatch, TranscriptSegment
from backend.app.websocket.audio_buffer import AudioBuffer
from backend.app.websocket.speech_worker import SpeechWorker


class Store:
    def __init__(self):
        self.transitions = []

    async def transition(self, status, batches=()):
        self.transitions.append((status, list(batches)))
        return True


class Port:
    def __init__(self, fail=False):
        self.events = []
        self.fail = fail

    async def open(self, call_id):
        self.events.append("open")

    async def push(self, chunk):
        self.events.append("push")
        if self.fail:
            raise RuntimeError("fake provider error")
        return [SpeechBatch(call_id=chunk.call_id, final_segments=[
            TranscriptSegment(id=uuid4(), speaker=chunk.speaker, text="Учебная реплика",
                              start_ms=0, end_ms=20)
        ])]

    async def flush(self, call_id):
        self.events.append("flush")
        return []

    async def close(self, call_id):
        self.events.append("close")


def test_worker_drains_then_flushes():
    async def run():
        call_id = uuid4()
        buffer = AudioBuffer(call_id)
        buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=0, start_ms=0,
                                 pcm_s16le_b64=base64.b64encode(bytes(640)).decode()))
        buffer.end()
        store, port = Store(), Port()
        await SpeechWorker(buffer, store, port).run()
        assert port.events == ["open", "push", "flush", "close"]
        assert [status for status, _ in store.transitions] == ["draining", "complete"]
        assert len(store.transitions[0][1][0].final_segments) == 1
        assert buffer.queue.empty()
        await buffer.queue.join()

    asyncio.run(run())


def test_provider_failure_closes_and_discards_queue():
    async def run():
        call_id = uuid4()
        buffer = AudioBuffer(call_id)
        for seq in range(2):
            buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=seq, start_ms=seq * 20,
                                     pcm_s16le_b64=base64.b64encode(bytes(640)).decode()))
        store, port = Store(), Port(fail=True)
        await SpeechWorker(buffer, store, port).run()
        assert store.transitions == [("failed", [])]
        assert port.events == ["open", "push", "close"]
        assert buffer.ended
        await buffer.queue.join()

    asyncio.run(run())


def test_backlog_skips_preview_but_commits_every_audio_chunk():
    class PreviewPort(Port):
        def __init__(self):
            super().__init__()
            self.preview_allowed = []

        async def preview(self, call_id, speaker, *, allow_inference):
            self.preview_allowed.append(allow_inference)
            return None

    async def run():
        call_id = uuid4()
        buffer = AudioBuffer(call_id)
        for seq in range(8):
            buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=seq, start_ms=seq * 20,
                                     pcm_s16le_b64=base64.b64encode(bytes(640)).decode()))
        store, port = Store(), PreviewPort()
        worker = SpeechWorker(buffer, store, port)
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(buffer.queue.join(), timeout=2)
        buffer.end()
        await asyncio.wait_for(task, timeout=2)
        assert port.preview_allowed[:3] == [False, False, False]
        assert port.preview_allowed[3:] == [True] * 5
        assert sum(len(batch.final_segments) for _, batches in store.transitions for batch in batches) == 8
        assert store.transitions[-1][0] == "complete"

    asyncio.run(run())


def test_open_chunks_without_results_do_not_take_the_dispatcher_database_lock():
    class EmptyPort(Port):
        async def push(self, chunk):
            self.events.append("push")
            return []

    async def run():
        call_id = uuid4()
        buffer = AudioBuffer(call_id)
        store, port = Store(), EmptyPort()
        worker = SpeechWorker(buffer, store, port)
        for seq in range(4):
            buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=seq, start_ms=seq * 20,
                                     pcm_s16le_b64=base64.b64encode(bytes(640)).decode()))
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(buffer.queue.join(), timeout=2)
        assert store.transitions == []
        assert worker.metrics["processed"] == buffer.accepted == 4
        buffer.end()
        await asyncio.wait_for(task, timeout=2)
        assert store.transitions == [("draining", []), ("complete", [])]

    asyncio.run(run())


def test_cpu_preview_disabled_and_draining_empty_chunks_only_transitions_once():
    class EmptyPort(Port):
        async def push(self, chunk):
            self.events.append("push")
            return []

        async def preview(self, call_id, speaker, *, allow_inference):
            assert not allow_inference
            return None

    async def run():
        call_id = uuid4()
        buffer = AudioBuffer(call_id, capacity=240)
        store, port = Store(), EmptyPort()
        worker = SpeechWorker(buffer, store, port, preview_enabled=False)
        for seq in range(80):
            buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=seq, start_ms=seq * 250,
                                     pcm_s16le_b64=base64.b64encode(bytes(8000)).decode()))
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(buffer.queue.join(), timeout=2)
        for seq in range(80, 160):
            buffer.accept(AudioChunk(call_id=call_id, speaker="caller", seq=seq, start_ms=seq * 250,
                                     pcm_s16le_b64=base64.b64encode(bytes(8000)).decode()))
        buffer.end()
        await asyncio.wait_for(task, timeout=2)
        assert worker.metrics["processed"] == 160
        assert store.transitions == [("draining", []), ("complete", [])]

    asyncio.run(run())
