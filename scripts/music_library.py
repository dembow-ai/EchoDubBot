#!/usr/bin/env python3
"""SQLite library index for EchoDubBot downloads.

One small database (`/root/bots/echodubbot/library.db`, override with
ECHO_DUB_LIBRARY_DB) that replaces filesystem walks for dedup and powers
/history:

    tracks     norm_key (normalized "artist - title"), isrc, source (qobuz |
               tidal | deezer | ...), path (unique), url, size, timestamps
    deliveries chat_id + sent_at per delivery (re-sends included)

CLI (installed as /usr/local/bin/music-library):
    music-library add   --path P [--source S] [--url U] [--title T]
                        [--chat C]           upsert file + optional delivery
    music-library find  "Artist - Title" [--source S]
                                             best matching path (exit 1 = none)
    music-library sent  --path P --chat C   log a delivery of an existing file
    music-library scan  [--root /srv/music] index unindexed library files
    music-library history --chat C [--limit N]   recent deliveries (JSON)
    music-library stats                      per-source counts (JSON)

Dedup is same-source by default (--source filters strictly): a match in
another provider's library is NOT a substitute for downloading from the
authenticated provider. ISRC is stored when tags carry it; matching is
norm_key first, then token scoring.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

DB_PATH = os.getenv("ECHO_DUB_LIBRARY_DB", "/root/bots/echodubbot/library.db")
EXTS = (".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".wav")
SCAN_SOURCES = ("qobuz", "tidal", "deezer", "orpheus")


SCHEMA = """
        CREATE TABLE IF NOT EXISTS tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            norm_key TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            isrc TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            path TEXT NOT NULL UNIQUE,
            url TEXT NOT NULL DEFAULT '',
            size INTEGER NOT NULL DEFAULT 0,
            job_title TEXT NOT NULL DEFAULT '',
            added_at INTEGER NOT NULL DEFAULT 0,
            last_sent_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_tracks_norm ON tracks(norm_key);
        CREATE INDEX IF NOT EXISTS idx_tracks_isrc ON tracks(isrc);
        CREATE INDEX IF NOT EXISTS idx_tracks_source ON tracks(source);
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL DEFAULT '',
            sent_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_deliveries_chat ON deliveries(chat_id, sent_at);
        CREATE TABLE IF NOT EXISTS prefs (
            chat_id TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (chat_id, key)
        );
        """


def connect(db_path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    # Parallel music-library processes (post-download jobs) must serialize
    # politely: busy_timeout makes every statement wait instead of failing
    # fast, and WAL (best effort — the first transition needs a brief
    # exclusive lock) keeps readers and writers from blocking each other.
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    # Create the schema only when missing — read paths skip DDL entirely.
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tracks'"
    ).fetchone()
    if not known:
        conn.executescript(SCHEMA)
    return conn


def get_pref(chat_id: str | int, key: str, db_path: str = DB_PATH) -> str | None:
    """Per-chat preference value, or None when unset (caller applies fallback)."""
    conn = connect(db_path)
    try:
        row = conn.execute(
            "SELECT value FROM prefs WHERE chat_id = ? AND key = ?",
            (str(chat_id), key),
        ).fetchone()
    finally:
        conn.close()
    return row["value"] if row else None


def set_pref(chat_id: str | int, key: str, value: str, db_path: str = DB_PATH) -> None:
    conn = connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO prefs (chat_id, key, value, updated_at) VALUES (?,?,?,?)
            ON CONFLICT(chat_id, key) DO UPDATE SET value=excluded.value,
                updated_at=excluded.updated_at
            """,
            (str(chat_id), key, str(value), int(time.time())),
        )
        conn.commit()
    finally:
        conn.close()


def norm(value: str) -> str:
    value = re.sub(r"\.(flac|mp3|m4a|aac|ogg|opus|aiff|wav)$", "", value or "", flags=re.I)
    value = re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()
    return re.sub(r"^\d+\s+", "", value)


def split_artist_title(raw: str) -> tuple[str, str]:
    text = re.sub(r"\.(flac|mp3|m4a|aac|ogg|opus|aiff|wav)$", "", raw or "", flags=re.I)
    if " - " in text:
        artist, title = text.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", text.strip()


def read_tags(path: str) -> dict:
    """Best-effort artist/title/isrc from the file via ffprobe."""
    out = {
        "artist": "",
        "title": "",
        "isrc": "",
    }
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format_tags",
                "-of", "json", path,
            ],
            capture_output=True,
            timeout=20,
        )
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return out
    tags = (data.get("format") or {}).get("tags") or {}
    for key, value in tags.items():
        low = str(key).lower()
        if low == "artist" and not out["artist"]:
            out["artist"] = str(value).strip()
        elif low == "title" and not out["title"]:
            out["title"] = str(value).strip()
        elif low == "isrc" and not out["isrc"]:
            out["isrc"] = str(value).strip()
    return out


def _row_from_path(path: str, source: str, url: str, job_title: str) -> dict:
    filename = os.path.basename(path)
    tags = read_tags(path)
    artist = tags["artist"] or split_artist_title(filename)[0]
    title = tags["title"] or split_artist_title(filename)[1]
    if not artist and not title:
        artist, title = split_artist_title(job_title or filename)
    return {
        "norm_key": norm(f"{artist} - {title}" if artist else title),
        "artist": artist,
        "title": title,
        "isrc": tags["isrc"],
        "source": (source or "").strip().lower(),
        "path": path,
        "url": (url or "").strip(),
        "size": os.path.getsize(path) if os.path.exists(path) else 0,
        "job_title": job_title or "",
        "added_at": int(time.time()),
    }


def add_track(
    path: str,
    source: str = "",
    url: str = "",
    job_title: str = "",
    chat_id: str = "",
    db_path: str = DB_PATH,
) -> int:
    """Upsert a file into the index; log a delivery when chat_id is given."""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        raise IsADirectoryError(path)
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    row = _row_from_path(path, source, url, job_title)
    conn = connect(db_path)
    try:
        existing = conn.execute(
            "SELECT id, added_at FROM tracks WHERE path = ?", (path,)
        ).fetchone()
        if existing:
            last_sent = int(time.time()) if chat_id else int(existing["last_sent_at"] or 0)
            conn.execute(
                """
                UPDATE tracks SET norm_key=?, artist=?, title=?, isrc=?, source=?,
                    url=?, size=?, job_title=?, last_sent_at=?
                WHERE id=?
                """,
                (
                    row["norm_key"], row["artist"], row["title"], row["isrc"],
                    row["source"], row["url"], row["size"], row["job_title"],
                    last_sent,
                    existing["id"],
                ),
            )
            track_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO tracks (norm_key, artist, title, isrc, source, path,
                    url, size, job_title, added_at, last_sent_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    row["norm_key"], row["artist"], row["title"], row["isrc"],
                    row["source"], row["path"], row["url"], row["size"],
                    row["job_title"], row["added_at"],
                    int(time.time()) if chat_id else 0,
                ),
            )
            track_id = int(cur.lastrowid)
        if chat_id:
            conn.execute(
                "INSERT INTO deliveries (track_id, chat_id, sent_at) VALUES (?,?,?)",
                (track_id, str(chat_id), int(time.time())),
            )
        conn.commit()
        return track_id
    finally:
        conn.close()


def _token_score(query_tokens: set[str], core: set[str], artist: set[str], file_key: str) -> int:
    tokens = set(file_key.split())
    if not tokens:
        return -1
    if core and not core.issubset(tokens):
        return -1
    subset = tokens.issubset(query_tokens) or query_tokens.issubset(tokens)
    artist_hit = bool(artist) and artist.issubset(tokens)
    if not (subset or artist_hit):
        return -1
    return len(tokens & query_tokens)


def find_track(
    query: str,
    source: str = "",
    db_path: str = DB_PATH,
) -> str:
    """Best matching existing path for the query, same-source when given."""
    conn = connect(db_path)
    try:
        sql = "SELECT * FROM tracks"
        params: list = []
        if source:
            sql += " WHERE source = ?"
            params.append(source.strip().lower())
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    want = norm(query)
    if not want:
        return ""
    want_tokens = set(want.split())
    if " - " in query:
        artist_part, title_part = query.split(" - ", 1)
        core = set(norm(title_part).split())
        artist = set(norm(artist_part).split())
    else:
        core, artist = want_tokens, set()

    # 1) exact normalized key, newest first
    exact = [r for r in rows if r["norm_key"] == want and os.path.exists(r["path"])]
    if exact:
        exact.sort(key=lambda r: r["added_at"], reverse=True)
        return exact[0]["path"]

    # 2) token scoring (same rules as the filesystem matcher)
    best_score, best_path = -1, ""
    for r in rows:
        if not os.path.exists(r["path"]):
            continue
        score = _token_score(want_tokens, core, artist, r["norm_key"])
        if score > best_score:
            best_score, best_path = score, r["path"]
    return best_path if best_score >= 0 else ""


def scan_library(root: str = "/srv/music", db_path: str = DB_PATH) -> dict:
    """Index files on disk that are not in the database yet."""
    added = 0
    scanned = 0
    for source in SCAN_SOURCES:
        base = os.path.join(root, source)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for name in filenames:
                if os.path.splitext(name)[1].lower() not in EXTS:
                    continue
                scanned += 1
                path = os.path.abspath(os.path.join(dirpath, name))
                conn = connect(db_path)
                try:
                    known = conn.execute(
                        "SELECT 1 FROM tracks WHERE path = ?", (path,)
                    ).fetchone()
                finally:
                    conn.close()
                if known:
                    continue
                try:
                    add_track(path, source=source, db_path=db_path)
                    added += 1
                except (OSError, FileNotFoundError):
                    continue
    return {"scanned": scanned, "added": added}


def history(chat_id: str, limit: int = 10, db_path: str = DB_PATH) -> list[dict]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT t.artist, t.title, t.source, t.url, t.path, t.size,
                   t.job_title, d.sent_at
            FROM deliveries d JOIN tracks t ON t.id = d.track_id
            WHERE d.chat_id = ?
            ORDER BY d.sent_at DESC LIMIT ?
            """,
            (str(chat_id), max(1, min(int(limit), 50))),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def stats(db_path: str = DB_PATH) -> dict:
    conn = connect(db_path)
    try:
        per_source = {
            r["source"] or "unknown": r["n"]
            for r in conn.execute(
                "SELECT source, COUNT(*) AS n FROM tracks GROUP BY source"
            ).fetchall()
        }
        total_deliveries = conn.execute(
            "SELECT COUNT(*) AS n FROM deliveries"
        ).fetchone()["n"]
    finally:
        conn.close()
    return {"tracks": sum(per_source.values()), "by_source": per_source, "deliveries": total_deliveries}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="music-library")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("--path", required=True)
    p_add.add_argument("--source", default="")
    p_add.add_argument("--url", default="")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--chat", default="")

    p_find = sub.add_parser("find")
    p_find.add_argument("query")
    p_find.add_argument("--source", default="")

    p_sent = sub.add_parser("sent")
    p_sent.add_argument("--path", required=True)
    p_sent.add_argument("--chat", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--root", default="/srv/music")

    p_hist = sub.add_parser("history")
    p_hist.add_argument("--chat", required=True)
    p_hist.add_argument("--limit", type=int, default=10)

    sub.add_parser("stats")
    args = parser.parse_args(argv[1:])

    if args.cmd == "add":
        track_id = add_track(
            args.path,
            source=args.source,
            url=args.url,
            job_title=args.title,
            chat_id=args.chat,
        )
        print(json.dumps({"ok": True, "track_id": track_id}))
        return 0
    if args.cmd == "find":
        found = find_track(args.query, source=args.source)
        if found:
            print(found)
            return 0
        return 1
    if args.cmd == "sent":
        track_id = add_track(args.path, chat_id=args.chat)
        print(json.dumps({"ok": True, "track_id": track_id}))
        return 0
    if args.cmd == "scan":
        print(json.dumps(scan_library(root=args.root)))
        return 0
    if args.cmd == "history":
        print(json.dumps(history(args.chat, limit=args.limit), ensure_ascii=False))
        return 0
    if args.cmd == "stats":
        print(json.dumps(stats(), ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    try:
        rc = main(sys.argv)
    except FileNotFoundError as exc:
        print(f"music-library: file not found: {exc}", file=sys.stderr)
        rc = 2
    except IsADirectoryError as exc:
        print(f"music-library: not a file: {exc}", file=sys.stderr)
        rc = 2
    except PermissionError as exc:
        print(f"music-library: permission denied: {exc}", file=sys.stderr)
        rc = 2
    except sqlite3.DatabaseError as exc:
        print(f"music-library: database error: {exc}", file=sys.stderr)
        rc = 3
    raise SystemExit(rc)
