#!/usr/bin/env python3
"""Keyless playlist extraction and Qobuz playlist conversion.

Supported public playlist sources:
  Spotify playlist, Apple Music playlist, SoundCloud set, Bandcamp album.

The converter returns a canonical track list, matches each entry to a Qobuz
track, and can create a private Qobuz playlist from the matches. It does not
download audio itself.
"""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import track_resolver

TIMEOUT = 30
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
CACHE_PATH = os.getenv(
    "ECHO_DUB_PLAYLIST_CACHE", "/root/bots/echodubbot/playlist_cache.sqlite3"
)
CACHE_TTL_SEC = 30 * 24 * 3600
DEEZER_LOSSLESS_READY = os.getenv(
    "ECHO_DUB_DEEZER_LOSSLESS", "0"
).strip().lower() in {"1", "true", "yes", "on"}
MAX_WORKERS = max(1, min(4, int(os.getenv("ECHO_DUB_PLAYLIST_WORKERS", "3") or "3")))

SPOTIFY_PLAYLIST = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z-]+/)?playlist/([A-Za-z0-9]+)", re.I
)
APPLE_PLAYLIST = re.compile(
    r"music\.apple\.com/(?:[a-z]{2}/)?playlist/[^/?#]+/(pl\.[A-Za-z0-9]+)", re.I
)
SOUNDCLOUD_SET = re.compile(r"soundcloud\.com/[^/]+/sets/[^/?#]+", re.I)
BANDCAMP_ALBUM = re.compile(
    r"https?://([a-z0-9-]+)\.bandcamp\.com/album/([^/?#]+)", re.I
)
NOISE = re.compile(
    r"\b(feat|ft|featuring|prod|remaster(?:ed)?|radio edit|official audio|official video|lyrics?)\b",
    re.I,
)
PUNCT = re.compile(r"[^0-9a-z]+")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = text.encode("ascii", "ignore").decode()
    text = text.casefold()
    text = NOISE.sub(" ", text)
    text = PUNCT.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def sim(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    return SequenceMatcher(None, a, b).ratio()


def _get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        return response.read().decode("utf-8", "replace")


def detect(url: str) -> dict | None:
    if SPOTIFY_PLAYLIST.search(url or ""):
        return {"source": "spotify", "kind": "playlist"}
    if APPLE_PLAYLIST.search(url or ""):
        return {"source": "apple", "kind": "playlist"}
    if SOUNDCLOUD_SET.search(url or ""):
        return {"source": "soundcloud", "kind": "set"}
    if BANDCAMP_ALBUM.search(url or ""):
        return {"source": "bandcamp", "kind": "album"}
    return None


@dataclass
class Track:
    position: int
    title: str
    artist: str
    album: str = ""
    duration: int = 0
    source_id: str = ""
    source_url: str = ""
    qobuz_id: str = ""
    qobuz_url: str = ""
    target_service: str = ""
    target_id: str = ""
    target_url: str = ""
    score: float = 0.0
    isrc: str = ""
    match_status: str = "pending"
    match_reason: str = ""
    candidates: list[dict] = field(default_factory=list)


@dataclass
class Playlist:
    source: str
    kind: str
    title: str
    url: str
    tracks: list[Track] = field(default_factory=list)
    cover: str = ""
    truncated: bool = False

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "kind": self.kind,
            "title": self.title,
            "url": self.url,
            "cover": self.cover,
            "truncated": self.truncated,
            "tracks": [asdict(track) for track in self.tracks],
        }


def _spotify(url: str) -> Playlist:
    match = SPOTIFY_PLAYLIST.search(url)
    assert match
    playlist_id = match.group(1)
    page = _get_text(f"https://open.spotify.com/embed/playlist/{playlist_id}")
    marker = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not marker:
        raise ValueError("Spotify embed data was not found")
    data = json.loads(marker.group(1))
    try:
        entity = data["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError):
        raise ValueError(
            "Spotify did not expose this playlist. It may be private, "
            "region-blocked, deleted, or the link may be invalid. "
            "Make the playlist public and resend it."
        ) from None
    if not isinstance(entity, dict):
        raise ValueError("Spotify returned no playlist data for this link.")
    tracks = []
    for index, item in enumerate(entity.get("trackList") or [], 1):
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        artist = (item.get("subtitle") or "").strip()
        if not title:
            continue
        duration = item.get("duration")
        duration = int(duration / 1000) if isinstance(duration, (int, float)) else 0
        uri = item.get("uri") or ""
        source_id = uri.rsplit(":", 1)[-1] if uri.startswith("spotify:track:") else ""
        tracks.append(
            Track(
                position=index,
                title=title,
                artist=artist,
                duration=duration,
                source_id=source_id,
                source_url=f"https://open.spotify.com/track/{source_id}" if source_id else "",
            )
        )
    return Playlist(
        source="spotify",
        kind="playlist",
        title=(entity.get("name") or entity.get("title") or "Spotify playlist").strip(),
        url=url,
        tracks=tracks,
        truncated=len(tracks) >= 100,
    )


def _apple(url: str) -> Playlist:
    page = _get_text(url)
    marker = re.search(
        r'<script type="application/json" id="serialized-server-data">(.*?)</script>',
        page,
        re.S,
    )
    if not marker:
        raise ValueError("Apple Music playlist data was not found")
    data = json.loads(marker.group(1))
    page_data = data["data"][0]["data"]
    sections = page_data.get("sections") or []
    tracks: list[Track] = []
    for section in sections:
        items = section.get("items") if isinstance(section, dict) else None
        if not isinstance(items, list):
            continue
        for item in items:
            descriptor = item.get("contentDescriptor") if isinstance(item, dict) else None
            if not isinstance(descriptor, dict) or descriptor.get("kind") != "song":
                continue
            title = (item.get("title") or "").strip()
            if not title:
                continue
            artist = (item.get("artistName") or "").strip()
            if not artist:
                links = item.get("subtitleLinks") or []
                if links and isinstance(links[0], dict):
                    artist = (links[0].get("title") or "").strip()
            album = ""
            links = item.get("tertiaryLinks") or []
            if links and isinstance(links[0], dict):
                album = (links[0].get("title") or "").strip()
            identifiers = descriptor.get("identifiers") or {}
            source_id = str(identifiers.get("storeAdamID") or "")
            duration = item.get("duration") or 0
            tracks.append(
                Track(
                    position=len(tracks) + 1,
                    title=title,
                    artist=artist,
                    album=album,
                    duration=int(duration / 1000) if isinstance(duration, (int, float)) else 0,
                    source_id=source_id,
                    source_url=descriptor.get("url") or "",
                )
            )
    title = ""
    seo = page_data.get("seoData") or {}
    title = (seo.get("pageTitle") or "")
    for suffix in (" - Playlist - Apple Music", " on Apple Music", " - Apple Music"):
        title = title.replace(suffix, "")
    title = title.strip() or "Apple Music playlist"
    return Playlist(
        source="apple",
        kind="playlist",
        title=title,
        url=url,
        tracks=tracks,
        truncated=len(tracks) >= 300,
    )


def _soundcloud(url: str) -> Playlist:
    page = _get_text(url)
    marker = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);", page, re.S)
    if not marker:
        raise ValueError("SoundCloud set data was not found")
    hydration = json.loads(marker.group(1))
    data = next(
        (
            item.get("data")
            for item in hydration
            if isinstance(item, dict) and item.get("hydratable") == "playlist"
        ),
        None,
    )
    if not isinstance(data, dict):
        raise ValueError("SoundCloud playlist is missing")
    tracks = []
    for index, item in enumerate(data.get("tracks") or [], 1):
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        if not title:
            continue
        user = item.get("user") or {}
        artist = (
            user.get("username")
            or user.get("full_name")
            or ""
        ).strip()
        duration = item.get("duration") or 0
        tracks.append(
            Track(
                position=index,
                title=title,
                artist=artist,
                duration=int(duration / 1000) if isinstance(duration, (int, float)) else 0,
                source_id=str(item.get("id") or ""),
                source_url=item.get("permalink_url") or "",
            )
        )
    return Playlist(
        source="soundcloud",
        kind="set",
        title=(data.get("title") or "SoundCloud playlist").strip(),
        url=url,
        tracks=tracks,
        cover=data.get("artwork_url") or "",
    )


def _bandcamp(url: str) -> Playlist:
    page = _get_text(url)
    marker = re.search(r'data-tralbum="(.*?)"', page, re.S)
    if not marker:
        raise ValueError("Bandcamp album data was not found")
    data = json.loads(html.unescape(marker.group(1)))
    current = data.get("current") or {}
    artist = (data.get("artist") or current.get("artist") or "").strip()
    album = (current.get("title") or "").strip()
    tracks = []
    for index, item in enumerate(data.get("trackinfo") or [], 1):
        if not isinstance(item, dict) or not item.get("title"):
            continue
        duration = item.get("duration") or 0
        tracks.append(
            Track(
                position=index,
                title=(item.get("title") or "").strip(),
                artist=artist,
                album=album,
                duration=int(duration) if isinstance(duration, (int, float)) else 0,
                source_id=str(item.get("id") or ""),
                source_url=url,
            )
        )
    return Playlist(
        source="bandcamp",
        kind="album",
        title=album or "Bandcamp album",
        url=url,
        tracks=tracks,
    )


def extract(url: str) -> Playlist:
    detected = detect(url)
    if not detected:
        raise ValueError("Unsupported playlist URL")
    source = detected["source"]
    if source == "spotify":
        return _spotify(url)
    if source == "apple":
        return _apple(url)
    if source == "soundcloud":
        return _soundcloud(url)
    return _bandcamp(url)


# ---------------------------------------------------------------- matching
_CACHE_LOCAL = threading.local()
_MB_LOCK = threading.Lock()
_MB_LAST = 0.0
_MB_CACHE: dict[str, tuple[str, str]] = {}

VERSION_MARKERS = {
    "remix": ("remix", "rmx", "re-mix"),
    "live": ("live", "unplugged"),
    "radio": ("radio edit", "radio version", "radio mix"),
    "extended": ("extended", "long version"),
    "instrumental": ("instrumental", "inst.", "inst "),
    "acoustic": ("acoustic", "stripped"),
    "dub": ("dub mix", "dub version", "dub"),
    "club": ("club mix", "club version"),
    "vocal": ("vocal mix", "vocal version"),
    "edit": ("edit", "re-edit", "re edit"),
    "bootleg": ("bootleg",),
    "vip": ("vip",),
    "flip": ("flip",),
    "rework": ("rework",),
    "remaster": ("remaster", "remastered"),
}
NEUTRAL_VERSION = {"original", "original mix", "original version", "album version"}
REMIX_LIKE = {"remix", "edit", "rework", "bootleg", "vip", "flip"}


def _version_parts(title: str) -> list[str]:
    """Return bracketed and dash-suffix version descriptors from a title."""
    text = title or ""
    parts = re.findall(r"[\(\[\{]([^\)\]\}]+)[\)\]\}]", text)
    segments = re.split(r"\s+-\s+", text)
    if len(segments) > 1:
        parts.extend(segments[1:])
    out = []
    for part in parts:
        clean = re.sub(r"\s+", " ", part).strip(" -–—")
        if clean:
            out.append(clean.casefold())
    return out


def _version_signature(title: str) -> set[str]:
    parts = _version_parts(title)
    found: set[str] = set()
    for label, markers in VERSION_MARKERS.items():
        if any(marker in part for part in parts for marker in markers):
            found.add(label)
    lowered = (title or "").casefold()
    if any(term in lowered for term in NEUTRAL_VERSION):
        found.discard("remaster")
    return found


def _remix_label(title: str) -> str:
    labels = [
        part
        for part in _version_parts(title)
        if any(marker in part for marker in VERSION_MARKERS["remix"] + VERSION_MARKERS["rework"])
    ]
    return " ".join(labels)


def _version_conflict(source_title: str, candidate_title: str) -> str | None:
    """Reject cross-version matches while allowing punctuation/casing differences."""
    source_sig = _version_signature(source_title)
    candidate_sig = _version_signature(candidate_title)
    source_sig.discard("remaster")
    candidate_sig.discard("remaster")
    missing = source_sig - candidate_sig
    extra = candidate_sig - source_sig
    if missing or extra:
        return f"version mismatch (source {sorted(source_sig) or 'original'}, target {sorted(candidate_sig) or 'original'})"
    source_remix = _remix_label(source_title)
    candidate_remix = _remix_label(candidate_title)
    if source_remix and candidate_remix and sim(source_remix, candidate_remix) < 0.72:
        return "remixer mismatch"
    return None


def _cache() -> sqlite3.Connection:
    """One SQLite connection per worker thread.

    Matcher workers call this concurrently; sharing a single sqlite3 connection
    across threads raises ProgrammingError.
    """
    conn = getattr(_CACHE_LOCAL, "conn", None)
    if conn is None:
        Path(CACHE_PATH).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CACHE_PATH, timeout=30)
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS matches_v3 ("
            "key TEXT PRIMARY KEY, payload TEXT, updated_at INTEGER)"
        )
        conn.commit()
        _CACHE_LOCAL.conn = conn
    return conn


def _cache_get(key: str) -> dict | None:
    try:
        row = _cache().execute(
            "SELECT payload, updated_at FROM matches_v3 WHERE key=?", (key,)
        ).fetchone()
    except sqlite3.Error:
        return None
    try:
        updated = int(row[1] or 0) if row else 0
    except (TypeError, ValueError):
        return None
    if not row or time.time() - updated > CACHE_TTL_SEC:
        return None
    try:
        data = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _cache_put(key: str, match: dict) -> None:
    try:
        _cache().execute(
            "INSERT OR REPLACE INTO matches_v3 VALUES (?,?,?)",
            (key, json.dumps(match), int(time.time())),
        )
        _cache().commit()
    except sqlite3.Error:
        pass


def _musicbrainz_isrc(track: Track) -> tuple[str, str]:
    """Look up a recording ISRC, rate-limited to MusicBrainz's 1 req/sec."""
    global _MB_LAST
    cache_key = f"{norm(track.artist)}|{norm(track.title)}"
    cached = _MB_CACHE.get(cache_key)
    if cached:
        return cached
    with _MB_LOCK:
        wait = 1.1 - (time.time() - _MB_LAST)
        if wait > 0:
            time.sleep(wait)
        _MB_LAST = time.time()
        try:
            hits = track_resolver.musicbrainz_search(track.artist, track.title)
        except Exception:
            return "", ""
    best = None
    best_score = 0.0
    for hit in hits:
        if _version_conflict(track.title, hit.get("title", "")):
            continue
        artist_score = max(
            [sim(track.artist, hit.get("artist", ""))]
            + [sim(part, hit.get("artist", "")) for part in track.artist.split(",")]
        )
        title_score = sim(track.title, hit.get("title", ""))
        if artist_score < 0.88 or title_score < 0.90:
            continue
        score = 0.48 * artist_score + 0.52 * title_score
        if score > best_score:
            best_score = score
            best = hit
    if not best or not best.get("isrc"):
        _MB_CACHE[cache_key] = ("", "")
        return "", ""
    result = (best["isrc"], f"MusicBrainz {best.get('id', '')[:8]}")
    _MB_CACHE[cache_key] = result
    return result


def _qobuz_candidate(track: Track, hit: dict) -> float:
    artist_score = max(
        [sim(track.artist, hit.get("artist", ""))]
        + [sim(part, hit.get("artist", "")) for part in track.artist.split(",")]
    )
    title_score = sim(track.title, hit.get("title", ""))
    duration_score = 1.0
    if track.duration and hit.get("duration"):
        delta = abs(track.duration - int(hit["duration"]))
        duration_score = max(0.0, 1.0 - delta / 8.0)
    if artist_score < 0.80 or title_score < 0.84:
        return 0.0
    return 0.44 * artist_score + 0.46 * title_score + 0.10 * duration_score


def _pick_qobuz(track: Track, hits: list[dict]) -> dict:
    """Choose a Qobuz hit. ISRC is a fallback, never the first filter."""
    compatible: list[tuple[float, dict]] = []
    for hit in hits:
        conflict = _version_conflict(track.title, hit.get("title", ""))
        if conflict:
            continue
        score = _qobuz_candidate(track, hit)
        if score:
            compatible.append((score, hit))
    if not compatible:
        return {
            "status": "missing",
            "reason": "no version-compatible Qobuz result",
            "score": 0,
        }
    compatible.sort(key=lambda row: row[0], reverse=True)
    best_score, best = compatible[0]

    # High-confidence metadata match: accept without spending a MusicBrainz call.
    if best_score >= 0.92:
        return {
            "qobuz_id": str(best.get("id") or ""),
            "qobuz_url": f"https://play.qobuz.com/track/{best.get('id')}",
            "artist": best.get("artist", ""),
            "title": best.get("title", ""),
            "score": round(best_score, 3),
            "status": "matched",
            "reason": "artist/title/duration confidence",
        }

    def serialize_candidates(rows: list[tuple[float, dict]]) -> list[dict]:
        out = []
        for score, hit in rows[:4]:
            out.append(
                {
                    "service": "qobuz",
                    "id": str(hit.get("id") or ""),
                    "url": f"https://play.qobuz.com/track/{hit.get('id')}",
                    "artist": hit.get("artist", ""),
                    "title": hit.get("title", ""),
                    "album": hit.get("album", ""),
                    "duration": int(hit.get("duration") or 0),
                    "isrc": hit.get("isrc", ""),
                    "score": round(score, 3),
                }
            )
        return out

    # Low confidence: obtain a source ISRC (Bandcamp sometimes supplies one)
    # or ask MusicBrainz, then require an exact Qobuz ISRC match.
    source_isrc = (track.isrc or "").strip().upper()
    isrc_reason = "source ISRC" if source_isrc else ""
    if not source_isrc:
        source_isrc, isrc_reason = _musicbrainz_isrc(track)
    if source_isrc:
        for hit in hits:
            if (hit.get("isrc") or "").upper() != source_isrc:
                continue
            score = max(best_score, 0.99)
            return {
                "qobuz_id": str(hit.get("id") or ""),
                "qobuz_url": f"https://play.qobuz.com/track/{hit.get('id')}",
                "target_service": "qobuz",
                "target_id": str(hit.get("id") or ""),
                "target_url": f"https://play.qobuz.com/track/{hit.get('id')}",
                "artist": hit.get("artist", ""),
                "title": hit.get("title", ""),
                "score": score,
                "status": "matched",
                "reason": f"ISRC via {isrc_reason or 'metadata'}",
            }
        return {
            "status": "missing",
            "reason": "ISRC known but no Qobuz release matches it",
            "score": round(best_score, 3),
        }

    if best_score >= 0.72:
        return {
            "status": "uncertain",
            "reason": "needs review: choose the closest Qobuz match",
            "score": round(best_score, 3),
            "candidates": serialize_candidates(compatible),
        }
    return {
        "status": "missing",
        "reason": "low confidence and no ISRC match",
        "score": round(best_score, 3),
    }


def _candidate_entry(service: str, hit: dict, score: float) -> dict:
    track_id = str(hit.get("id") or "")
    if service == "qobuz":
        url = f"https://play.qobuz.com/track/{track_id}"
    elif service == "tidal":
        url = hit.get("url") or f"https://tidal.com/browse/track/{track_id}"
    elif service == "deezer":
        url = hit.get("url") or f"https://www.deezer.com/track/{track_id}"
    else:
        url = hit.get("url") or ""
    return {
        "service": service,
        "id": track_id,
        "url": url,
        "artist": hit.get("artist", ""),
        "title": hit.get("title", ""),
        "album": hit.get("album", ""),
        "duration": int(hit.get("duration") or 0),
        "isrc": hit.get("isrc", ""),
        "score": round(score, 3),
    }


def _rank_hits(track: Track, hits: list[dict]) -> list[tuple[float, dict]]:
    ranked = []
    for hit in hits:
        if _version_conflict(track.title, hit.get("title", "")):
            continue
        score = _qobuz_candidate(track, hit)
        if score:
            ranked.append((score, hit))
    ranked.sort(key=lambda row: row[0], reverse=True)
    return ranked


def _isrc_match(track: Track, hits: list[dict]) -> tuple[dict | None, str]:
    source_isrc = (track.isrc or "").strip().upper()
    reason = "source ISRC" if source_isrc else ""
    if not source_isrc:
        source_isrc, reason = _musicbrainz_isrc(track)
    if not source_isrc:
        return None, ""
    for hit in hits:
        if (hit.get("isrc") or "").upper() == source_isrc:
            return hit, reason
    return None, reason


def _pick_service(track: Track, hits: list[dict], service: str) -> dict:
    """Pick one service match and attach up to four review candidates."""
    ranked = _rank_hits(track, hits)
    if not ranked:
        return {"status": "missing", "reason": f"no version-compatible {service} result", "score": 0}
    best_score, best = ranked[0]
    candidates = [
        _candidate_entry(service, hit, score) for score, hit in ranked[:4]
    ]
    if best_score >= 0.92:
        entry = candidates[0]
        return {
            "target_service": service,
            "target_id": entry["id"],
            "target_url": entry["url"],
            "qobuz_id": entry["id"] if service == "qobuz" else "",
            "qobuz_url": entry["url"] if service == "qobuz" else "",
            "artist": entry["artist"],
            "title": entry["title"],
            "score": entry["score"],
            "status": "matched",
            "reason": f"{service} artist/title/duration confidence",
        }
    if service in {"qobuz", "deezer"}:
        hit, reason = _isrc_match(track, hits)
        if hit:
            entry = _candidate_entry(service, hit, max(best_score, 0.99))
            return {
                "target_service": service,
                "target_id": entry["id"],
                "target_url": entry["url"],
                "qobuz_id": entry["id"] if service == "qobuz" else "",
                "qobuz_url": entry["url"] if service == "qobuz" else "",
                "artist": entry["artist"],
                "title": entry["title"],
                "score": entry["score"],
                "status": "matched",
                "reason": f"{service} ISRC via {reason}",
            }
        if reason:
            return {
                "status": "missing",
                "reason": f"{service}: ISRC known but no release matches",
                "score": round(best_score, 3),
            }
    if best_score >= 0.72:
        return {
            "status": "uncertain",
            "reason": f"needs review: {service} candidates",
            "score": round(best_score, 3),
            "candidates": candidates,
        }
    return {"status": "missing", "reason": f"low confidence on {service}", "score": round(best_score, 3)}


def _base_title(title: str) -> str:
    text = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", title or "")
    text = re.split(r"\s+-\s+", text)[0]
    return re.sub(r"\s+", " ", text).strip()


def _search_with_fallback(fn, artist: str, title: str) -> list[dict]:
    hits = fn(artist, title) or []
    if _rank_hits(Track(position=0, title=title, artist=artist), hits):
        return hits
    base = _base_title(title)
    if base and norm(base) != norm(title):
        extra = fn(artist, base) or []
        seen = {(hit.get("source"), str(hit.get("id"))) for hit in hits}
        for hit in extra:
            key = (hit.get("source"), str(hit.get("id")))
            if key not in seen:
                seen.add(key)
                hits.append(hit)
    return hits


def _tidal_search(artist: str, title: str) -> list[dict]:
    """Use the existing Orpheus Tidal session for fallback candidates."""
    helper = "/usr/local/bin/orpheus-search-json"
    if not os.access(helper, os.X_OK):
        return []
    query = f"{artist} {title}".strip()
    try:
        proc = subprocess.run(
            [helper, query, "track", "8"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        payload = json.loads(proc.stdout or "{}")
        items = (payload.get("services") or {}).get("tidal", [])
        if not items:
            base = _base_title(title)
            if base and norm(base) != norm(title):
                proc = subprocess.run(
                    [helper, f"{artist} {base}".strip(), "track", "8"],
                    capture_output=True,
                    text=True,
                    timeout=45,
                )
                payload = json.loads(proc.stdout or "{}")
                items = (payload.get("services") or {}).get("tidal", [])
    except Exception:
        return []
    out = []
    for item in items[:8]:
        out.append(
            {
                "source": "tidal",
                "id": str(item.get("id") or ""),
                "title": item.get("title", ""),
                "artist": item.get("artist", ""),
                "album": "",
                "duration": int(item.get("duration") or 0),
                "isrc": "",
                "url": item.get("url", ""),
            }
        )
    return out


def _merge_candidates(results: list[dict]) -> list[dict]:
    seen = set()
    merged = []
    for result in results:
        for candidate in result.get("candidates") or []:
            key = (candidate.get("service"), candidate.get("id"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(candidate)
    merged.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
    return merged[:4]


def match_tracks(playlist: Playlist, on_progress=None) -> Playlist:
    """Match every track to Qobuz/Tidal/Deezer, preserving source order."""

    def work(track: Track) -> tuple[Track, dict]:
        key = f"{norm(track.artist)}|{norm(track.title)}|{track.duration}"
        cached = _cache_get(key)
        if cached:
            return track, cached
        try:
            qobuz_hits = _search_with_fallback(
                track_resolver.qobuz_search, track.artist, track.title
            )
        except Exception:
            qobuz_hits = []
        if DEEZER_LOSSLESS_READY:
            try:
                deezer_hits = _search_with_fallback(
                    track_resolver.deezer_search, track.artist, track.title
                )
            except Exception:
                deezer_hits = []
        else:
            deezer_hits = []
        results = [
            _pick_service(track, qobuz_hits, "qobuz"),
            _pick_service(track, deezer_hits, "deezer"),
        ]
        qobuz_matched = any(
            item.get("status") == "matched" and item.get("target_service") == "qobuz"
            for item in results
        )
        if not qobuz_matched:
            tidal_hits = _tidal_search(track.artist, track.title)
            if tidal_hits:
                results.append(_pick_service(track, tidal_hits, "tidal"))
        matched = [item for item in results if item.get("status") == "matched"]
        if matched:
            # Only lossless-capable targets, in preference order:
            # Qobuz (playlist-capable), Tidal, then Deezer.
            match = None
            for service in ("qobuz", "tidal", "deezer"):
                rows = [
                    item
                    for item in matched
                    if item.get("target_service") == service
                ]
                if rows:
                    match = max(rows, key=lambda item: float(item.get("score") or 0))
                    break
        else:
            candidates = _merge_candidates(results)
            match = {
                "status": "uncertain" if candidates else "missing",
                "reason": "needs review: choose the closest Qobuz/Tidal/Deezer match"
                if candidates
                else "no version-compatible Qobuz/Tidal/Deezer result",
                "score": max((float(item.get("score") or 0) for item in results), default=0),
                "candidates": candidates,
            }
        _cache_put(key, match)
        return track, match

    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(work, track): track for track in playlist.tracks}
        for future in as_completed(futures):
            try:
                track, match = future.result()
            except Exception:
                track = futures[future]
                track.match_status = "missing"
                track.match_reason = "matcher error"
                track.score = 0.0
                continue
            track.match_status = match.get("status", "missing")
            track.match_reason = match.get("reason", "")
            track.score = float(match.get("score") or 0)
            if track.match_status == "matched":
                track.target_service = match.get("target_service", "")
                track.target_id = match.get("target_id", "")
                track.target_url = match.get("target_url", "")
                if track.target_service == "qobuz":
                    track.qobuz_id = match.get("qobuz_id", "")
                    track.qobuz_url = match.get("qobuz_url", "")
            if track.match_status == "uncertain":
                track.candidates = (match.get("candidates") or [])[:4]
            done += 1
            if on_progress:
                try:
                    on_progress(done, len(playlist.tracks))
                except Exception:
                    pass
    playlist.tracks.sort(key=lambda item: item.position)
    return playlist


def apply_choice(playlist: Playlist, position: int, candidate_index: int) -> Track | None:
    """Apply a user-selected Qobuz candidate to an uncertain track."""
    for track in playlist.tracks:
        if track.position != position:
            continue
        if candidate_index < 0 or candidate_index >= len(track.candidates):
            return None
        candidate = track.candidates[candidate_index]
        track.target_service = str(candidate.get("service") or "")
        track.target_id = str(candidate.get("id") or "")
        track.target_url = str(candidate.get("url") or "")
        if track.target_service == "qobuz":
            track.qobuz_id = track.target_id
            track.qobuz_url = track.target_url
        track.score = float(candidate.get("score") or 0)
        has_target = bool(
            track.target_url and track.target_service in {"qobuz", "tidal", "deezer"}
        )
        track.match_status = "matched" if has_target else "uncertain"
        track.match_reason = "user selected closest lossless match"
        return track
    return None


def uncertain_tracks(playlist: Playlist) -> list[Track]:
    return [
        track
        for track in playlist.tracks
        if track.match_status == "uncertain" and track.candidates
    ]


def matched_tracks(playlist: Playlist) -> list[Track]:
    return [
        track
        for track in playlist.tracks
        if track.match_status == "matched" and (track.target_url or track.qobuz_url)
    ]


def qobuz_tracks(playlist: Playlist) -> list[Track]:
    return [
        track
        for track in playlist.tracks
        if track.match_status == "matched"
        and track.target_service == "qobuz"
        and track.qobuz_id
    ]


def create_qobuz_playlist(playlist: Playlist, name: str | None = None) -> dict:
    creds = track_resolver.qobuz_creds()
    if not creds:
        raise RuntimeError("Qobuz user authentication is not configured")
    app_id, _secrets, token = creds
    ids = [track.qobuz_id for track in qobuz_tracks(playlist)]
    if not ids:
        raise ValueError("No Qobuz matches to add")
    title = (name or f"{playlist.title} · EchoDub")[:120]
    headers = {"X-App-Id": app_id, "X-User-Auth-Token": token}
    base = "https://www.qobuz.com/api.json/0.2/"
    payload = urllib.parse.urlencode(
        {
            "name": title,
            "description": f"Imported from {playlist.source} · {playlist.url}",
            "is_public": "false",
            "track_ids": ",".join(ids[:100]),
        }
    ).encode()
    req = urllib.request.Request(
        base + "playlist/create", data=payload, headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        created = json.load(response)
    playlist_id = str(created.get("id") or "")
    if not playlist_id:
        raise RuntimeError("Qobuz did not return a playlist id")
    for offset in range(100, len(ids), 100):
        chunk = ",".join(ids[offset : offset + 100])
        add_payload = urllib.parse.urlencode(
            {"playlist_id": playlist_id, "track_ids": chunk, "no_duplicate": "true"}
        ).encode()
        add_req = urllib.request.Request(
            base + "playlist/addTracks",
            data=add_payload,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(add_req, timeout=TIMEOUT):
            pass
    return {
        "id": playlist_id,
        "url": f"https://play.qobuz.com/playlist/{playlist_id}",
        "name": created.get("name", title),
        "tracks": len(ids),
    }


def analyze(url: str, on_progress=None) -> Playlist:
    playlist = extract(url)
    return match_tracks(playlist, on_progress=on_progress)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: playlist_converter.py <playlist url>")
    result = analyze(sys.argv[1])
    print(json.dumps(result.as_dict(), indent=2))
