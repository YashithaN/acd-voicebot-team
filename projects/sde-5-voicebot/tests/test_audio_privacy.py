from audio.mock_source import MockAudioSource
from audio.pipeline import AudioEventPipeline
from audio.schemas import AudioFormat
from audio.vad import MockVAD


def test_mock_audio_pipeline_does_not_write_files_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    source = MockAudioSource(
        audio_data=b"\x00\x00" * 1600,
        audio_format=audio_format,
        chunk_size=320,
    )

    pipeline = AudioEventPipeline(
        vad=MockVAD(threshold=0.5, min_speech_duration_ms=100),
        session_id="privacy-test-session",
        correlation_id="privacy-test-correlation",
    )

    for chunk in source.stream():
        pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=100,
        )

    pipeline.finish()

    created_files = list(tmp_path.rglob("*"))

    assert created_files == []
