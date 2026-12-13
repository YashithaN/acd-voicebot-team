"""Single-command mock-mode launcher (`python -m backend`)."""

from __future__ import annotations

import uvicorn

from backend.config import load_settings


def main() -> None:
    """Load validated mock-mode settings and start Uvicorn."""
    settings = load_settings()
    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
