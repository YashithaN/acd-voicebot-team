import logging

import pytest

from context_reasoning.latency import measure_latency


def test_latency_logs_stage_and_duration(caplog):
    @measure_latency("test_stage")
    def sample():
        return "success"

    with caplog.at_level(logging.INFO, logger="context_reasoning.latency"):
        result = sample()

    assert result == "success"
    assert "stage_latency" in caplog.text
    assert "stage=test_stage" in caplog.text
    assert "duration_ms=" in caplog.text


def test_latency_logs_when_function_raises(caplog):
    @measure_latency("failing_stage")
    def sample():
        raise ValueError("sample failure")

    with caplog.at_level(logging.INFO, logger="context_reasoning.latency"):
        with pytest.raises(ValueError):
            sample()

    assert "stage=failing_stage" in caplog.text
    assert "duration_ms=" in caplog.text


def test_latency_does_not_log_function_arguments(caplog):
    secret = "PRIVATE_USER_DATA"

    @measure_latency("privacy_test")
    def sample(value):
        return value

    with caplog.at_level(logging.INFO, logger="context_reasoning.latency"):
        assert sample(secret) == secret

    assert "PRIVATE_USER_DATA" not in caplog.text
    assert "stage=privacy_test" in caplog.text


def test_empty_stage_name_is_rejected():
    with pytest.raises(ValueError):
        measure_latency("")
