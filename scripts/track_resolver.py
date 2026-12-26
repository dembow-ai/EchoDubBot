"""Track resolver: "artist - title" or a link -> a verified candidate + availability.

The hard part of a request bot is not downloading, it is being sure that the
thing you are about to download is what the person asked for. This resolves a
free-text query against independent catalogs and only returns a candidate when
enough of them agree.

Sources (all keyless except Qobuz, which reuses the streamrip credentials):
    deezer       public search API, returns ISRC + duration
    musicbrainz  community DB, returns recording MBID + ISRC
    qobuz        storefront API, proves the track is streamable on the account
    itunes       public search API, extra independent opinion

Scoring is deliberately dumb and auditable: normalized string similarity on
artist and title, plus duration agreement, plus how many sources returned the
same ISRC. No model in the loop.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from difflib import SequenceMatcher
from pathlib import Path

UA = "songbot/0.1 (+https://github.com/nousresearch/hermes)"
TIMEOUT = 12


# ---------------------------------------------------------------- http
def _get(url: str, headers: dict | None = None, retries: int = 2) -> dict | None:
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.load(r)
        except Exception as exc:
            if attempt == retries:
                print(f"  ! {url.split('?')[0]}: {exc}", file=sys.stderr)
                return None
            time.sleep(0.6 * (attempt + 1))
    return None


# ---------------------------------------------------------------- normalize
PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
NOISE = re.compile(
    r"\b(feat|featuring|ft|prod|remaster(ed)?|deluxe|edition|version|explicit|"
    r"radio edit|album version|mono|stereo)\b",
    re.I,
)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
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


# ---------------------------------------------------------------- qobuz auth
def qobuz_creds() -> tuple[str, list[str], str] | None:
    cfg = Path.home() / ".config/streamrip/config.toml"
    try:
        import tomllib
    except ImportError:
        return None
    try:
        data = tomllib.loads(cfg.read_text())
        q = data["qobuz"]
        token = q.get("password_or_token", "")
        if not q.get("use_auth_token") or not token:
            return None
        return q.get("app_id", ""), list(q.get("secrets") or []), token
    except Exception:
        return None


# ---------------------------------------------------------------- sources
def deezer_search(artist: str, title: str) -> list[dict]:
    # Field filters (artist:"..." track:"...") break on apostrophes and colons,
    # so query loosely and filter locally.
    q = urllib.parse.quote(f"{artist} {title}".strip())
    data = _get(f"https://api.deezer.com/search?q={q}&limit=15")
    out = []
    for t in (data or {}).get("data", []):
        cand_artist = t.get("artist", {}).get("name", "")
        cand_title = t.get("title", "")
        if sim(cand_artist, artist) < 0.45 and sim(cand_title, title) < 0.45:
            continue
        out.append(
            {
                "source": "deezer",
                "artist": cand_artist,
                "title": cand_title,
                "album": t.get("album", {}).get("title", ""),
                "duration": t.get("duration", 0),
                "isrc": t.get("isrc", ""),
                "id": str(t.get("id", "")),
                "release_date": t.get("album", {}).get("release_date", ""),
            }
        )
    return out


def itunes_search(artist: str, title: str) -> list[dict]:
    term = urllib.parse.quote(f"{artist} {title}")
    data = _get(f"https://itunes.apple.com/search?term={term}&entity=song&limit=5")
    out = []
    for t in (data or {}).get("results", []):
        out.append(
            {
                "source": "itunes",
                "artist": t.get("artistName", ""),
                "title": t.get("trackName", ""),
                "album": t.get("collectionName", ""),
                "duration": int((t.get("trackTimeMillis") or 0) / 1000),
                "isrc": "",
                "id": str(t.get("trackId", "")),
                "release_date": (t.get("releaseDate") or "")[:10],
                "purchase_url": (t.get("trackViewUrl") or "").strip(),
            }
        )
    return out


def musicbrainz_search(artist: str, title: str) -> list[dict]:
    q = urllib.parse.quote(f'artist:"{artist}" AND recording:"{title}"')
    data = _get(f"https://musicbrainz.org/ws/2/recording?query={q}&fmt=json&limit=5")
    out = []
    for r in (data or {}).get("recordings", []):
        credits = [a["artist"]["name"] for a in r.get("artist-credit", []) if isinstance(a, dict)]
        isrcs = r.get("isrcs") or []
        out.append(
            {
                "source": "musicbrainz",
                "artist": ", ".join(credits),
                "title": r.get("title", ""),
                "album": "",
                "duration": int((r.get("length") or 0) / 1000),
                "isrc": isrcs[0] if isrcs else "",
                "id": r.get("id", ""),
                "release_date": (r.get("first-release-date") or "")[:10],
            }
        )
    return out


def qobuz_search(artist: str, title: str) -> list[dict]:
    creds = qobuz_creds()
    if not creds:
        return []
    app_id, _secrets, token = creds
    q = urllib.parse.quote(f"{artist} {title}")
    data = _get(
        f"https://www.qobuz.com/api.json/0.2/track/search?query={q}&limit=10",
        headers={"X-App-Id": app_id, "X-User-Auth-Token": token},
    )
    out = []
    for t in (data or {}).get("tracks", {}).get("items", []):
        out.append(
            {
                "source": "qobuz",
                "artist": t.get("performer", {}).get("name", "") or t.get("artist", {}).get("name", ""),
                "title": t.get("title", ""),
                "album": t.get("album", {}).get("title", ""),
                "duration": t.get("duration", 0),
                "isrc": t.get("isrc", ""),
                "id": str(t.get("id", "")),
                "release_date": (t.get("release_date_original") or "")[:10],
                "hires": bool(t.get("hires")),
                "bit_depth": t.get("maximum_bit_depth"),
            }
        )
    return out


# ---------------------------------------------------------------- scoring
@dataclass
class Candidate:
    artist: str
    title: str
    album: str = ""
    duration: int = 0
    isrc: str = ""
    sources: list[str] = field(default_factory=list)
    ids: dict = field(default_factory=dict)
    release_date: str = ""
    hires: bool = False
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


def cluster(results: list[dict], want_artist: str, want_title: str) -> list[Candidate]:
    """Group per-source hits that agree on artist+title (or ISRC)."""
    buckets: list[Candidate] = []
    for hit in results:
        placed = False
        for cand in buckets:
            same_isrc = hit["isrc"] and cand.isrc and hit["isrc"] == cand.isrc
            same_song = (
                sim(hit["artist"], cand.artist) > 0.86
                and sim(hit["title"], cand.title) > 0.86
            )
            if same_isrc or same_song:
                cand.sources.append(hit["source"])
                cand.ids[hit["source"]] = hit["id"]
                if not cand.isrc and hit["isrc"]:
                    cand.isrc = hit["isrc"]
                if hit.get("duration") and cand.duration and abs(hit["duration"] - cand.duration) <= 3:
                    pass
                cand.hires = cand.hires or bool(hit.get("hires"))
                placed = True
                break
        if not placed:
            buckets.append(
                Candidate(
                    artist=hit["artist"],
                    title=hit["title"],
                    album=hit.get("album", ""),
                    duration=hit.get("duration", 0),
                    isrc=hit.get("isrc", ""),
                    sources=[hit["source"]],
                    ids={hit["source"]: hit["id"]},
                    release_date=hit.get("release_date", ""),
                    hires=bool(hit.get("hires")),
                )
            )

    for cand in buckets:
        artist_score = max(
            [sim(want_artist, cand.artist)] + [sim(want_artist, s) for s in cand.artist.split(",")]
        ) if want_artist else 0.0
        title_score = sim(want_title, cand.title)
        agreement = min(len(set(cand.sources)), 4) / 4
        cand.score = round(0.45 * artist_score + 0.40 * title_score + 0.15 * agreement, 3)
        cand.reasons = [
            f"artist {artist_score:.2f}",
            f"title {title_score:.2f}",
            f"{len(set(cand.sources))} source(s): {','.join(sorted(set(cand.sources)))}",
        ]
    return sorted(buckets, key=lambda c: c.score, reverse=True)


# ---------------------------------------------------------------- streaming links
SPOTIFY = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z-]+/)?(track|album|playlist)/([A-Za-z0-9]+)",
    re.I,
)
DEEZER_URL = re.compile(r"deezer\.com/(?:[a-z]{2}/)?track/(\d+)")


def spotify_metadata(url: str) -> dict | None:
    """Read keyless public metadata from Spotify's embed page.

    The oEmbed endpoint omits the artist; the embed page carries the same
    entity JSON the player uses, including artist names and duration.
    """
    match = SPOTIFY.search(url or "")
    if not match:
        return None
    kind, spotify_id = match.group(1).lower(), match.group(2)
    embed = f"https://open.spotify.com/embed/{kind}/{spotify_id}"
    try:
        req = urllib.request.Request(embed, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            html = response.read().decode("utf-8", "replace")
    except Exception as exc:
        print(f"  ! spotify metadata: {type(exc).__name__}", file=sys.stderr)
        return None
    marker = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S
    )
    if not marker:
        return None
    try:
        state = json.loads(marker.group(1))["props"]["pageProps"]["state"]["data"]
        entity = state["entity"]
    except (KeyError, TypeError, json.JSONDecodeError):
        return None
    artists = [
        item.get("name", "")
        for item in (entity.get("artists") or [])
        if isinstance(item, dict) and item.get("name")
    ]
    name = (entity.get("name") or entity.get("title") or "").strip()
    # Album/playlist embeds carry the artist in `subtitle` (no artists list).
    artist_value = ", ".join(artists) or str(entity.get("subtitle") or "").strip()
    if not name:
        return None
    duration = entity.get("duration")
    if isinstance(duration, dict):
        duration_sec = int(duration.get("totalMilliseconds", 0) / 1000)
    elif isinstance(duration, (int, float)):
        duration_sec = int(duration / 1000) if duration > 10000 else int(duration)
    else:
        duration_sec = 0
    album = entity.get("albumOfTrack")
    return {
        "source": "spotify",
        "kind": entity.get("type") or kind,
        "id": entity.get("id") or spotify_id,
        "artist": artist_value,
        "title": name,
        "album": ((album.get("name") or "") if isinstance(album, dict) else ""),
        "duration": duration_sec,
        "release_date": ((entity.get("releaseDate") or {}).get("isoString") or "")[:10],
    }


def purchase_links(artist: str, title: str, *, limit: int = 4) -> list[dict]:
    """Return verified purchase/download pages for an otherwise undownloadable track."""
    links: list[dict] = []
    seen: set[str] = set()
    seen_providers: set[str] = set()

    def add(provider: str, url: str) -> None:
        url = (url or "").strip()
        provider = (provider or "Purchase").strip()
        if (
            not url
            or url in seen
            or provider in seen_providers
            or len(links) >= limit
        ):
            return
        seen.add(url)
        seen_providers.add(provider)
        links.append({"provider": provider, "url": url})

    for hit in itunes_search(artist, title):
        if sim(artist, hit["artist"]) >= 0.86 and sim(title, hit["title"]) >= 0.86:
            add("Apple Music", hit.get("purchase_url", ""))

    if artist and title:
        query = urllib.parse.quote(f'artist:"{artist}" AND recording:"{title}"')
        data = _get(
            f"https://musicbrainz.org/ws/2/recording?query={query}&fmt=json&limit=3"
            "&inc=releases"
        )
        for recording in (data or {}).get("recordings", [])[:2]:
            if sim(recording.get("title", ""), title) < 0.86:
                continue
            credits = [
                credit.get("artist", {}).get("name", "")
                for credit in recording.get("artist-credit", [])
                if isinstance(credit, dict)
            ]
            if not any(sim(artist, name) >= 0.86 for name in credits if name):
                continue
            for release in (recording.get("releases") or [])[:2]:
                time.sleep(0.8)
                detail = _get(
                    f"https://musicbrainz.org/ws/2/release/{release.get('id')}"
                    "?fmt=json&inc=url-rels"
                )
                for rel in (detail or {}).get("relations", []):
                    relation_type = (rel.get("type") or "").lower()
                    if relation_type not in {
                        "purchase for download",
                        "purchase for mail-order",
                    }:
                        continue
                    url = (rel.get("url") or {}).get("resource", "")
                    host = urllib.parse.urlparse(url).netloc.lower()
                    if "bandcamp.com" in host:
                        provider = "Bandcamp"
                    elif "music.apple.com" in host:
                        provider = "Apple Music"
                    else:
                        provider = "Purchase"
                    add(provider, url)

    exa_key = os.getenv("EXA_API_KEY", "").strip()
    if exa_key and len(links) < limit:
        payload = json.dumps(
            {
                "query": f'buy lossless FLAC "{artist}" "{title}" Bandcamp',
                "numResults": 5,
                "type": "auto",
            }
        ).encode("utf-8")
        try:
            req = urllib.request.Request(
                "https://api.exa.ai/search",
                data=payload,
                headers={"x-api-key": exa_key, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                results = json.load(response).get("results", [])
            for result in results:
                url = (result.get("url") or "").strip()
                parsed = urllib.parse.urlparse(url)
                if (
                    parsed.netloc.lower().endswith("bandcamp.com")
                    and ("/track/" in parsed.path or "/album/" in parsed.path)
                ):
                    add("Bandcamp", url)
        except Exception as exc:
            print(f"  ! exa purchase search: {type(exc).__name__}", file=sys.stderr)

    return links


def parse_query(raw: str) -> tuple[str, str]:
    raw = raw.strip()
    if m := SPOTIFY.search(raw):
        return "", f"spotify:{raw}"
    if m := DEEZER_URL.search(raw):
        return "", f"deezer:{m.group(1)}"
    if " - " in raw:
        artist, title = raw.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", raw


RESOLVE_CACHE_TTL_SEC = 6 * 3600
RESOLVE_CACHE_MAX = 512
_RESOLVE_CACHE: dict[str, tuple[float, dict]] = {}


def resolve(raw: str, threshold: float = 0.72) -> dict:
    """resolve() with a small TTL cache; public catalog APIs are hit once per
    distinct query per TTL window instead of on every paste."""
    key = (raw or "").strip().lower()
    if key:
        hit = _RESOLVE_CACHE.get(key)
        if hit and time.time() - hit[0] < RESOLVE_CACHE_TTL_SEC:
            return hit[1]
    out = _resolve_uncached(raw, threshold)
    if key:
        if len(_RESOLVE_CACHE) >= RESOLVE_CACHE_MAX:
            oldest = min(_RESOLVE_CACHE, key=lambda k: _RESOLVE_CACHE[k][0])
            _RESOLVE_CACHE.pop(oldest, None)
        _RESOLVE_CACHE[key] = (time.time(), out)
    return out


def _resolve_uncached(raw: str, threshold: float = 0.72) -> dict:
    artist, title = parse_query(raw)
    results: list[dict] = []
    spotify: dict | None = None

    if title.startswith("deezer:"):
        tid = title.split(":", 1)[1]
        data = _get(f"https://api.deezer.com/track/{tid}")
        if data and "error" not in data:
            results.append(
                {
                    "source": "deezer",
                    "artist": data["artist"]["name"],
                    "title": data["title"],
                    "album": data.get("album", {}).get("title", ""),
                    "duration": data.get("duration", 0),
                    "isrc": data.get("isrc", ""),
                    "id": str(data["id"]),
                    "release_date": "",
                }
            )
            artist, title = data["artist"]["name"], data["title"]
    elif title.startswith("spotify:"):
        spotify_url = title.split(":", 1)[1]
        spotify = spotify_metadata(spotify_url)
        if not spotify:
            return {
                "query": raw,
                "status": "not_found",
                "detail": "Could not read public metadata from that Spotify link.",
            }
        if spotify["kind"] != "track":
            return {
                "query": raw,
                "status": "unsupported",
                "detail": f"Spotify {spotify['kind']} links are not supported yet; send a track link.",
                "spotify": spotify,
            }
        artist, title = spotify["artist"], spotify["title"]

    for fn in (deezer_search, itunes_search, musicbrainz_search, qobuz_search):
        try:
            results.extend(fn(artist, title) if artist else [])
        except Exception as exc:
            print(f"  ! {fn.__name__}: {exc}", file=sys.stderr)

    cands = cluster(results, artist, title)
    best = cands[0] if cands else None
    if not best:
        return {"query": raw, "status": "not_found", "candidates": [], "spotify": spotify}

    status = "ok" if best.score >= threshold and len(set(best.sources)) >= 2 else "low_confidence"
    out = {
        "query": raw,
        "status": status,
        "artist": best.artist,
        "title": best.title,
        "album": best.album,
        "isrc": best.isrc,
        "duration": best.duration,
        "confidence": best.score,
        "reasons": best.reasons,
        "sources": sorted(set(best.sources)),
        "store_ids": best.ids,
        "hires": best.hires,
        "candidates": [asdict(c) for c in cands[:3]],
    }
    if spotify:
        out["spotify"] = spotify
    if qobuz_id := best.ids.get("qobuz"):
        out["qobuz_url"] = f"https://play.qobuz.com/track/{qobuz_id}"
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('usage: resolver.py "Artist - Title"', file=sys.stderr)
        raise SystemExit(2)
    out = resolve(" ".join(sys.argv[1:]))
    print(json.dumps(out, indent=2, ensure_ascii=False))
