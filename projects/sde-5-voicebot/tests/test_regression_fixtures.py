import hashlib
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

FIXTURE = (
    PROJECT_ROOT
    / "fixtures"
    / "synthetic_audio"
    / "sample_audio.pcm"
)

EXPECTED_SIZE = 64000

EXPECTED_SHA256 = (
    "489233c3a803b489bb2f542cc5d4301689e966dc2618b78b53554a3d0a512dab"
)


def test_synthetic_audio_fixture_exists():
    assert FIXTURE.is_file()


def test_synthetic_audio_fixture_size():
    assert FIXTURE.stat().st_size == EXPECTED_SIZE


def test_synthetic_audio_fixture_integrity():
    audio_data = FIXTURE.read_bytes()

    actual_hash = hashlib.sha256(audio_data).hexdigest()

    assert actual_hash == EXPECTED_SHA256
