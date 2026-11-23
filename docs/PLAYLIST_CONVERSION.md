# Playlist conversion and download

## Purpose

EchoDub accepts a public playlist link from Spotify, Apple Music, SoundCloud, or Bandcamp, extracts its tracks, matches each track to a lossless download target, and then either:

- downloads every confident match from Qobuz, Tidal, or Deezer in one background job, or
- creates a private Qobuz playlist from the Qobuz subset.

The source platform is metadata only. Only **Qobuz, Tidal, and Deezer** are valid download targets. Spotify, Apple Music, SoundCloud, Bandcamp, iTunes, and MusicBrainz never appear as download choices.

## Supported input URLs

| Source | URL shape | Extraction |
|---|---|---|
| Spotify | `open.spotify.com/playlist/<id>` | Public embed `__NEXT_DATA__` track list |
| Apple Music | `music.apple.com/<region>/playlist/<slug>/pl.<id>` | `serialized-server-data` page JSON |
| SoundCloud | `soundcloud.com/<user>/sets/<slug>` | `window.__sc_hydration` playlist object |
| Bandcamp | `<artist>.bandcamp.com/album/<slug>` | `data-tralbum` release JSON |

### Extraction limits

- Spotify's public embed exposes at most **100 tracks**. The UI reports when the source may be truncated.
- Apple's page currently returns up to **300 tracks**.
- SoundCloud includes only tracks present in the hydrated public set data. Unavailable or region-blocked entries may be absent.
- Bandcamp albums, EPs, and multi-track releases are treated as playlists.

For Spotify playlists larger than 100 tracks, add a Spotify Web API client-credentials token to lift the cap. Without it, the converter intentionally reports truncation rather than pretending the list is complete.

## Matching pipeline

For every extracted track:

1. **Normalize** artist and title: case, punctuation, Unicode, featured-artist noise, and remaster/version punctuation.
2. **Guard versions first.** Extract version markers from parentheses, brackets, and dash suffixes:
   - remix, live, radio edit, extended, instrumental, acoustic, dub, club, vocal, edit, bootleg, VIP, flip, rework, remaster.
   - A candidate with a missing or extra version marker is rejected.
   - When both titles contain a remix/rework label, the remixer label must also be similar. `Song (Four Tet Remix)` cannot become `Song (Other Remix)`.
   - `Original Mix`, `Album Version`, and similar neutral labels do not create false conflicts.
3. **Search Qobuz and Deezer directly.** Search the full title first; if there is no compatible result, search the base title and keep the version-compatible remix candidates.
4. **Search Tidal when Qobuz has no confident match**, using the existing Orpheus Tidal session. This keeps Tidal fallback from slowing down tracks that Qobuz already resolves.
5. **Score metadata.** Artist similarity, title similarity, and duration agreement produce a confidence score. An exact artist/title with close duration is accepted without an ISRC lookup.
6. **Use ISRC only below the confidence threshold.** This is deliberate: ISRC is the disambiguator, not the first filter.
   - Use a source ISRC when present.
   - Otherwise query MusicBrainz for a recording ISRC.
   - Accept the candidate only when its ISRC matches exactly.
   - If an ISRC is known and no candidate matches it, the track becomes `missing`; incorrect candidates are not offered.
   - MusicBrainz is rate-limited to one request per second and cached.
7. **Target preference:** Qobuz → Tidal → Deezer. Qobuz is preferred because it can seed a Qobuz playlist; Tidal is preferred over Deezer because the current Tidal path is verified Hi-Res lossless.
   - **Deezer is disabled by default.** `ECHO_DUB_DEEZER_LOSSLESS=0` means Deezer is not searched or offered. Set it to `1` only after the saved Orpheus Deezer session is Premium/HiFi and a lossless download has been verified.
8. **Cache** every outcome for 30 days in SQLite. Cached data includes the target service, target ID/URL, confidence, status, reason, and review candidates.

### Status buckets

- `matched`: safe to auto-add/download.
- `uncertain`: no confident match and no ISRC confirmation. Up to **four** Qobuz/Tidal/Deezer candidates are stored.
- `missing`: no version-compatible target result, or an ISRC proved that the candidates are wrong.

## Telegram review flow

When uncertain tracks exist, EchoDub sends one review message per uncertain track:

```text
🔎 Review 2 uncertain tracks
Source: Artist — Song (Four Tet Remix)
Pick the closest Qobuz match:

[ Song (Four Tet Remix) ]
[ Song (Four Tet Remix - Extended) ]
[ Song (Four Tet Remix - Radio Edit) ]
[ Song ]
```

- Up to four buttons, labeled with the candidate song title.
- If two candidates share a title, the artist is appended to the label.
- Selecting a button promotes the track to `matched` and advances to the next uncertain track.
- Uncertain tracks are never included until the user picks one.
- The summary message updates its matched counts after review.

## Actions

### Download all

- Writes a manifest containing every matched track's service URL.
- `music-playlist-dl` downloads tracks sequentially in one background job.
- Qobuz tracks use Streamrip; Tidal and Deezer use Orpheus.
- One status message is edited with `Playlist · N/M`; it is deleted after delivery.
- Audio is delivered one file per track using the normal final-message layout.

### Create Qobuz playlist

- Creates a **private** Qobuz playlist.
- Only Qobuz matches are included; Tidal- and Deezer-only tracks cannot be added to a Qobuz playlist.
- Returns the `play.qobuz.com/playlist/<id>` URL.
- The playlist name is `<source title> · <Source> → Qobuz`.

## State

| Path | Purpose |
|---|---|
| `/root/bots/echodubbot/playlist_sessions/<token>.json` | Playlist metadata, matches, review choices, Qobuz result |
| `/root/bots/echodubbot/playlist_sessions/<token>.download.json` | Download manifest |
| `/root/bots/echodubbot/playlist_cache.sqlite3` | 30-day match cache (`matches_v3`) |
| `/srv/music/orpheus/` | Delivered download staging |

Session and manifest files are `0600`; session directories are `0700`. Sessions expire after seven days.

## Run tests

```bash
/opt/homebrew/bin/python3.12 -m unittest tests.test_playlist_converter -v
/opt/homebrew/bin/python3.12 -m unittest discover -s tests
```

Live extraction check:

```bash
python3 scripts/playlist_converter.py "https://open.spotify.com/playlist/..."
```

## Known limits

- Spotify >100 tracks requires a Web API token.
- Qobuz playlist creation is the only playlist write path implemented. Tidal and Deezer playlist writes need separate API clients and are not used.
- Deezer is a valid target only when `ECHO_DUB_DEEZER_LOSSLESS=1`. A free Deezer session returns `MP3_128` and must not be used for download.
- A single playlist download is sequential by design; this avoids flooding the host and Telegram.
- Spotify's 30-second previews are never used as downloads.
- Telegram bot uploads are limited to about 50 MB. Long 24-bit FLAC files can exceed that cap; EchoDub now offers an encrypted croc link instead. See `docs/LARGE_FILE_DELIVERY.md`.
