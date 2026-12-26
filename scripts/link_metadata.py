"""Keyless metadata extraction for pasted music links.

Given any URL (Bandcamp track/album, Apple Music, YouTube, SoundCloud,
Spotify album, or a generic page), return {"artist", "title", "kind"} so the
Tidal/Deezer/Qobuz catalog search can find the same release and the bot can
download lossless from an authenticated provider.

No API keys and no model in the loop: plain HTTP fetches plus the public
oEmbed/og-metadata endpoints every provider serves anyway. The bot's AI
extractor is only the fallback for pages this cannot parse.
"""
from __future__ import annotations

import json
import re
from html import unescape as _html_unescape
import urllib.parse
import urllib.request

UA = "songbot/0.1 (+https://github.com/nousresearch/hermes)"
TIMEOUT = 12


def _get_text(url: str) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            return response.read().decode("utf-8", "replace")
    except Exception:
        return None


def _get_json(url: str) -> dict | None:
    text = _get_text(url)
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _unescape(value: str) -> str:
    try:
        return json.loads(f'"{value}"')
    except ValueError:
        return value


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u200b", "")).strip(" -–— ")


# ---------------------------------------------------------------- regexes
OG_TITLE = re.compile(
    r'<meta\s+(?:property|name)=["\'](?:og:title|title)["\']\s+'
    r'content=["\']([^"\']*)["\']',
    re.I,
)
OG_SITE = re.compile(
    r'<meta\s+(?:property|name)=["\']og:site_name["\']\s+content=["\']([^"\']*)["\']',
    re.I,
)
BC_ARTIST = re.compile(r'"artist":\s*"((?:[^"\\]|\\.)*)"')
BC_ALBUM_TITLE = re.compile(r'"album_title":\s*"((?:[^"\\]|\\.)*)"')
BC_TRACK_TITLE = re.compile(r'"title":\s*"((?:[^"\\]|\\.)*)"')
APPLE_ID = re.compile(r"music\.apple\.com/(?:[a-z]{2}/)?(?:album|song)/[^/?#]*/(?:id)?(pl\.[A-Za-z0-9]+|\d+)", re.I)
YOUTUBE_ID = re.compile(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/shorts/)([A-Za-z0-9_-]{6,})")


# ---------------------------------------------------------------- providers
def _spotify(url: str) -> dict | None:
    # track_resolver already reads the keyless Spotify embed page for any kind.
    try:
        from track_resolver import spotify_metadata
    except ImportError:
        return None
    data = spotify_metadata(url)
    if not data:
        return None
    kind = "album" if str(data.get("kind", "")).lower() in ("album",) else "track"
    artist = _clean(str(data.get("artist") or ""))
    title = _clean(str(data.get("title") or ""))
    if not artist or not title:
        return None
    out = {"artist": artist, "title": title, "kind": kind}
    if data.get("duration"):
        out["duration"] = int(data.get("duration") or 0)
    return out


def _deezer(url: str) -> dict | None:
    match = re.search(r"deezer\.com/(?:[a-z]{2}/)?(track|album)/(\d+)", url, re.I)
    if not match:
        return None
    kind, item_id = match.group(1).lower(), match.group(2)
    data = _get_json(f"https://api.deezer.com/{kind}/{item_id}")
    if not data or "error" in data:
        return None
    artist = ""
    artist_obj = data.get("artist") or {}
    if isinstance(artist_obj, dict):
        artist = str(artist_obj.get("name") or "")
    out = {
        "artist": _clean(artist),
        "title": _clean(str(data.get("title") or "")),
        "kind": kind,
    }
    if data.get("duration"):
        out["duration"] = int(data.get("duration") or 0)
    return out


def _bandcamp(url: str) -> dict | None:
    if "bandcamp.com" not in url.lower():
        return None
    kind = "album" if re.search(r"/album/", url, re.I) else "track"
    html = _get_text(url)
    if not html and url != url.lower():
        # Bandcamp routes are case-sensitive on the path and its slugs are
        # always lowercase — retry the lowercased URL for pasted /ALBUM/ links.
        html = _get_text(url.lower())
    if not html:
        return None
    # 1) JSON-LD — current Bandcamp markup (MusicRecording=track, MusicAlbum=album).
    #    Defensive on purpose: the block can be a bare object, a list, or wrap
    #    entities in @graph; byArtist can be one object or a list; names can
    #    carry HTML entities.
    ld_result: dict | None = None
    stack: list = []
    for block in re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    ):
        parsed = None
        try:
            parsed = json.loads(block)
        except ValueError:
            try:
                parsed = json.loads(_html_unescape(block))
            except ValueError:
                continue
        stack.extend(parsed if isinstance(parsed, list) else [parsed])
        graph_items = [
            sub
            for sub in stack
            if isinstance(sub, dict) and isinstance(sub.get("@graph"), list)
        ]
        for graph in graph_items:
            stack.extend(graph["@graph"])
    ld_result: dict | None = None
    for item in stack:
        if not isinstance(item, dict):
            continue
        ld_type = str(item.get("@type") or "")
        if ld_type not in ("MusicRecording", "MusicAlbum"):
            continue
        by = item.get("byArtist")
        if isinstance(by, list):
            artist = ", ".join(
                _html_unescape(str(part.get("name") or "")).strip()
                for part in by
                if isinstance(part, dict) and part.get("name")
            )
        elif isinstance(by, dict):
            artist = _html_unescape(str(by.get("name") or "")).strip()
        else:
            artist = _html_unescape(str(by or "")).strip()
        title = _clean(_html_unescape(str(item.get("name") or "")))
        if not title:
            continue
        if title.lower() in ("page not found", "not found"):
            return None
        ld_result = {
            "artist": _clean(artist),
            "title": title,
            "kind": "album" if ld_type == "MusicAlbum" else "track",
        }
        if ld_result["artist"]:
            return ld_result
        # Title without an artist: keep it, source the artist from og below.
        break
    # 2) Legacy TralbumData blob.
    match = re.search(r"var TralbumData = (.*?);\s*</script>", html, re.S)
    blob = match.group(1) if match else html
    artist_m = BC_ARTIST.search(blob)
    title_m = (BC_ALBUM_TITLE if kind == "album" else BC_TRACK_TITLE).search(blob)
    artist = _unescape(artist_m.group(1)) if artist_m else ""
    title = _unescape(title_m.group(1)) if title_m else ""
    # 3) og:title fallback ("Title, by Artist" / "Artist - Title" / dashes).
    if not title and ld_result:
        title = ld_result["title"]
        kind = ld_result["kind"]
    if not title:
        og = OG_TITLE.search(html)
        if og:
            raw = _clean(og.group(1))
            if raw.lower() in ("page not found", "not found"):
                return None
            if ", by " in raw:
                title, _, artist = raw.rpartition(", by ")
                title = _clean(title)
                artist = _clean(artist)
            elif re.search(r"\s+[-–—]\s+", raw) and not artist:
                artist, title = re.split(r"\s+[-–—]\s+", raw, maxsplit=1)
                artist = _clean(artist)
                title = _clean(title)
            else:
                title = raw
    if not artist:
        site = OG_SITE.search(html)
        artist = _clean(site.group(1)) if site else ""
    if not title or not artist:
        return None
    return {"artist": _clean(artist), "title": _clean(title), "kind": kind}


def _apple_music(url: str) -> dict | None:
    match = APPLE_ID.search(url)
    if not match:
        return None
    # Apple track links are album URLs with a ?i=<track id> — prefer the
    # track: the user pasted a song, not the whole album it lives in.
    track_id = re.search(r"[?&]i=(\d+)", url or "")
    if track_id:
        data = _get_json(
            f"https://itunes.apple.com/lookup?id={urllib.parse.quote(track_id.group(1))}"
        )
        results = (data or {}).get("results") or []
        if results and str(results[0].get("wrapperType") or "") == "track":
            row = results[0]
            artist = _clean(str(row.get("artistName") or ""))
            title = _clean(str(row.get("trackName") or ""))
            if title:
                out = {"artist": artist, "title": title, "kind": "track"}
                ms = row.get("trackTimeMillis")
                if ms:
                    out["duration"] = int(ms) // 1000
                return out
    data = _get_json(f"https://itunes.apple.com/lookup?id={urllib.parse.quote(match.group(1))}")
    results = (data or {}).get("results") or []
    if not results:
        return None
    row = results[0]
    wrapper = str(row.get("wrapperType") or "")
    kind = "album" if wrapper == "collection" or bool(row.get("collectionName")) else "track"
    title_key = "collectionName" if kind == "album" else "trackName"
    title = str(row.get(title_key) or row.get("trackName") or row.get("collectionName") or "")
    return {
        "artist": _clean(str(row.get("artistName") or "")),
        "title": _clean(title),
        "kind": kind,
    }


def _oembed(endpoint: str, url: str, kind_hint: str = "track") -> dict | None:
    data = _get_json(f"{endpoint}?url={urllib.parse.quote(url, safe='')}&format=json")
    if not data:
        return None
    title = str(data.get("title") or "")
    author = str(data.get("author_name") or "")
    if not title:
        return None
    artist, name = author, title
    if " - " in title and not author:
        artist, name = [p.strip() for p in title.split(" - ", 1)]
    return {"artist": _clean(artist), "title": _clean(name), "kind": kind_hint}


def _generic(url: str) -> dict | None:
    html = _get_text(url)
    if not html:
        return None
    og = OG_TITLE.search(html)
    if not og:
        return None
    raw = _clean(og.group(1))
    site = OG_SITE.search(html)
    site_name = _clean(site.group(1)) if site else ""
    artist, title = "", raw
    if " - " in raw:
        left, right = [p.strip() for p in raw.split(" - ", 1)]
        artist, title = (left, right) if site_name.lower() in left.lower() else ("", raw)
    if not artist and site_name:
        artist = site_name
    if not title:
        return None
    return {"artist": _clean(artist), "title": _clean(title), "kind": "track"}


def extract(url: str) -> dict | None:
    """Return {"artist", "title", "kind"} for a pasted music link, or None.

    Never raises: a broken parser or a hostile page degrades to None (the bot
    then falls back to its AI extractor) instead of crashing the handler.
    """
    value = (url or "").strip()
    if not value.lower().startswith(("http://", "https://")):
        return None
    low = value.lower()
    try:
        if "spotify.com" in low:
            return _spotify(value)
        if "deezer.com" in low:
            return _deezer(value)
        if "bandcamp.com" in low:
            return _bandcamp(value)
        if "music.apple.com" in low:
            return _apple_music(value)
        if "youtube.com" in low or "youtu.be" in low:
            return _oembed("https://www.youtube.com/oembed", value)
        if "soundcloud.com" in low:
            return _oembed("https://soundcloud.com/oembed", value, kind_hint="track")
        return _generic(value)
    except Exception:  # noqa: BLE001
        return None


if __name__ == "__main__":
    import sys

    out = extract(" ".join(sys.argv[1:]))
    print(json.dumps(out, indent=2, ensure_ascii=False))
