"""Bounded speech segmentation and lazy local Faster-Whisper inference."""
from collections import deque
from functools import lru_cache
from io import BytesIO
from math import exp
import os
from pathlib import Path
from statistics import fmean
from threading import Event, Lock
import time
import wave

from audio.schemas import AudioChunk, AudioFormat
from .adapter import ProviderAdapter, RecognitionRequest
from .error_handler import SpeechToTextError, TranscriptionCancelled
from .schemas import TranscriptEvent, TranscriptSegment

FORMAT = AudioFormat(16000, 1, 2)
MODEL_DIR = Path(__file__).resolve().parents[1] / ".models"


class SpeechBuffer:
    """20 ms frames, 200 ms pre-roll, 600 ms hangover, 25 s hard limit."""

    def __init__(self, threshold=350):
        self.threshold = threshold
        self.lead = deque(maxlen=10)
        self.frames = []
        self.quiet = self.voiced = self.sequence = 0

    def feed(self, chunk: AudioChunk):
        if chunk.audio_format != FORMAT or len(chunk.data) != 640:
            raise ValueError("Expected 20 ms mono PCM16LE at 16 kHz")
        samples = memoryview(chunk.data).cast("h")
        loud = sum(x * x for x in samples) >= len(samples) * self.threshold ** 2
        if not self.frames:
            if not loud:
                self.lead.append(chunk)
                return None
            self.frames.extend(self.lead)
            self.lead.clear()
        self.frames.append(chunk)
        self.voiced += int(loud)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet >= 30 or len(self.frames) >= 1250:
            return self.flush()

    def flush(self):
        frames, voiced = self.frames, self.voiced
        self.frames = []
        self.lead.clear()
        self.voiced = self.quiet = 0
        if voiced < 8:
            return None
        result = AudioChunk(b"".join(f.data for f in frames), frames[0].timestamp,
                            self.sequence, FORMAT)
        self.sequence += 1
        return result


def wav_stream(chunk: AudioChunk):
    if chunk.audio_format != FORMAT:
        raise ValueError("Unsupported PCM format")
    stream = BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(chunk.data)
    stream.seek(0)
    return stream


class WhisperClient:
    def __init__(self, factory=None):
        self.factory = factory
        self.model = None
        self.lock = Lock()

    def _load(self):
        if self.model is None:
            if self.factory is None:
                from faster_whisper import WhisperModel
                self.factory = WhisperModel
            self.model = self.factory(
                os.getenv("WHISPER_MODEL", "small"),
                device=os.getenv("WHISPER_DEVICE", "cpu"),
                compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
                download_root=str(MODEL_DIR),
            )
        return self.model

    def recognize(self, request: RecognitionRequest, cancellation_event: Event):
        def check():
            if cancellation_event.is_set():
                raise TranscriptionCancelled()

        check()
        try:
            with self.lock:
                check()
                model = self._load()
                check()
                parts, info = model.transcribe(wav_stream(request.audio), beam_size=3,
                                               vad_filter=True, condition_on_previous_text=False)
                texts, scores = [], []
                for part in parts:
                    check()
                    if part.text.strip():
                        texts.append(part.text.strip())
                        scores.append(exp(min(0.0, part.avg_logprob)))
            check()
            if not texts:
                return []
            chunk = request.audio
            start = round(chunk.timestamp * 1000)
            segment = TranscriptSegment(
                "seg-" + request.chunk_id, request.chunk_id, chunk.sequence_id, start,
                start + len(chunk.data) // 32, " ".join(texts), fmean(scores), True,
                info.language, request.session_id, request.correlation_id,
            )
            return [TranscriptEvent("evt-" + request.chunk_id, "transcript",
                                    int(time.time() * 1000), segment,
                                    session_id=request.session_id,
                                    correlation_id=request.correlation_id)]
        except TranscriptionCancelled:
            raise
        except Exception:
            raise SpeechToTextError("Local recognition failed.", "PROVIDER_ERROR", False) from None


@lru_cache(maxsize=1)
def local_provider():
    return ProviderAdapter(WhisperClient())
