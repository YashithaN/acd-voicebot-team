"""Privacy-safe per-stage latency instrumentation."""

from functools import wraps
import logging
from time import perf_counter
from typing import Callable, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

_LOGGER = logging.getLogger("context_reasoning.latency")


def measure_latency(stage: str) -> Callable:
    """Measure execution time without recording function arguments."""

    if not isinstance(stage, str) or not stage.strip():
        raise ValueError("Stage name must be a non-empty string.")

    def decorator(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            started = perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                duration_ms = (perf_counter() - started) * 1000
                _LOGGER.info(
                    "stage_latency stage=%s duration_ms=%.3f",
                    stage,
                    duration_ms,
                )

        return wrapper

    return decorator
