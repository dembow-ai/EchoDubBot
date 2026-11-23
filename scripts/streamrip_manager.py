"""Read the small, credential-free Streamrip readiness file."""
from __future__ import annotations

import os
from pathlib import Path

READY_FILE = Path(
    os.getenv("STREAMRIP_READY_FILE", "/root/.config/streamrip/available-sources")
)
SUPPORTED_SOURCES = {"qobuz", "tidal", "deezer"}


def source_for_url(url: str) -> str:
    value = (url or "").lower()
    if "qobuz.com" in value:
        return "qobuz"
    if "tidal.com" in value:
        return "tidal"
    if "deezer.com" in value:
        return "deezer"
    return ""


def ready_sources() -> set[str]:
    try:
        return SUPPORTED_SOURCES & set(READY_FILE.read_text().split())
    except OSError:
        return set()


def ready_for_url(url: str) -> bool:
    source = source_for_url(url)
    return bool(source and source in ready_sources())
