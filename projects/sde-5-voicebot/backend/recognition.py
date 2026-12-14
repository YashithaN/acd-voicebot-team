"""Serial, bounded inference off the WebSocket receive loop."""
import asyncio
from dataclasses import asdict
from threading import Event
import time

from speech_to_text.local import SpeechBuffer, local_provider
from speech_to_text.error_handler import TranscriptionCancelled


class SpeechStream:
    def __init__(self, session_id, send, conversation=None):
        self.conversation = conversation
        self.session_id = session_id
        self.send = send
        self.buffer = SpeechBuffer()
        self.queue = asyncio.Queue(maxsize=4)
        self.cancel = Event()
        self.worker = asyncio.create_task(self._run())

    async def feed(self, frame=None):
        chunk = self.buffer.feed(frame) if frame is not None else self.buffer.flush()
        if chunk is None:
            return
        try:
            self.queue.put_nowait(chunk)
        except asyncio.QueueFull:
            await self.error(chunk, "Recognition is busy. Please repeat the request.")

    async def error(self, chunk, message):
        await self.send({"type": "transcript_event", "event": {
            "event_id": f"error-{self.session_id}-{chunk.sequence_id}",
            "event_type": "error", "error_code": "PROVIDER_ERROR",
            "timestamp_ms": int(time.time() * 1000), "message": message,
            "retryable": False,
        }})

    async def _run(self):
        while True:
            chunk = await self.queue.get()
            try:
                key = f"{self.session_id}-{chunk.sequence_id}"
                payload = dict(audio_data=chunk.data, audio_format=chunk.audio_format,
                               sequence_number=chunk.sequence_id, start_ms=round(chunk.timestamp * 1000),
                               session_id=self.session_id, correlation_id=key, chunk_id=key)
                try:
                    events = await asyncio.to_thread(local_provider().transcribe, payload, self.cancel)
                except TranscriptionCancelled:
                    return
                except Exception:
                    await self.error(chunk, "Local speech recognition failed. Check the model settings.")
                    continue
                for event in events:
                    if not self.cancel.is_set():
                        await self.send({"type": "transcript_event", "event": asdict(event)})
                        if self.conversation and event.segment and event.segment.is_final:
                            await self.conversation.reply(event)
            finally:
                self.queue.task_done()

    async def finish(self):
        await self.feed()
        await asyncio.wait_for(self.queue.join(), 90)

    async def close(self):
        self.cancel.set()
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        if self.conversation:
            await asyncio.to_thread(self.conversation.client.close)
