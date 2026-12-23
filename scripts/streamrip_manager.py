"""Read the small, credential-free Streamrip readiness file."""
from __future__ import annotations

import os
from pathlib import Path

READY_FILE = Path(
    os.getenv("STREAMRIP_READY_FILE", "/root/.config/streamrip/available-sources")
)
# Every service music-streamrip-validate checks and streamrip-import-orpheus-config
# can credential. Streamrip is the single downloader; a source not in the ready
# file has no authenticated credentials and is rejected upstream.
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


def download_url_for_result(result: dict) -> tuple[str, str]:
    """Return (ready source, canonical URL); prefer Tidal, then Qobuz, then Deezer."""
    ids = result.get("store_ids") or {}
    ready = ready_sources()
    templates = {
        "qobuz": "https://play.qobuz.com/track/{}",
        "tidal": "https://tidal.com/browse/track/{}",
        "deezer": "https://www.deezer.com/track/{}",
    }
    for source in ("tidal", "qobuz", "deezer"):
        store_id = str(ids.get(source) or "").strip()
        if source in ready and store_id:
            return source, templates[source].format(store_id)
    return "", ""
