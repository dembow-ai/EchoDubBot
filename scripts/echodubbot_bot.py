#!/usr/bin/env python3
import asyncio
import difflib
import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta

from telegram import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    MenuButtonCommands,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.error import BadRequest

import track_resolver
import streamrip_manager
import playlist_converter
import link_metadata
import music_library

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_IDS_RAW = os.getenv("ALLOWED_CHAT_IDS", "").strip()
ALLOWED_IDS = {x.strip() for x in ALLOWED_IDS_RAW.split(",") if x.strip()}
USER_MANAGER_IDS_RAW = os.getenv("USER_MANAGER_TELEGRAM_IDS", "").strip()
USER_MANAGER_IDS = {x.strip() for x in USER_MANAGER_IDS_RAW.split(",") if x.strip()}
INCO_API_KEY = os.getenv("INCO_API_KEY", "").strip()
INCO_BASE_URL = os.getenv("INCO_BASE_URL", "https://api.inco.ai/v1").rstrip("/")
INCO_INTENT_MODEL = os.getenv("INCO_INTENT_MODEL", "glm-5.3-flash").strip()
INCO_JUDGEMENT_MODEL = os.getenv(
    "INCO_JUDGEMENT_MODEL", "glm-5.3-flash"
).strip()
FIREWORKS_API_KEY = os.getenv("FIREWORKS_API_KEY", "").strip()
FIREWORKS_BASE_URL = os.getenv(
    "FIREWORKS_BASE_URL", "https://api.fireworks.ai/inference/v1"
).rstrip("/")
FIREWORKS_INTENT_MODEL = os.getenv(
    "FIREWORKS_INTENT_MODEL", "accounts/fireworks/models/deepseek-v3p1"
).strip()
INTENT_CLASSIFIER_TIMEOUT_SEC = float(
    os.getenv("INTENT_CLASSIFIER_TIMEOUT_SEC", "8.0")
)

URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
SEEN_FILE = "/root/bots/echodubbot/seen_ids.txt"
CONVERT_STATE_FILE = "/root/bots/echodubbot/music_convert_aiff.state"
PREVIEW_STATE_FILE = "/root/bots/echodubbot/send_download_preview.state"
DELETE_FLAC_STATE_FILE = "/root/bots/echodubbot/delete_flac_after_aiff.state"
DEVTOOLS_STATE_FILE = "/root/bots/echodubbot/echodub_devtools.state"
LOSSY_320_STATE_FILE = "/root/bots/echodubbot/allow_lossy_320.state"
SPEK_STATE_FILE = "/root/bots/echodubbot/spek_prefs.json"
SPEK_PALETTES = ("audacity", "magma", "viridis", "inferno", "grayscale")
SPEK_SIZE_PRESETS: dict[str, tuple[int, int]] = {
    "tg": (1200, 600),
    "hi": (1600, 800),
}
ADMIN_AUDIT_FILE = "/root/bots/echodubbot/admin_actions_audit.jsonl"
DYNAMIC_ALLOWED_IDS_FILE = "/root/bots/echodubbot/dynamic_allowed_ids.txt"
INVITE_REDEEM_BLOCKLIST_FILE = "/root/bots/echodubbot/invite_redeem_blocklist.txt"
QUOTA_DAILY_STARTS_FILE = "/root/bots/echodubbot/quota_daily_starts.json"
INVITES_STATE_FILE = "/root/bots/echodubbot/invite_tokens.json"
INVITE_TOKEN_BYTES = 18
INVITE_DEFAULT_MAX_USES = max(1, int(os.getenv("ECHO_DUB_INVITE_DEFAULT_MAX_USES", "1") or "1"))
INVITE_DEFAULT_EXPIRE_HOURS = int(os.getenv("ECHO_DUB_INVITE_DEFAULT_EXPIRE_HOURS", "0") or "0")
INVITE_MAX_USES_CAP = max(1, int(os.getenv("ECHO_DUB_INVITE_MAX_USES_CAP", "500") or "500"))
INVITE_MAX_ACTIVE = max(1, int(os.getenv("ECHO_DUB_INVITE_MAX_ACTIVE", "50") or "50"))
ACCESS_DOC_FILE = os.getenv(
    "ECHO_DUB_ACCESS_DOC_PATH",
    "/root/bots/echodubbot/ACCESS_AND_INVITES.txt",
).strip()
BOT_ENV_FILE = os.getenv("ECHO_DUB_DOTENV_PATH", "/root/bots/echodubbot/.env").strip()
SEARCH_PAGE_SIZE = 5
DL_MEDIA_DIR = os.getenv(
    "ECHO_DUB_MEDIA_MANIFEST_DIR", "/root/bots/echodubbot/dl_media"
).strip()
DL_MEDIA_CALLBACK_RE = re.compile(r"^dlm:([0-9a-f]{12}):([ms])$")
PLAYLIST_STATE_DIR = os.getenv(
    "ECHO_DUB_PLAYLIST_STATE_DIR", "/root/bots/echodubbot/playlist_sessions"
).strip()
PLAYLIST_CALLBACK_RE = re.compile(r"^pl:(dl|mk):([0-9a-f]{12})$")
PLAYLIST_CHOICE_RE = re.compile(r"^plc:([0-9a-f]{12}):(\d+):(\d+)$")
DEEZER_LOSSLESS_READY = os.getenv(
    "ECHO_DUB_DEEZER_LOSSLESS", "0"
).strip().lower() in {"1", "true", "yes", "on"}
DEEZER_URL_RE = re.compile(r"deezer\.com/(?:[a-z]{2}/)?track/\d+", re.I)
CROC_OFFER_DIR = os.getenv(
    "ECHO_DUB_CROC_OFFER_DIR", "/root/bots/echodubbot/croc_offers"
).strip()
CROC_CALLBACK_RE = re.compile(r"^croc:(s|n):([0-9a-f]{12})$")
CROC_BIN = os.getenv("ECHO_DUB_CROC_BIN", "/usr/local/bin/croc").strip()
CROC_LOG_DIR = os.getenv("ECHO_DUB_CROC_LOG_DIR", "/srv/music/logs").strip()
CROC_TMP_DIR = os.getenv("ECHO_DUB_CROC_TMP_DIR", "/srv/music/croc_tmp").strip()
MUSIC_TAG_FIX_BIN = "/usr/local/bin/music-tag-fix"
CROC_UPLOAD_TIMEOUT_SEC = int(os.getenv("ECHO_DUB_CROC_UPLOAD_TIMEOUT", "3600"))
TELEGRAM_DELIVERY_TIMEOUT_SEC = int(os.getenv("ECHO_DUB_TELEGRAM_DELIVERY_TIMEOUT", "7200"))
TELEGRAM_MAX_DOC_BYTES = 49 * 1024 * 1024
CROC_WORKER_URL = os.getenv("ECHO_DUB_CROC_WORKER_URL", "").strip().rstrip("/")
CROC_WORKER_SECRET = os.getenv("ECHO_DUB_CROC_WORKER_SECRET", "").strip()
CROC_WORKER_TIMEOUT_SEC = int(os.getenv("ECHO_DUB_CROC_WORKER_TIMEOUT", "1800"))
CROC_WORKER_FALLBACK = os.getenv("ECHO_DUB_CROC_WORKER_FALLBACK", "1") == "1"
PLAYLIST_DELIVERY_DIR = os.getenv(
    "ECHO_DUB_PLAYLIST_DELIVERY_DIR", "/root/bots/echodubbot/playlist_deliveries"
).strip()
PLAYLIST_DELIVERY_RE = re.compile(r"^pld:(z|t):([0-9a-f]{12})$")
MAX_CONCURRENT_DOWNLOADS_PER_USER = int(
    os.getenv("ECHO_DUB_MAX_CONCURRENT_PER_USER", "0") or "0"
)
MAX_QUEUE_STARTS_PER_USER_PER_DAY = int(
    os.getenv("ECHO_DUB_MAX_STARTS_PER_USER_PER_DAY", "0") or "0"
)
# Parallel Orpheus /dl path (FLAC). Set ECHO_DUB_ORPHEUS_DL=0 to disable.
ORPHEUS_DL_ENABLED = os.getenv("ECHO_DUB_ORPHEUS_DL", "1").strip() not in (
    "0",
    "false",
    "False",
    "no",
    "NO",
)
ORPHEUS_URL_RE = re.compile(
    r"(?:tidal\.com|deezer\.com|spotify\.com|open\.spotify\.com|qobuz\.com)",
    re.IGNORECASE,
)
SPOTIFY_URL_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z-]+/)?(?:track|album|playlist)/",
    re.IGNORECASE,
)
SEARCH_SESSION_TTL_SEC = 20 * 60
# Orpheus /dl text-search candidate picker (opaque tokens; Telegram callback_data ≤64 bytes).
ORPHEUS_PICK_TTL_SEC = 20 * 60
ORPHEUS_CANDIDATE_BUTTON_MAX = 8
ORPHEUS_CANDIDATE_PER_SERVICE = 4
_ORPHEUS_PICK_BY_TOKEN: dict[str, dict] = {}

# Default Telegram ⋮ menu for members (compact).
BOT_COMMANDS_USER: list[tuple[str, str]] = [
    ("start", "Home"),
    ("dl", "Download FLAC"),
    ("login", "Connect Qobuz/Tidal/Deezer"),
    ("history", "Recent downloads & re-send"),
    ("queue", "Download queue"),
    ("settings", "Preview & options"),
    ("status", "Access & session"),
    ("id", "Chat / user id"),
    ("help", "Quick help"),
]

# Extra ⋮ menu items for access managers (still invite-first).
BOT_COMMANDS_MANAGER: list[tuple[str, str]] = [
    ("admin", "Admin · invites"),
    ("invite", "Create invite"),
    ("invites", "List invites"),
    ("inviterevoke", "Revoke invite"),
    ("inviteallow", "Unblock invite redeem"),
    ("disapprove", "Remove access"),
    ("selftest", "Run health check"),
    ("restart", "Restart bot"),
]

# Rare operator tools - menu only when DevTools is ON in /settings.
BOT_COMMANDS_OPERATOR: list[tuple[str, str]] = [
    ("envdisapprove", "Remove .env allow-list id"),
    ("accesshelp", "Access model details"),
    ("accessdoc", "Download access doc"),
    ("clearqueue", "Clear active queue"),
    ("cleanup", "Cleanup logs/temp"),
    ("purge", "Purge queue history"),
    ("delete", "Delete under /srv/music"),
    ("stop", "Stop workers + restart"),
    ("refreshui", "Refresh menu & keyboard"),
    ("search", "Qobuz search (legacy)"),
    ("convert", "AIFF on/off (text)"),
    ("preview", "Preview on/off (text)"),
    ("deleteflac", "Delete FLAC after AIFF"),
]

BOT_COMMANDS: list[tuple[str, str]] = (
    BOT_COMMANDS_USER + BOT_COMMANDS_MANAGER + BOT_COMMANDS_OPERATOR
)
KNOWN_COMMANDS = [name for name, _ in BOT_COMMANDS] + ["revoke", "deauthorize", "user"]

HELP_TEXT_VERBOSE = (
    "EchoDubBot ready. Primary path: /dl <url> or /dl \"Artist - Title\" for Orpheus FLAC "
    "(URL: Tidal/Deezer/Spotify/Qobuz; text: auto-queue on 100% match, else tap a candidate).\n\n"
    "Commands (also in the Telegram ⋮ menu when DevTools is ON):\n"
    "/start - home\n"
    "/dl - Orpheus FLAC download (URL or Artist - Title)\n"
    "/status - your ids, access, and session\n"
    "/settings - preview + DevTools; AIFF/delete-FLAC only when DevTools is ON "
    "(legacy music-fetch; /dl Orpheus ignores them)\n"
    "/convert - FLAC→AIFF on/off for legacy music-fetch (or /convert on | off)\n"
    "/preview - Telegram preview on/off (or /preview on | off)\n"
    "/deleteflac - delete FLAC after AIFF on/off for legacy music-fetch "
    "(or /deleteflac on | off)\n"
    "/search - legacy Qobuz search (DevTools; prefer /dl text search)\n"
    "/queue - show active/recent jobs\n"
    "/clearqueue - stop workers and clear active queue entries (managers)\n"
    "/cleanup - cleanup old logs/temp markers (managers)\n"
    "/purge - purge queue event history (managers)\n"
    "/delete - delete a path under /srv/music (managers)\n"
    "/selftest - run bot health checks (managers)\n"
    "/restart - restart the bot (managers)\n"
    "/stop - stop workers and restart bot (managers)\n"
    "/id or /user - your chat/user id\n"
    "/admin - invite & access control panel (managers)\n"
    "/invite - create a deep link; anyone who opens t.me/…?start=… in private chat is "
    "added to the bot-managed allow-list (optional: max uses, expiry like 7d or 48h; "
    "optional trailing `for <user_id>` limits the link to that account and clears their "
    "post-/revoke invite block)\n"
    "/inviteallow - clear post-/revoke block so someone can use shared /invite links again\n"
    "/invites - list active invites\n"
    "/inviterevoke - revoke one unused invite by token prefix (>= 8 hex chars from the URL)\n"
    "/disapprove - remove a user/chat id from the bot-managed list (inline confirm; same as /revoke, /deauthorize)\n"
    "/envdisapprove - remove an id from ALLOWED_CHAT_IDS in the bot .env (inline confirm; restarts bot)\n"
    "/accesshelp - access model, invites, USER_MANAGER_TELEGRAM_IDS, .env-only ids\n"
    "/accessdoc - send ACCESS_AND_INVITES.txt as a file (operators only)\n"
    "/help - this message\n\n"
    "If the / command list is empty or stale: send /refreshui, or fully quit and reopen "
    "Telegram (the app caches bot menus for a few minutes). In groups, use "
    "/command@YourBotName if the bot does not see plain /commands.\n\n"
    "Use /settings for Telegram preview and DevTools. AIFF / delete-FLAC apply only to the "
    "legacy music-fetch path (not /dl). Turn DevTools OFF for the compact "
    "member menu and short /help text."
)


def build_dl_howto_text() -> str:
    """Member-facing how-to for /dl (primary download path)."""
    return (
        "📥 /dl <url>  or  /dl \"Artist - Title\"\n"
        "Albums: /dl \"Artist - Album\" album\n"
        "Paste any music link (Spotify, Bandcamp, Apple, YouTube):\n"
        "it resolves to Qobuz/Tidal/Deezer and returns lossless.\n"
        "Lossless only by default — 320 kbps is opt-in via /settings.\n"
        "Exact search match queues itself; else tap a button.\n"
        "/queue · /settings · /refreshui"
    )


def build_compact_help_text(*, can_manage: bool = False) -> str:
    """Short overview when DevTools is OFF (see /settings)."""
    lines = [
        "/dl - download FLAC (URL or \"Artist - Title\")",
        "/login - connect Qobuz / Tidal / Deezer (-q -t -d)",
        "/history - recent downloads, tap to re-send",
        "/queue · /settings · /start",
    ]
    if can_manage:
        lines.append("/admin · /invite - manage access")
    else:
        lines.append("Need access? Ask a manager for an invite.")
    lines.append("Stale menu? /refreshui")
    return "\n".join(lines)


def build_welcome_text(*, can_manage: bool = False) -> str:
    if read_devtools_pref():
        return HELP_TEXT_VERBOSE
    return build_compact_help_text(can_manage=can_manage)


def build_help_reply_text(*, can_manage: bool = False) -> str:
    return build_welcome_text(can_manage=can_manage)


def build_public_start_text() -> str:
    return (
        "EchoDubBot - invite only.\n"
        "Have a link? Open it and tap Start.\n"
        "Need access? Request access below."
    )


def build_public_start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("I have an invite", callback_data="home:invite"),
                InlineKeyboardButton("Request access", callback_data="home:request_access"),
            ],
            [
                InlineKeyboardButton("How it works", callback_data="home:help_public"),
                InlineKeyboardButton("Show my ID", callback_data="home:show_id"),
            ],
        ]
    )


def build_home_nav_row() -> list[InlineKeyboardButton]:
    """Consistent back-to-home control on nested screens."""
    return [InlineKeyboardButton("🏠 Home", callback_data="home:home")]


def build_member_home_text(*, can_manage: bool) -> str:
    admin = " · Admin for invites" if can_manage else ""
    return f"/dl <url> or /dl \"Artist - Title\"{admin}"


def build_member_home_keyboard(*, can_manage: bool) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("📥 How to DL", callback_data="home:dl_help"),
            InlineKeyboardButton("📦 Queue", callback_data="home:queue"),
        ],
        [
            InlineKeyboardButton("⚙️ Settings", callback_data="home:settings"),
            InlineKeyboardButton("👤 Status", callback_data="home:status"),
        ],
    ]
    if can_manage:
        rows.append(
            [
                InlineKeyboardButton("🛠 Admin", callback_data="home:admin"),
                InlineKeyboardButton("❓ Help", callback_data="home:help_member"),
            ]
        )
    else:
        rows.append([InlineKeyboardButton("❓ Help", callback_data="home:help_member")])
    return InlineKeyboardMarkup(rows)


def build_dl_howto_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📦 Queue", callback_data="home:queue"),
                InlineKeyboardButton("🏠 Home", callback_data="home:home"),
            ]
        ]
    )


def build_after_queue_keyboard() -> InlineKeyboardMarkup:
    """Shown right after a successful /dl queue."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📦 Queue", callback_data="home:queue"),
                InlineKeyboardButton("🏠 Home", callback_data="home:home"),
            ]
        ]
    )


def build_admin_panel_text() -> str:
    return "🛠 Admin - invites & access (Telegram users, not streaming logins)"


def build_admin_panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("➕ Create invite", callback_data="admin:create_invite"),
                InlineKeyboardButton("📋 Active invites", callback_data="admin:list_invites"),
            ],
            [
                InlineKeyboardButton("🚫 Remove access", callback_data="admin:remove_access"),
                InlineKeyboardButton("📖 Access model", callback_data="admin:access_model"),
            ],
            [
                InlineKeyboardButton("🧪 Health check", callback_data="admin:selftest"),
                InlineKeyboardButton("🧾 Audit", callback_data="admin:audit_summary"),
            ],
            [
                InlineKeyboardButton("🧹 Clear queue", callback_data="admin:clearqueue"),
                InlineKeyboardButton("🛑 Stop workers", callback_data="admin:stop"),
            ],
            build_home_nav_row(),
        ]
    )


def build_request_access_text(update: Update) -> str:
    chat_id = update.effective_chat.id if update.effective_chat else "unknown"
    user_id = update.effective_user.id if update.effective_user else "unknown"
    return (
        f"Send your admin:\n"
        f"chat_id={chat_id}\n"
        f"user_id={user_id}"
    )

ACCESS_HELP_TEXT = (
    "🔐 **Access (invite-first)**\n\n"
    "**Who can use the bot**\n"
    "• Put your own (and any bootstrap) ids in `ALLOWED_CHAT_IDS` in `/root/bots/echodubbot/.env`.\n"
    "• Everyone else is added automatically when they open an **`/invite`** deep link in a "
    "**private** chat with the bot (`t.me/YourBot?start=…`). Their **user id** is appended to "
    f"`{os.path.basename(DYNAMIC_ALLOWED_IDS_FILE)}` (merged with `.env`).\n"
    "• If `ALLOWED_CHAT_IDS` is **empty**, anyone can use the bot - not recommended on a public bot.\n\n"
    "**Invite management**\n"
    "• `/invite` creates a link; optional **`for <telegram_user_id>`** at the end makes a "
    "personal link (only that account can redeem; also clears their invite block if any). "
    "`/inviteallow <id>` clears the block without creating a link.\n"
    "• `/invites` lists active tokens; `/inviterevoke` cancels a token by prefix (from the URL).\n"
    "• Pending invite definitions live in `invite_tokens.json` next to the bot.\n"
    "• Options: `ECHO_DUB_INVITE_DEFAULT_MAX_USES`, `ECHO_DUB_INVITE_DEFAULT_EXPIRE_HOURS`, "
    "`ECHO_DUB_INVITE_MAX_ACTIVE`, `ECHO_DUB_INVITE_MAX_USES_CAP`.\n\n"
    "**Removing someone’s access**\n"
    "• `/disapprove`, `/revoke`, or `/deauthorize` removes an id from the bot-managed file only "
    "(inline confirm). If they are no longer allowed after that, they are also **blocked from "
    "re-using generic /invite links** until `/inviteallow` or a personal `/invite … for <id>`.\n"
    "• `/envdisapprove` removes an id from **`ALLOWED_CHAT_IDS`** in the server `.env` (managers only; "
    "inline confirm; schedules **systemd restart** so the process reloads env). That path also "
    "adds the same **invite-redeem block** for that user id.\n"
    "• If an id exists **only** in `.env`, edit `ALLOWED_CHAT_IDS` on the server and restart the bot.\n\n"
    "**Who can /invite, /inviteallow, /invites, /inviterevoke, /disapprove, /envdisapprove**\n"
    "• If `USER_MANAGER_TELEGRAM_IDS` is set (comma-separated **user** ids), only those users.\n"
    "• If unset and `ALLOWED_CHAT_IDS` is non-empty, any currently allowed user may do it.\n\n"
    "**Download quotas (optional)**\n"
    "• `ECHO_DUB_MAX_CONCURRENT_PER_USER` - max active jobs attributed to your Telegram "
    "user id (0 = off). Needs queue events with `telegram_user_id` / `telegram_chat_id` etc.\n"
    "• `ECHO_DUB_MAX_STARTS_PER_USER_PER_DAY` - max successful queue starts per UTC day (0 = off).\n\n"
    "**Operator reference file**\n"
    "• `/accessdoc` sends `ACCESS_AND_INVITES.txt` from the server as a Telegram document "
    "(same gate as `/invite`: managers only). Path: `ECHO_DUB_ACCESS_DOC_PATH` or default "
    "`/root/bots/echodubbot/ACCESS_AND_INVITES.txt`.\n\n"
    "Use `/id` or `/status` in any chat to see ids and access for setup."
)

INTENT_SYSTEM_PROMPT = (
    "You are an intent classifier for a Telegram music download bot.\n"
    "Classify the user's message into exactly one intent and return strict JSON.\n"
    "Intents:\n"
    "- queue_status: user asks about download/job queue progress (active downloads, what's running).\n"
    "- account_status: user asks for their Telegram id, whether they are allowed, access, "
    "authentication, or a /status-style summary (not the download queue).\n"
    "- settings: user asks for bot settings/toggles.\n"
    "- search_help: user asks how to search.\n"
    "- clear_queue: user asks to clear queue.\n"
    "- stop_workers: user asks to stop workers/restart.\n"
    "- help: user asks for help/commands.\n"
    "- search_query: user gives a song/artist/album query.\n"
    "- unknown: anything else.\n"
    "For search_query include normalized_query as concise searchable text. "
    "When a link is present, use recognizable artist/title information from the link "
    "or surrounding text; never invent a track, catalog ID, or download URL."
)

INTENT_SCHEMA = {
    "name": "echodub_intent",
    "schema": {
        "type": "object",
        "properties": {
            "intent": {
                "type": "string",
                "enum": [
                    "queue_status",
                    "account_status",
                    "settings",
                    "search_help",
                    "clear_queue",
                    "stop_workers",
                    "help",
                    "search_query",
                    "unknown",
                ],
            },
            "normalized_query": {"type": "string"},
            "confidence": {"type": "number"},
        },
        "required": ["intent", "normalized_query", "confidence"],
        "additionalProperties": False,
    },
}

ENTITY_SYSTEM_PROMPT = (
    "You extract music release information for a Telegram download bot.\n"
    "The user pasted a link the bot could not parse with its keyless extractors "
    "(Bandcamp, Apple Music, YouTube, an arbitrary page). Identify the release "
    "it refers to and return strict JSON: artist, title, kind.\n"
    "kind is \"track\" for a single song and \"album\" for a full release.\n"
    "Use only information actually present in the message or page text; never "
    "invent a release. If you cannot identify one, return empty strings."
)

ENTITY_SCHEMA = {
    "name": "echodub_music_entity",
    "schema": {
        "type": "object",
        "properties": {
            "artist": {"type": "string"},
            "title": {"type": "string"},
            "kind": {"type": "string", "enum": ["track", "album"]},
        },
        "required": ["artist", "title", "kind"],
        "additionalProperties": False,
    },
}


def extract_url_and_title(text: str):
    if not text:
        return "", ""
    m = URL_RE.search(text)
    if not m:
        return "", text.strip()
    url = m.group(0).strip()
    title = text.replace(url, "").strip(" \t\n\r-:|")
    return url, title


# Featuring / credited-guest noise stripped before 100% title compare.
_FEAT_CLAUSE_RE = re.compile(
    r"""
    (?:
      \s*[\(\[\{]\s*(?:feat(?:uring)?|ft)\.?\s+[^)\]\}]*[\)\]\}]
      |
      \s+(?:feat(?:uring)?|ft)\.?\s+.+$
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
_ALBUM_KIND_HINT_RE = re.compile(
    r"(?:^|[\s\-–—(/\[{])(?:ep|lp|album)(?:$|[\s)\]}/.\-–—])",
    re.IGNORECASE,
)
_TRAILING_RELEASE_KIND_RE = re.compile(
    r"[\s\-–—(/\[{]*(?:ep|lp|album)[)\]}/.\s\-–—]*$",
    re.IGNORECASE,
)


def strip_wrapping_quotes(text: str) -> str:
    s = (text or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {'"', "'", "“", "”", "‘", "’"}:
        return s[1:-1].strip()
    return s


def normalize_match_text(value: str) -> str:
    """Casefold + strip punctuation/feat noise for exact artist/title compares."""
    s = (value or "").casefold()
    s = _FEAT_CLAUSE_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def compact_match_text(value: str) -> str:
    """Like normalize_match_text but punctuation is deleted, not spaced.

    Catches stylings where one side omits the punctuation entirely, e.g.
    catalog artist "J:Kenzo" vs query "JKenzo", or "L.S.D." vs "LSD".
    """
    s = (value or "").casefold()
    s = _FEAT_CLAUSE_RE.sub(" ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def split_artist_title_query(query: str) -> tuple[str, str]:
    q = strip_wrapping_quotes(query)
    if " - " in q:
        artist, title = q.split(" - ", 1)
        return artist.strip(), title.strip()
    # Fallback: first hyphen only when both sides non-empty.
    if "-" in q:
        artist, title = q.split("-", 1)
        artist, title = artist.strip(), title.strip()
        if artist and title:
            return artist, title
    return "", q.strip()


def parse_dl_text_query(raw: str) -> tuple[str, str, str]:
    """
    Parse /dl text queries into (kind, artist, title).
    kind is track|album. Defaults to track unless album/ep/lp flags or keywords.
    """
    text = strip_wrapping_quotes(raw)
    kind = "track"
    # Optional flags anywhere: --album / --ep / --lp / album|ep|lp as whole first token.
    flag_re = re.compile(
        r"(?:^|\s)(?:--?(?:album|ep|lp)|(?<![\w-])(?:album|ep|lp)(?![\w-]))(?=\s|$)",
        re.IGNORECASE,
    )
    if flag_re.search(text):
        kind = "album"
        text = flag_re.sub(" ", text)
        text = re.sub(r"\s+", " ", text).strip()
        text = strip_wrapping_quotes(text)

    artist, title = split_artist_title_query(text)
    if title and _ALBUM_KIND_HINT_RE.search(f" {title} "):
        kind = "album"
        title = _TRAILING_RELEASE_KIND_RE.sub("", title).strip(" -–—/()[]{}")
        title = re.sub(r"\s+", " ", title).strip()
    return kind, artist, title


def artist_exact_match(query_artist: str, candidate_artists: list[str] | None, primary: str) -> bool:
    qa = normalize_match_text(query_artist)
    qa_compact = compact_match_text(query_artist)
    if not qa:
        return False
    pool = [normalize_match_text(a) for a in (candidate_artists or []) if a]
    if primary:
        pool.append(normalize_match_text(primary))
    pool = [p for p in pool if p]
    if qa in pool:
        return True
    if qa_compact:
        compact_pool = [compact_match_text(a) for a in (candidate_artists or []) if a]
        if primary:
            compact_pool.append(compact_match_text(primary))
        return qa_compact in [c for c in compact_pool if c]
    return False


def title_exact_match(query_title: str, candidate_title: str) -> bool:
    qt = normalize_match_text(query_title)
    ct = normalize_match_text(candidate_title)
    if bool(qt) and qt == ct:
        return True
    qt_compact = compact_match_text(query_title)
    ct_compact = compact_match_text(candidate_title)
    return bool(qt_compact) and qt_compact == ct_compact


def is_100_percent_catalog_match(
    *,
    query_artist: str,
    query_title: str,
    candidate: dict,
) -> bool:
    artists = candidate.get("artists") or []
    if not isinstance(artists, list):
        artists = []
    primary = (candidate.get("artist") or "").strip()
    title = (candidate.get("title") or "").strip()
    return artist_exact_match(query_artist, [str(a) for a in artists], primary) and title_exact_match(
        query_title, title
    )


def pick_orpheus_dl_match(
    payload: dict,
    *,
    query_artist: str,
    query_title: str,
) -> tuple[dict | None, list[dict], list[dict], list[dict]]:
    """
    Check Tidal, Qobuz and Deezer; prefer Tidal, then Qobuz, then Deezer on
    multi-source 100% matches. Returns (winner, tidal_rows, qobuz_rows, deezer_rows).
    """
    services = payload.get("services") or {}
    tidal_rows = list(services.get("tidal") or [])
    qobuz_rows = list(services.get("qobuz") or [])
    deezer_rows = (
        list(services.get("deezer") or []) if deezer_lossless_ready() else []
    )
    tidal_hits = [
        row
        for row in tidal_rows
        if is_100_percent_catalog_match(
            query_artist=query_artist, query_title=query_title, candidate=row
        )
    ]
    qobuz_hits = [
        row
        for row in qobuz_rows
        if is_100_percent_catalog_match(
            query_artist=query_artist, query_title=query_title, candidate=row
        )
    ]
    deezer_hits = [
        row
        for row in deezer_rows
        if is_100_percent_catalog_match(
            query_artist=query_artist, query_title=query_title, candidate=row
        )
    ]
    winner = next(
        (
            hit
            for hit in tidal_hits + qobuz_hits + deezer_hits
            if streamrip_manager.ready_for_url(hit.get("url") or "")
        ),
        tidal_hits[0]
        if tidal_hits
        else (
            qobuz_hits[0]
            if qobuz_hits
            else (deezer_hits[0] if deezer_hits else None)
        ),
    )
    return winner, tidal_rows, qobuz_rows, deezer_rows

def verified_resolver_query(
    resolution: dict | None, artist: str, title: str
) -> tuple[str, str]:
    """Use independently verified metadata to match the downloadable catalog row."""
    if not isinstance(resolution, dict) or resolution.get("status") != "ok":
        return artist, title
    verified_artist = str(resolution.get("artist") or "").strip()
    verified_title = str(resolution.get("title") or "").strip()
    if not verified_artist or not verified_title:
        return artist, title
    return verified_artist, verified_title


def candidate_artist_title(row: dict) -> tuple[str, str]:
    arts = ", ".join(
        str(a)
        for a in (
            row.get("artists")
            or ([row.get("artist")] if row.get("artist") else [])
            or []
        )
        if a
    ).strip()
    title = (row.get("title") or "").strip()
    return arts or "Unknown", title or "Unknown"


def flatten_orpheus_candidates(
    tidal_rows: list[dict],
    deezer_rows: list[dict],
    *,
    qobuz_rows: list[dict] | None = None,
    max_total: int = ORPHEUS_CANDIDATE_BUTTON_MAX,
    max_per_service: int = ORPHEUS_CANDIDATE_PER_SERVICE,
) -> list[dict]:
    """Build a flat candidate list for buttons (Tidal, Qobuz, then Deezer), URLs required."""
    if not deezer_lossless_ready():
        deezer_rows = []
    out: list[dict] = []
    for service, rows in (
        ("tidal", tidal_rows),
        ("qobuz", qobuz_rows or []),
        ("deezer", deezer_rows),
    ):
        taken = 0
        for row in rows or []:
            url = (row.get("url") or "").strip()
            if not url:
                continue
            item = dict(row)
            item["service"] = (item.get("service") or service).strip().lower() or service
            item["url"] = url
            out.append(item)
            taken += 1
            if taken >= max_per_service or len(out) >= max_total:
                break
        if len(out) >= max_total:
            break
    return out


def prune_orpheus_pick_tokens(now: int | None = None) -> None:
    now_ts = int(now if now is not None else time.time())
    expired = [
        token
        for token, payload in _ORPHEUS_PICK_BY_TOKEN.items()
        if now_ts - int(payload.get("ts") or 0) > ORPHEUS_PICK_TTL_SEC
    ]
    for token in expired:
        _ORPHEUS_PICK_BY_TOKEN.pop(token, None)


def register_orpheus_candidate_picks(
    chat_id: str | int,
    rows: list[dict],
) -> list[tuple[str, dict]]:
    """
    Map short opaque tokens -> {url, title, service, chat_id}.
    callback_data stays well under Telegram's 64-byte limit.
    """
    prune_orpheus_pick_tokens()
    registered: list[tuple[str, dict]] = []
    chat_key = str(chat_id)
    for row in rows:
        url = (row.get("url") or "").strip()
        if not url:
            continue
        arts, title = candidate_artist_title(row)
        display = f"{arts} - {title}".strip(" -")
        token = secrets.token_urlsafe(8)
        _ORPHEUS_PICK_BY_TOKEN[token] = {
            "url": url,
            "title": display,
            "service": (row.get("service") or "").strip().lower(),
            "chat_id": chat_key,
            "ts": int(time.time()),
        }
        registered.append((token, row))
    return registered


def orpheus_candidate_button_label(index: int, row: dict, *, max_len: int = 64) -> str:
    arts, title = candidate_artist_title(row)
    svc = (row.get("service") or "?").strip().lower() or "?"
    suffix = f" · {svc}"
    prefix = f"{index}. "
    # Keep service suffix when truncating so buttons stay identifiable.
    room = max_len - len(prefix) - len(suffix)
    if room < 8:
        return (prefix + svc)[:max_len]
    mid = f"{arts} – {title}"
    if len(mid) > room:
        mid = mid[: room - 1] + "…"
    return f"{prefix}{mid}{suffix}"


def build_orpheus_candidates_keyboard(
    token_rows: list[tuple[str, dict]],
) -> InlineKeyboardMarkup | None:
    if not token_rows:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for i, (token, row) in enumerate(token_rows, start=1):
        cb = f"od:pick:{token}"
        if len(cb.encode("utf-8")) > 64:
            continue
        rows.append(
            [
                InlineKeyboardButton(
                    orpheus_candidate_button_label(i, row),
                    callback_data=cb,
                )
            ]
        )
    return InlineKeyboardMarkup(rows) if rows else None


def format_orpheus_candidates_reply(
    *,
    kind: str,
    artist: str,
    title: str,
    tidal_rows: list[dict],
    qobuz_rows: list[dict] | None = None,
    deezer_rows: list[dict],
    errors: dict | None = None,
    max_per_service: int = ORPHEUS_CANDIDATE_PER_SERVICE,
    with_buttons: bool = False,
) -> str:
    label = f"{artist} - {title}" if artist else title
    if with_buttons:
        return (
            f"No exact match for “{label}” - tap a result:"
        )
    lines = [
        f"No exact {kind} match for “{label}”",
        "Copy a URL, then /dl <url>.",
        "",
    ]
    for service, rows in (
        ("Tidal", tidal_rows),
        ("Qobuz", qobuz_rows or []),
        ("Deezer", deezer_rows),
    ):
        lines.append(f"{service}:")
        shown = rows[:max_per_service]
        if not shown:
            err = (errors or {}).get(service.lower(), "")
            lines.append(f"  (no results{': ' + err if err else ''})")
        else:
            for i, row in enumerate(shown, start=1):
                arts, track = candidate_artist_title(row)
                year = row.get("year") or ""
                year_bit = f" ({year})" if year else ""
                lines.append(f"  {i}. {arts} - {track}{year_bit}")
                url = row.get("url") or ""
                if url:
                    lines.append(f"     {url}")
        lines.append("")
    return "\n".join(lines).rstrip()


def track_count_from_search_pick(pick: dict) -> int | None:
    """Album/track count from qobuz-search-json (track_count); None if unknown."""
    raw = pick.get("track_count")
    if raw is not None:
        try:
            n = int(raw)
            return n if n > 0 else None
        except (TypeError, ValueError):
            pass
    kind = (pick.get("kind") or "track").strip().lower()
    if kind == "track":
        return 1
    return None


def normalize_tgid(raw: str) -> str | None:
    s = raw.strip()
    if not re.fullmatch(r"-?\d+", s):
        return None
    try:
        v = int(s)
    except ValueError:
        return None
    if v == 0:
        return None
    return str(v)


def read_dynamic_allowed_ids() -> set[str]:
    """Extra chat/user ids (e.g. from invite links); merged with ALLOWED_CHAT_IDS from .env."""
    if not os.path.isfile(DYNAMIC_ALLOWED_IDS_FILE):
        return set()
    out: set[str] = set()
    try:
        with open(DYNAMIC_ALLOWED_IDS_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                tid = normalize_tgid(line)
                if tid:
                    out.add(tid)
    except OSError:
        return set()
    return out


def write_dynamic_allowed_ids(ids: set[str]) -> None:
    normalized: set[str] = set()
    for x in ids:
        tid = normalize_tgid(x)
        if tid:
            normalized.add(tid)
    os.makedirs(os.path.dirname(DYNAMIC_ALLOWED_IDS_FILE), exist_ok=True)
    tmp = DYNAMIC_ALLOWED_IDS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(
            "\n".join(sorted(normalized, key=lambda s: (len(s), s)))
            + ("\n" if normalized else "")
        )
    os.replace(tmp, DYNAMIC_ALLOWED_IDS_FILE)


def read_invite_redeem_blocklist() -> set[str]:
    """Telegram user ids who may not redeem generic invite links after /disapprove."""
    if not os.path.isfile(INVITE_REDEEM_BLOCKLIST_FILE):
        return set()
    out: set[str] = set()
    try:
        with open(INVITE_REDEEM_BLOCKLIST_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                tid = normalize_tgid(line)
                if tid:
                    out.add(tid)
    except OSError:
        return set()
    return out


def write_invite_redeem_blocklist(ids: set[str]) -> None:
    normalized: set[str] = set()
    for x in ids:
        tid = normalize_tgid(x)
        if tid:
            normalized.add(tid)
    os.makedirs(os.path.dirname(INVITE_REDEEM_BLOCKLIST_FILE), exist_ok=True)
    tmp = INVITE_REDEEM_BLOCKLIST_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(
            "# User ids blocked from redeeming generic /invite links (after /disapprove).\n"
            "# Managers: /inviteallow <id> or /invite … for <id> to let someone join again.\n"
        )
        f.write(
            "\n".join(sorted(normalized, key=lambda s: (len(s), s)))
            + ("\n" if normalized else "")
        )
    os.replace(tmp, INVITE_REDEEM_BLOCKLIST_FILE)


def add_to_invite_redeem_blocklist(tid: str) -> None:
    t = normalize_tgid(tid)
    if not t:
        return
    s = read_invite_redeem_blocklist()
    s.add(t)
    write_invite_redeem_blocklist(s)


def remove_from_invite_redeem_blocklist(tid: str) -> None:
    t = normalize_tgid(tid)
    if not t:
        return
    s = read_invite_redeem_blocklist()
    s.discard(t)
    write_invite_redeem_blocklist(s)


def read_invites_state() -> dict:
    default: dict = {"invites": {}}
    if not os.path.isfile(INVITES_STATE_FILE):
        return dict(default)
    try:
        with open(INVITES_STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return dict(default)
        inv = raw.get("invites")
        if not isinstance(inv, dict):
            raw["invites"] = {}
        if prune_expired_invites(raw):
            write_invites_state(raw)
        return raw
    except (OSError, json.JSONDecodeError):
        return dict(default)


def write_invites_state(data: dict) -> None:
    os.makedirs(os.path.dirname(INVITES_STATE_FILE), exist_ok=True)
    tmp = INVITES_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=True, indent=2)
        f.write("\n")
    os.replace(tmp, INVITES_STATE_FILE)


def prune_expired_invites(data: dict) -> bool:
    inv = data.get("invites")
    if not isinstance(inv, dict):
        return False
    now = int(time.time())
    changed = False
    for key, rec in list(inv.items()):
        if not isinstance(rec, dict):
            inv.pop(key, None)
            changed = True
            continue
        ex = rec.get("expires_ts")
        if ex is None:
            continue
        try:
            if now > int(ex):
                inv.pop(key, None)
                changed = True
        except (TypeError, ValueError):
            continue
    return changed


def parse_invite_duration_hours(arg: str) -> int | None:
    s = (arg or "").strip().lower()
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s*h", s)
    if m:
        return max(1, int(m.group(1)))
    m = re.fullmatch(r"(\d+)\s*d", s)
    if m:
        return max(1, int(m.group(1)) * 24)
    return None


def create_invite_record(
    max_uses: int,
    expire_ts: int | None,
    creator_user_id: str,
    redeem_only_uid: str | None = None,
) -> tuple[str | None, str]:
    data = read_invites_state()
    inv = data.setdefault("invites", {})
    if not isinstance(inv, dict):
        inv = {}
        data["invites"] = inv
    if len(inv) >= INVITE_MAX_ACTIVE:
        return (
            None,
            f"Too many active invites ({INVITE_MAX_ACTIVE}). "
            "Revoke some with /inviterevoke before creating new ones.",
        )
    token = secrets.token_hex(INVITE_TOKEN_BYTES)
    rec: dict = {
        "max_uses": max_uses,
        "used": 0,
        "created_ts": int(time.time()),
        "expires_ts": expire_ts,
        "creator_user_id": creator_user_id,
    }
    if redeem_only_uid:
        rec["redeem_only_uid"] = redeem_only_uid
        remove_from_invite_redeem_blocklist(redeem_only_uid)
    inv[token] = rec
    write_invites_state(data)
    return token, ""


def redeem_invite_token(update: Update, token: str) -> str:
    """
    If token matches a live invite, add opener's user id to the dynamic allow-list.
    Returns a user-visible message, or "" if this does not look like an invite token.
    """
    raw = (token or "").strip().lower()
    need = INVITE_TOKEN_BYTES * 2
    if not re.fullmatch(rf"[0-9a-f]{{{need}}}", raw):
        return ""
    if not update.effective_chat or update.effective_chat.type != "private":
        return (
            "This invite only works in a private chat with the bot. "
            "Open the link from your phone or tap Start in a DM with the bot."
        )
    user = update.effective_user
    if not user:
        return "Could not read your Telegram user id. Try again from the Telegram app."
    uid = str(user.id)
    data = read_invites_state()
    inv = data.get("invites")
    if not isinstance(inv, dict):
        return "This invite link is invalid or has expired."
    rec = inv.get(raw)
    if not isinstance(rec, dict):
        return "This invite link is invalid or has already been used up."
    now = int(time.time())
    ex = rec.get("expires_ts")
    if ex is not None:
        try:
            if now > int(ex):
                inv.pop(raw, None)
                write_invites_state(data)
                return "This invite link has expired. Ask an admin for a new link."
        except (TypeError, ValueError):
            pass
    try:
        max_u = max(1, int(rec.get("max_uses") or 1))
    except (TypeError, ValueError):
        max_u = 1
    try:
        used = max(0, int(rec.get("used") or 0))
    except (TypeError, ValueError):
        used = 0
    if used >= max_u:
        return "This invite link has already reached its maximum number of uses."
    if uid in effective_allowed_ids():
        return "You already have access. Send /dl <url> or a music link, or /help."
    only_raw = rec.get("redeem_only_uid")
    only_s = (
        normalize_tgid(str(only_raw))
        if only_raw is not None and str(only_raw).strip()
        else None
    )
    if only_s and uid != only_s:
        return (
            "This invite link was issued for another Telegram account. "
            "Ask the person who sent it to generate a link for your user id."
        )
    if uid in read_invite_redeem_blocklist() and only_s != uid:
        return (
            "Your access was revoked. You cannot use a shared invite link again until a "
            "manager clears your block (/inviteallow) or sends you a personal link "
            "(`/invite … for <your user id>`)."
        )
    dyn = read_dynamic_allowed_ids()
    dyn.add(uid)
    write_dynamic_allowed_ids(dyn)
    used += 1
    if used >= max_u:
        inv.pop(raw, None)
    else:
        rec["used"] = used
        inv[raw] = rec
    write_invites_state(data)
    log_admin_action(update, "invite_redeem", "success", raw[:20])
    return "Access granted. Try /dl"


def revoke_invite_by_prefix(prefix: str) -> tuple[int, str]:
    """
    Returns (code, detail). code: 1 ok, 0 not found, -1 prefix too short, -2 ambiguous.
    """
    p = prefix.strip().lower()
    if len(p) < 8:
        return -1, "Prefix must be at least 8 hex characters."
    data = read_invites_state()
    inv = data.get("invites")
    if not isinstance(inv, dict):
        return 0, "No active invites."
    keys = [k for k in inv if isinstance(k, str) and k.startswith(p)]
    if not keys:
        return 0, "No invite matches that prefix."
    if len(keys) > 1:
        return -2, f"Ambiguous prefix ({len(keys)} matches). Paste more characters from the token."
    inv.pop(keys[0], None)
    write_invites_state(data)
    return 1, f"Revoked invite …{keys[0][-6:]}"


def effective_allowed_ids() -> set[str]:
    return set(ALLOWED_IDS) | read_dynamic_allowed_ids()


def is_allowed(update: Update) -> bool:
    if not ALLOWED_IDS:
        return True
    chat_id = str(update.effective_chat.id) if update.effective_chat else ""
    user_id = str(update.effective_user.id) if update.effective_user else ""
    merged = effective_allowed_ids()
    return chat_id in merged or user_id in merged


def can_manage_allowed_users(update: Update) -> bool:
    """
    Who may /invite, /invites, /inviterevoke, /disapprove, /envdisapprove (and related callbacks).

    If USER_MANAGER_TELEGRAM_IDS is set, only those Telegram *user* ids (not group ids).
    If unset and ALLOWED_CHAT_IDS is non-empty, any currently allowed user may manage.
    If ALLOWED_CHAT_IDS is empty (open bot), set USER_MANAGER_TELEGRAM_IDS or use .env only.
    """
    uid = str(update.effective_user.id) if update.effective_user else ""
    if USER_MANAGER_IDS:
        return uid in USER_MANAGER_IDS
    if not ALLOWED_IDS:
        return False
    return is_allowed(update)


def format_status_card(update: Update) -> str:
    """Compact session + access summary (any user; no secrets)."""
    chat = update.effective_chat
    user = update.effective_user
    chat_id = str(chat.id) if chat else "—"
    user_id = str(user.id) if user else "—"
    ctype = getattr(chat, "type", None) or "unknown"
    ctype_label = str(ctype).replace("_", " ")
    dyn = read_dynamic_allowed_ids()
    env_ids = ALLOWED_IDS
    allowed = is_allowed(update)
    open_bot = not bool(env_ids)

    parts: list[str] = []
    if user_id in env_ids:
        parts.append(".env user")
    if chat_id in env_ids:
        parts.append(".env chat")
    if user_id in dyn and user_id not in env_ids:
        parts.append("invite/dynamic user")
    if chat_id in dyn and chat_id not in env_ids:
        parts.append("invite/dynamic chat")

    if open_bot:
        policy = "open (no ALLOWED_CHAT_IDS in .env)"
        access_state = "allowed" if allowed else "denied"
        detail = policy
    elif allowed:
        access_state = "allowed"
        detail = " · ".join(parts) if parts else "matched allow-list"
    else:
        access_state = "denied"
        detail = "not on allow-list - use an /invite link or contact an operator"

    mgr = "yes" if can_manage_allowed_users(update) else "no"
    dev = "on" if read_devtools_pref() else "off"

    return (
        f"{'allowed' if allowed else 'denied'}"
        f"{'' if open_bot else f' · {detail}'}\n"
        f"chat {chat_id} · user {user_id}\n"
        f"manager {mgr} · DevTools {dev}"
    )


def event_matches_quota_user(ev: dict, user_key: str) -> bool:
    """Match queue event to requester using optional fields from music automation."""
    uid = str(ev.get("telegram_user_id") or ev.get("user_id") or "").strip()
    if uid and uid == user_key:
        return True
    for k in (
        "telegram_chat_id",
        "echo_dub_telegram_chat_id",
        "chat_id",
        "requester_chat_id",
    ):
        ch = str(ev.get(k) or "").strip()
        if ch and ch == user_key:
            return True
    return False


def read_quota_daily_starts() -> dict:
    if not os.path.isfile(QUOTA_DAILY_STARTS_FILE):
        return {}
    try:
        with open(QUOTA_DAILY_STARTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_quota_daily_starts(data: dict) -> None:
    cutoff = (datetime.utcnow().date() - timedelta(days=10)).isoformat()
    pruned: dict = {}
    for k, v in data.items():
        if k < cutoff or not isinstance(v, dict):
            continue
        inner: dict[str, int] = {}
        for a, b in v.items():
            if not str(a).strip():
                continue
            try:
                inner[str(a)] = int(b)
            except (TypeError, ValueError):
                continue
        pruned[k] = inner
    os.makedirs(os.path.dirname(QUOTA_DAILY_STARTS_FILE), exist_ok=True)
    tmp = QUOTA_DAILY_STARTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(pruned, f, ensure_ascii=True)
    os.replace(tmp, QUOTA_DAILY_STARTS_FILE)


def quota_daily_starts_for_user(user_key: str) -> int:
    day = datetime.utcnow().date().isoformat()
    data = read_quota_daily_starts()
    by_user = data.get(day)
    if not isinstance(by_user, dict):
        return 0
    return int(by_user.get(user_key, 0) or 0)


def record_quota_queue_start(user_key: str) -> None:
    if MAX_QUEUE_STARTS_PER_USER_PER_DAY <= 0:
        return
    day = datetime.utcnow().date().isoformat()
    data = read_quota_daily_starts()
    by_user = data.setdefault(day, {})
    if not isinstance(by_user, dict):
        by_user = {}
        data[day] = by_user
    cur = int(by_user.get(user_key, 0) or 0)
    by_user[user_key] = cur + 1
    write_quota_daily_starts(data)


async def check_download_quotas(update: Update) -> tuple[bool, str]:
    user_key = str(update.effective_user.id) if update.effective_user else ""
    if not user_key:
        return False, "Cannot apply quotas: missing Telegram user."
    if MAX_CONCURRENT_DOWNLOADS_PER_USER > 0:
        active, _ = await read_queue_status(limit_recent=500)
        n = sum(1 for ev in active if event_matches_quota_user(ev, user_key))
        if n >= MAX_CONCURRENT_DOWNLOADS_PER_USER:
            return (
                False,
                f"Download limit: you already have {n} active job(s) "
                f"(max {MAX_CONCURRENT_DOWNLOADS_PER_USER}). Check /queue or wait for completion.",
            )
    if MAX_QUEUE_STARTS_PER_USER_PER_DAY > 0:
        used = quota_daily_starts_for_user(user_key)
        if used >= MAX_QUEUE_STARTS_PER_USER_PER_DAY:
            return (
                False,
                f"Daily limit reached: {used}/{MAX_QUEUE_STARTS_PER_USER_PER_DAY} "
                "queue starts today (UTC). Try again tomorrow.",
            )
    return True, ""


def restart_notify_bash_snippet() -> str:
    """Notify every merged allow-list id after restart (static .env + dynamic file)."""
    return (
        "ENV_FILE=/root/bots/echodubbot/.env; "
        "DYN_FILE=/root/bots/echodubbot/dynamic_allowed_ids.txt; "
        "if [ -f \"$ENV_FILE\" ]; then "
        "  . \"$ENV_FILE\"; "
        "  TOKEN=\"${TELEGRAM_BOT_TOKEN:-}\"; "
        "  MERGE_IDS=\"${ALLOWED_CHAT_IDS:-}\"; "
        "  if [ -f \"$DYN_FILE\" ]; then "
        "    while IFS= read -r _dy; do "
        "      _dy=\"${_dy%%#*}\"; _dy=\"$(echo \"$_dy\" | xargs)\"; "
        "      [ -n \"$_dy\" ] || continue; "
        "      case \"$_dy\" in *[!0-9-]*) continue ;; esac; "
        "      MERGE_IDS=\"${MERGE_IDS:+$MERGE_IDS,}${_dy}\"; "
        "    done < \"$DYN_FILE\"; "
        "  fi; "
        "  IDS=\"$MERGE_IDS\"; "
        "  if [ -n \"$TOKEN\" ] && [ -n \"$IDS\" ]; then "
        "    IFS=',' read -r -a id_arr <<< \"$IDS\"; "
        "    for id in \"${id_arr[@]}\"; do "
        "      id=\"$(echo \"$id\" | xargs)\"; "
        "      [ -n \"$id\" ] || continue; "
        "      curl -sS -X POST \"https://api.telegram.org/bot${TOKEN}/sendMessage\" "
        "        -d \"chat_id=${id}\" --data-urlencode \"text=Restarted & Ready to Go\" >/dev/null || true; "
        "    done; "
        "  fi; "
        "fi"
    )


def read_seen_keys() -> set[str]:
    if not os.path.exists(SEEN_FILE):
        return set()
    out = set()
    with open(SEEN_FILE, "r", encoding="utf-8") as f:
        for line in f:
            key = line.strip()
            if key:
                out.add(key)
    return out


def add_seen_key(key: str) -> None:
    os.makedirs(os.path.dirname(SEEN_FILE), exist_ok=True)
    with open(SEEN_FILE, "a", encoding="utf-8") as f:
        f.write(key + "\n")


def read_convert_pref() -> bool:
    """Persisted toggle; if state file exists it wins over .env."""
    if os.path.isfile(CONVERT_STATE_FILE):
        try:
            with open(CONVERT_STATE_FILE, "r", encoding="utf-8") as f:
                return f.read().strip() == "1"
        except OSError:
            pass
    return os.getenv("MUSIC_CONVERT_AIFF", "1") != "0"


def write_convert_pref(enabled: bool) -> None:
    os.makedirs(os.path.dirname(CONVERT_STATE_FILE), exist_ok=True)
    tmp = CONVERT_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("1" if enabled else "0")
    os.replace(tmp, CONVERT_STATE_FILE)


def read_preview_pref() -> bool:
    """Post-download cover + first track + file; state file wins over .env."""
    if os.path.isfile(PREVIEW_STATE_FILE):
        try:
            with open(PREVIEW_STATE_FILE, "r", encoding="utf-8") as f:
                return f.read().strip() == "1"
        except OSError:
            pass
    return os.getenv("SEND_DOWNLOAD_PREVIEW", "0") == "1"


def write_preview_pref(enabled: bool) -> None:
    os.makedirs(os.path.dirname(PREVIEW_STATE_FILE), exist_ok=True)
    tmp = PREVIEW_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("1" if enabled else "0")
    os.replace(tmp, PREVIEW_STATE_FILE)


def read_lossy320_pref() -> bool:
    """Allow 320 kbps lossy downloads; default OFF (lossless or nothing)."""
    if os.path.isfile(LOSSY_320_STATE_FILE):
        try:
            with open(LOSSY_320_STATE_FILE, "r", encoding="utf-8") as f:
                return f.read().strip() == "1"
        except OSError:
            pass
    return os.getenv("ECHO_DUB_ALLOW_LOSSY", "0") == "1"


def write_lossy320_pref(enabled: bool) -> None:
    os.makedirs(os.path.dirname(LOSSY_320_STATE_FILE), exist_ok=True)
    tmp = LOSSY_320_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("1" if enabled else "0")
    os.replace(tmp, LOSSY_320_STATE_FILE)


# Per-user preferences live in the sqlite prefs table; the legacy global state
# files remain the fallback for chats that never toggled anything themselves.
def read_user_pref(chat_id: int | str | None, key: str) -> str | None:
    if chat_id is None:
        return None
    try:
        return music_library.get_pref(chat_id, key)
    except Exception:  # noqa: BLE001
        return None


def read_pref_bool(chat_id: int | str | None, key: str, fallback_fn) -> bool:
    value = read_user_pref(chat_id, key)
    if value is None:
        return bool(fallback_fn())
    return value == "1"


def write_user_pref(chat_id: int | str | None, key: str, value: str) -> None:
    if chat_id is None:
        return
    try:
        music_library.set_pref(chat_id, key, value)
    except Exception:  # noqa: BLE001
        pass


def read_user_spek(chat_id: int | str | None) -> dict | None:
    raw = read_user_pref(chat_id, "spek")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    merged = dict(read_spek_prefs())
    merged.update({k: v for k, v in data.items() if k in merged})
    return merged


def read_delete_flac_pref() -> bool:
    """Remove .flac after successful AIFF conversion; state file wins over .env."""
    if os.path.isfile(DELETE_FLAC_STATE_FILE):
        try:
            with open(DELETE_FLAC_STATE_FILE, "r", encoding="utf-8") as f:
                return f.read().strip() == "1"
        except OSError:
            pass
    return os.getenv("MUSIC_DELETE_FLAC_AFTER_AIFF", "0") == "1"


def write_delete_flac_pref(enabled: bool) -> None:
    os.makedirs(os.path.dirname(DELETE_FLAC_STATE_FILE), exist_ok=True)
    tmp = DELETE_FLAC_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("1" if enabled else "0")
    os.replace(tmp, DELETE_FLAC_STATE_FILE)


def read_devtools_pref() -> bool:
    """Verbose /start and /help (operator-style wall of text). Default OFF."""
    if os.path.isfile(DEVTOOLS_STATE_FILE):
        try:
            with open(DEVTOOLS_STATE_FILE, "r", encoding="utf-8") as f:
                return f.read().strip() == "1"
        except OSError:
            pass
    return False


def write_devtools_pref(enabled: bool) -> None:
    os.makedirs(os.path.dirname(DEVTOOLS_STATE_FILE), exist_ok=True)
    tmp = DEVTOOLS_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("1" if enabled else "0")
    os.replace(tmp, DEVTOOLS_STATE_FILE)


def _env_flag_truthy(raw: str | None, *, default: bool = True) -> bool:
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def default_spek_prefs() -> dict:
    """Defaults match music-spek-spectrogram when env is unset."""
    return {
        "enabled": _env_flag_truthy(os.getenv("ECHO_DUB_SPEK"), default=True),
        "palette": (os.getenv("ECHO_DUB_SPEK_PALETTE") or "audacity").strip().lower()
        or "audacity",
        "log": _env_flag_truthy(os.getenv("ECHO_DUB_SPEK_LOG"), default=True),
        "rolloff": _env_flag_truthy(os.getenv("ECHO_DUB_SPEK_ROLLOFF"), default=True),
        "size": "hi",
    }


def normalize_spek_prefs(raw: dict | None) -> dict:
    base = default_spek_prefs()
    if not isinstance(raw, dict):
        data = {}
    else:
        data = raw
    out = dict(base)
    if "enabled" in data:
        out["enabled"] = bool(data["enabled"])
    pal = str(data.get("palette") or out["palette"]).strip().lower()
    out["palette"] = pal if pal in SPEK_PALETTES else "audacity"
    if "log" in data:
        out["log"] = bool(data["log"])
    if "rolloff" in data:
        out["rolloff"] = bool(data["rolloff"])
    size = str(data.get("size") or out["size"]).strip().lower()
    out["size"] = size if size in SPEK_SIZE_PRESETS else "hi"
    return out


def read_spek_prefs() -> dict:
    """Spectrogram knobs for preview jobs; state file wins over .env defaults."""
    if os.path.isfile(SPEK_STATE_FILE):
        try:
            with open(SPEK_STATE_FILE, "r", encoding="utf-8") as f:
                return normalize_spek_prefs(json.load(f))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    return normalize_spek_prefs(None)


def write_spek_prefs(prefs: dict) -> None:
    clean = normalize_spek_prefs(prefs)
    os.makedirs(os.path.dirname(SPEK_STATE_FILE), exist_ok=True)
    tmp = SPEK_STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, SPEK_STATE_FILE)


def update_spek_prefs(**kwargs) -> dict:
    prefs = read_spek_prefs()
    prefs.update(kwargs)
    write_spek_prefs(prefs)
    return read_spek_prefs()


def apply_spek_prefs_to_env(env: dict, spek: dict | None = None) -> None:
    """Export /settings Spek knobs for music-telegram-post-download → music-spek-spectrogram."""
    prefs = spek or read_spek_prefs()
    env["ECHO_DUB_SPEK"] = "1" if prefs["enabled"] else "0"
    env["ECHO_DUB_SPEK_PALETTE"] = str(prefs["palette"])
    env["ECHO_DUB_SPEK_LOG"] = "1" if prefs["log"] else "0"
    env["ECHO_DUB_SPEK_ROLLOFF"] = "1" if prefs["rolloff"] else "0"
    width, height = SPEK_SIZE_PRESETS.get(prefs["size"], SPEK_SIZE_PRESETS["hi"])
    env["ECHO_DUB_SPEK_WIDTH"] = str(width)
    env["ECHO_DUB_SPEK_HEIGHT"] = str(height)


def spek_size_label(size_key: str) -> str:
    if size_key == "tg":
        return "Telegram (1200×600)"
    return "Hi-res (1600×800)"


def subprocess_env_for_music_fetch(
    *,
    requester_chat_id: int | None = None,
) -> dict:
    """
    music-fetch must see the same toggles as Telegram /settings (state files), not only
    whatever systemd inherited at boot.

    When AIFF + Preview + delete-FLAC are all on, set ECHO_DUB_PREVIEW_AFTER_AIFF_DELETE=1 so
    music-fetch can defer Telegram preview until: AIFF conversion succeeded, .flac removed
    and absent on the VPS, then send cover + caption + document.

    ECHO_DUB_TELEGRAM_CHAT_ID scopes music-telegram-post-download to the chat that queued
    the job so other allowed users do not receive that download's previews.
    """
    env = dict(os.environ)
    conv = read_convert_pref()
    prev = read_preview_pref()
    delf = read_delete_flac_pref()
    env["MUSIC_CONVERT_AIFF"] = "1" if conv else "0"
    env["SEND_DOWNLOAD_PREVIEW"] = "1" if prev else "0"
    env["MUSIC_DELETE_FLAC_AFTER_AIFF"] = "1" if delf else "0"
    env["ECHO_DUB_PREVIEW_AFTER_AIFF_DELETE"] = (
        "1" if (conv and prev and delf) else "0"
    )
    env.pop("ECHO_DUB_TELEGRAM_CHAT_ID", None)
    if requester_chat_id is not None:
        env["ECHO_DUB_TELEGRAM_CHAT_ID"] = str(requester_chat_id)
    # music-telegram-post-download sources .env and would drop bot-managed ids unless we
    # pass the merged allow-list explicitly (see ECHODUB_EFFECTIVE_ALLOWED_CHAT_IDS there).
    if ALLOWED_IDS:
        merged_csv = ",".join(sorted(effective_allowed_ids()))
        env["ECHODUB_EFFECTIVE_ALLOWED_CHAT_IDS"] = merged_csv
        env["ALLOWED_CHAT_IDS"] = merged_csv
    else:
        env.pop("ECHODUB_EFFECTIVE_ALLOWED_CHAT_IDS", None)
    apply_spek_prefs_to_env(env, spek=read_user_spek(requester_chat_id))
    return env


def subprocess_env_for_orpheus_dl(
    *,
    requester_chat_id: int | None = None,
) -> dict:
    """
    Orpheus /dl is FLAC-only: never convert to AIFF or delete FLAC after AIFF.
    Still scopes Telegram previews to the requesting chat.
    """
    env = dict(os.environ)
    env["MUSIC_CONVERT_AIFF"] = "0"
    env["MUSIC_DELETE_FLAC_AFTER_AIFF"] = "0"
    env["ECHO_DUB_PREVIEW_AFTER_AIFF_DELETE"] = "0"
    # Per-chat prefs (sqlite) with the global state files as fallback.
    env["SEND_DOWNLOAD_PREVIEW"] = "1" if read_pref_bool(requester_chat_id, "preview", read_preview_pref) else "0"
    # Lossless-first: 0 (default) makes post-download refuse and delete any
    # lossy file; 1 only when the 320 kbps toggle in /settings is ON.
    env["ECHO_DUB_ALLOW_LOSSY"] = "1" if read_pref_bool(requester_chat_id, "lossy320", read_lossy320_pref) else "0"
    # Albums with many tracks are zipped into one delivery unless opted out.
    env["ECHO_DUB_ALBUM_ZIP"] = "1" if read_pref_bool(requester_chat_id, "album_zip", lambda: True) else "0"
    env.pop("ECHO_DUB_TELEGRAM_CHAT_ID", None)
    if requester_chat_id is not None:
        env["ECHO_DUB_TELEGRAM_CHAT_ID"] = str(requester_chat_id)
    if ALLOWED_IDS:
        merged_csv = ",".join(sorted(effective_allowed_ids()))
        env["ECHODUB_EFFECTIVE_ALLOWED_CHAT_IDS"] = merged_csv
        env["ALLOWED_CHAT_IDS"] = merged_csv
    else:
        env.pop("ECHODUB_EFFECTIVE_ALLOWED_CHAT_IDS", None)
    apply_spek_prefs_to_env(env, spek=read_user_spek(requester_chat_id))
    return env


def is_orpheus_dl_url(url: str) -> bool:
    return bool(url and ORPHEUS_URL_RE.search(url))


def is_spotify_url(url: str) -> bool:
    return bool(url and SPOTIFY_URL_RE.search(url))


def is_deezer_url(url: str) -> bool:
    return bool(url and DEEZER_URL_RE.search(url))


def deezer_lossless_ready() -> bool:
    """Deezer is only a download target with a Premium/HiFi session."""
    return DEEZER_LOSSLESS_READY


async def _queue_download_job(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    title: str,
    url: str,
    download_command: str,
    *,
    status_message=None,
) -> int:
    ok_quota, quota_msg = await check_download_quotas(update)
    if not ok_quota:
        target = update.callback_query.message if update.callback_query else update.message
        if target:
            await target.reply_text(quota_msg)
        return 1

    label = title or "link"
    target = (
        update.callback_query.message if update.callback_query else update.message
    )
    status = status_message
    if status is None and target:
        status = await target.reply_text(f"⏳ Queued · {label}")
    elif status is not None:
        try:
            await status.edit_text(f"⏳ Queued · {label}")
        except Exception:
            pass

    args = [download_command]
    if title:
        args.extend([title, url])
    else:
        args.append(url)

    job_env = subprocess_env_for_orpheus_dl(
        requester_chat_id=requester_chat_id_for_env(update),
    )
    if status is not None:
        job_env["ECHO_DUB_STATUS_MESSAGE_ID"] = str(status.message_id)
    if update.effective_user:
        job_env["ECHO_DUB_REQUESTER_USER_ID"] = str(update.effective_user.id)
    # Failure status messages carry a 🔄 Retry button via music-telegram-status.
    retry_token = register_retry_token(
        url, title, str(update.effective_chat.id) if update.effective_chat else ""
    )
    job_env["ECHO_DUB_RETRY_TOKEN"] = retry_token

    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=job_env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        if status is not None:
            await safe_edit(status, "❌ Queue helper timed out.")
        return 1
    except OSError as exc:
        if status is not None:
            await safe_edit(status, f"❌ Could not start queue helper.\n{type(exc).__name__}")
        return 1
    out = (
        stdout.decode("utf-8", errors="replace")
        + stderr.decode("utf-8", errors="replace")
    ).strip()
    if proc.returncode == 0:
        if status is None:
            uid = str(update.effective_user.id) if update.effective_user else ""
            if uid:
                record_quota_queue_start(uid)
        else:
            uid = str(update.effective_user.id) if update.effective_user else ""
            if uid:
                record_quota_queue_start(uid)
        return 0

    reply = "❌ Queue failed"
    if out:
        reply += f"\n{(out[:280] + '…') if len(out) > 280 else out}"
    if status is not None:
        try:
            await status.edit_text(reply)
        except Exception:
            if target:
                await target.reply_text(reply)
    elif target:
        await target.reply_text(reply)
    return proc.returncode


async def queue_orpheus_dl(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    title: str,
    url: str,
    *,
    status_message=None,
) -> int:
    if is_deezer_url(url) and not deezer_lossless_ready():
        message = "🔒 Deezer lossless is not configured. Use Qobuz or Tidal."
        if status_message is not None:
            try:
                await status_message.edit_text(message)
                return 1
            except Exception:
                pass
        target = (
            update.callback_query.message
            if update and update.callback_query
            else (update.message if update else None)
        )
        if target:
            await target.reply_text(message)
        return 1
    return await _queue_download_job(
        update,
        context,
        title,
        url,
        "music-orpheus-dl",
        status_message=status_message,
    )


async def queue_lossless_dl(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    title: str,
    url: str,
    *,
    status_message=None,
) -> int:
    if is_deezer_url(url) and not deezer_lossless_ready():
        message = (
            "🔒 Deezer lossless is not configured.\n"
            "Use Qobuz or Tidal, or add a Deezer Premium/HiFi session first."
        )
        if status_message is not None:
            try:
                await status_message.edit_text(message)
                return 1
            except Exception:
                pass
        target = (
            update.callback_query.message
            if update and update.callback_query
            else (update.message if update else None)
        )
        if target:
            await target.reply_text(message)
        return 1
    # Streamrip is the single downloader. A URL whose source is not validated
    # (no authenticated credentials) fails loudly instead of silently falling
    # back to a second downloader.
    if not streamrip_manager.ready_for_url(url):
        message = (
            "⚠️ No verified source for this link.\n"
            "Qobuz, Tidal or Deezer must pass music-streamrip-validate first."
        )
        if status_message is not None:
            try:
                await status_message.edit_text(message)
                return 1
            except Exception:
                pass
        target = (
            update.callback_query.message
            if update and update.callback_query
            else (update.message if update else None)
        )
        if target:
            await target.reply_text(message)
        return 1
    return await _queue_download_job(
        update,
        context,
        title,
        url,
        "music-streamrip-dl",
        status_message=status_message,
    )


def build_unavailable_reply(known: str, links: list[dict], detail: str = "") -> str:
    if links:
        lines = [known, "Not available on Qobuz. Purchase:"]
        lines.extend(f"• {item['provider']} - {item['url']}" for item in links)
        return "\n".join(lines)
    reason = detail.strip() or "No Qobuz release or purchase link was found."
    return f"{known}\nNot available on Qobuz.\n{reason}"


async def queue_spotify_dl(
    update: Update, context: ContextTypes.DEFAULT_TYPE, title: str, url: str
) -> int:
    """Resolve a Spotify link keylessly, then download its verified catalog match."""
    if not update.message:
        return 1
    note = await update.message.reply_text("🔎 Resolving Spotify…")
    result = await asyncio.to_thread(track_resolver.resolve, url)
    spotify = result.get("spotify") or {}
    label = " - ".join(
        part
        for part in (
            str(result.get("artist") or spotify.get("artist") or "").strip(),
            str(result.get("title") or spotify.get("title") or "").strip(),
        )
        if part
    )
    # Check all three sources (Tidal, Qobuz, Deezer) first; the ISRC-verified
    # resolver store_ids are the fallback when the catalog has no exact match.
    measure_artist = str(result.get("artist") or spotify.get("artist") or "").strip()
    measure_title = str(result.get("title") or spotify.get("title") or "").strip()
    payload: dict = {}
    if measure_artist and measure_title:
        try:
            payload = await run_orpheus_catalog_search(
                f"{measure_artist} {measure_title}", kind="track", limit=8
            )
            winner, *_ = pick_orpheus_dl_match(
                payload,
                query_artist=measure_artist,
                query_title=measure_title,
            )
        except Exception:
            winner = None
        if winner and winner.get("url"):
            service = (winner.get("service") or "Tidal").capitalize()
            await safe_edit(note, f"Spotify → {service} · {label or title or 'track'}")
            return await queue_lossless_dl(
                update,
                context,
                title=label or title,
                url=str(winner["url"]),
                status_message=note,
            )
    source, download_url = streamrip_manager.download_url_for_result(result)
    if not download_url:
        # Last verification pass before "unavailable": the Spotify metadata
        # gives us the true duration — check the loose candidates against it.
        spotify_entity = {
            "artist": measure_artist,
            "title": measure_title,
            "duration": result.get("duration"),
        }
        if payload:
            verified = verify_streaming_candidates(payload, spotify_entity)
            if verified and verified.get("url"):
                service = (verified.get("service") or "Tidal").capitalize()
                await safe_edit(
                    note, f"Spotify → {service} (verified) · {label or title or 'track'}"
                )
                return await queue_lossless_dl(
                    update,
                    context,
                    title=label or title,
                    url=str(verified["url"]),
                    status_message=note,
                )
        known = label or title or "that Spotify link"
        try:
            links = await asyncio.to_thread(
                track_resolver.purchase_links, measure_artist, measure_title
            )
        except Exception:
            links = []
        detail = str(result.get("detail") or "").strip()
        reply = build_unavailable_reply(known, links, detail)
        if len(reply) > 4000:
            reply = reply[:3997] + "..."
        await edit_or_send(note, reply)
        return 1

    await safe_edit(note, f"Spotify → {source.capitalize()} · {label}")
    return await queue_lossless_dl(
        update,
        context,
        title=label or title,
        url=download_url,
        status_message=note,
    )


def ai_extract_music_entity(text: str) -> dict | None:
    """
    LLM fallback for links the keyless extractors cannot parse.
    Returns {"artist", "title", "kind"} or None; never a guess with empty fields.
    """
    if INCO_API_KEY and INCO_INTENT_MODEL:
        api_key, base_url, model = INCO_API_KEY, INCO_BASE_URL, INCO_INTENT_MODEL
    elif FIREWORKS_API_KEY and FIREWORKS_INTENT_MODEL:
        api_key, base_url, model = (
            FIREWORKS_API_KEY,
            FIREWORKS_BASE_URL,
            FIREWORKS_INTENT_MODEL,
        )
    else:
        return None
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": ENTITY_SYSTEM_PROMPT},
            {"role": "user", "content": (text or "")[:2000]},
        ],
        "response_format": {"type": "json_schema", "json_schema": ENTITY_SCHEMA},
    }
    if api_key == INCO_API_KEY:
        payload["reasoning_effort"] = "low"
        payload["max_tokens"] = 200
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=INTENT_CLASSIFIER_TIMEOUT_SEC) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        content = json.loads(body)["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        urllib.error.URLError,
        TimeoutError,
    ):
        return None
    artist = str(parsed.get("artist") or "").strip()
    title = str(parsed.get("title") or "").strip()
    kind = str(parsed.get("kind") or "").strip().lower()
    if kind not in ("track", "album"):
        kind = "track"
    if not artist or not title:
        return None
    return {"artist": artist, "title": title, "kind": kind}


def verify_streaming_candidates(
    payload: dict, entity: dict | None
) -> dict | None:
    """
    Verify a loose catalog candidate is really the pasted release.

    The exact matcher refuses near-misses; but a pasted link proves the
    release exists, so "no 100% match" must be checked before we call it
    unavailable. A candidate is accepted when:

    - duration agrees with the pasted entity (both known, within 3s), and
    - the title matches under normalization, containment, or high similarity,
    - and the artist matches or is contained in the pasted artist string.

    Ready sources win, in Tidal -> Qobuz -> Deezer order.
    """
    services = (payload or {}).get("services") or {}
    entity = entity or {}
    want_title = normalize_match_text(str(entity.get("title") or ""))
    want_artist = normalize_match_text(str(entity.get("artist") or ""))
    want_artist_tokens = set(want_artist.split())
    want_duration = entity.get("duration")
    if not want_title:
        return None

    def title_ok(row_title: str, duration_anchored: bool) -> bool:
        rt = normalize_match_text(row_title)
        if not rt:
            return False
        if rt == want_title:
            return True
        if duration_anchored:
            # Duration is a strong anchor: containment or high similarity.
            if rt in want_title or want_title in rt:
                return True
            return difflib.SequenceMatcher(None, rt, want_title).ratio() >= 0.82
        # No duration: require the row title to CONTAIN the full query title
        # ("Gorgon" -> "Gorgon Sound" ok; "Stone Cold Crazy" vs "Stone Cold" no).
        return want_title in rt

    def artist_ok(row_artist: str, duration_anchored: bool) -> bool:
        ra = normalize_match_text(row_artist)
        if not ra:
            return not want_artist  # no artist info on either side
        if ra == want_artist:
            return True
        ra_tokens = set(ra.split())
        if duration_anchored:
            return bool(want_artist_tokens and (ra_tokens & want_artist_tokens))
        # No duration: artist must be unambiguous. Row artist fully credited
        # within the query string ("Benga" in "Benga & Coki"), or the query
        # names several artists and the row lists that act ("Groove
        # Chronicles" in "Groove Chronicles (Noodles)", >= 2 query tokens).
        # A single query token inside a longer different name ("Mala" in
        # "La Mala Senda") is rejected.
        if ra_tokens <= want_artist_tokens:
            return True
        return want_artist_tokens <= ra_tokens and len(want_artist_tokens) >= 2

    best = None
    for source in ("tidal", "qobuz", "deezer"):
        for row in services.get(source) or []:
            title = str(row.get("title") or "")
            row_duration = row.get("duration")
            duration_anchored = bool(
                want_duration and row_duration
            )
            try:
                duration_anchored = (
                    duration_anchored
                    and abs(int(row_duration) - int(want_duration)) <= 3
                )
            except (TypeError, ValueError):
                duration_anchored = False
            if not title_ok(title, duration_anchored):
                continue
            if duration_anchored:
                duration_ok = True
            elif want_duration and row_duration:
                continue  # both known but disagree
            else:
                duration_ok = False
            if not artist_ok(str(row.get("artist") or ""), duration_anchored):
                continue
            url = (row.get("url") or "").strip()
            if not url or not streamrip_manager.ready_for_url(url):
                continue
            best = dict(row)
            best["service"] = source
            break
        if best:
            break
    return best


async def queue_any_link_dl(
    update: Update, context: ContextTypes.DEFAULT_TYPE, title: str, url: str
) -> int:
    """
    Paste any music link (Spotify album, Bandcamp, Apple Music, YouTube, ...).
    Resolve it keylessly — with the AI extractor as fallback — and download the
    lossless copy from whichever of Qobuz/Tidal/Deezer is authenticated.
    """
    if not update.message:
        return 1
    note = await update.message.reply_text("🔎 Resolving link…")

    entity = await asyncio.to_thread(link_metadata.extract, url)
    if entity and not (
        str(entity.get("artist") or "").strip()
        and str(entity.get("title") or "").strip()
    ):
        # A link page that yielded no usable identity falls through to the AI
        # extractor instead of searching an empty query.
        entity = None
    if not entity:
        entity = await asyncio.to_thread(ai_extract_music_entity, url)
    if not entity:
        await safe_edit(
            note,
            "Could not identify that link.\n"
            'Try /dl "Artist - Title" or a Tidal/Deezer/Qobuz link.',
        )
        return 1

    artist = str(entity.get("artist") or "").strip()
    name = str(entity.get("title") or "").strip()
    kind = str(entity.get("kind") or "track").strip().lower()
    if kind not in ("track", "album"):
        kind = "track"
    label = " - ".join(part for part in (artist, name) if part) or title

    winner = None
    try:
        payload = await run_orpheus_catalog_search(
            f"{artist} {name}".strip(), kind=kind, limit=8
        )
    except Exception:
        payload = {}
    if payload:
        winner, _, _, _ = pick_orpheus_dl_match(
            payload, query_artist=artist, query_title=name
        )
        if not winner:
            # The exact matcher is deliberately strict; before declaring the
            # release unavailable, verify against the loose candidates using
            # duration + title/artist containment (the pasted link proves the
            # release exists, so a near-miss must be checked, not dropped).
            winner = verify_streaming_candidates(payload, entity)
    if not winner or not winner.get("url"):
        try:
            links = await asyncio.to_thread(
                track_resolver.purchase_links, artist, name
            )
        except Exception:
            links = []
        # A pasted Bandcamp link IS a purchase page — offer it directly when
        # the release is Bandcamp-only and not on the three services.
        if "bandcamp.com" in (url or "").lower():
            links = [{"provider": "Bandcamp", "url": url}] + [
                l for l in links if "bandcamp.com" not in (l.get("url") or "").lower()
            ]
        reply = build_unavailable_reply(
            label or url, links, "Not found on Qobuz, Tidal or Deezer."
        )
        if len(reply) > 4000:
            reply = reply[:3997] + "..."
        await edit_or_send(note, reply)
        return 1

    service = (winner.get("service") or "Tidal").capitalize()
    await safe_edit(note, f"Link → {service} · {label}")
    return await queue_lossless_dl(
        update,
        context,
        title=label,
        url=str(winner["url"]),
        status_message=note,
    )


# ---------------------------------------------------------------- /login
LOGIN_SESSION_TTL_SEC = 600
MUSIC_LOGIN_BIN = os.getenv("ECHO_DUB_MUSIC_LOGIN", "/usr/local/bin/music-login")
LOGIN_SOURCE_LABELS = (
    ("qobuz", "🎵 Qobuz"),
    ("tidal", "🌊 Tidal"),
    ("deezer", "🎧 Deezer"),
)
LOGIN_SESSIONS: dict[int, dict] = {}

QOBUZ_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-+/=.]{40,}$")

LOGIN_PROMPTS = {
    "qobuz": (
        "🎵 Qobuz login\n\n"
        "Send your Qobuz email — or paste a Qobuz token directly.\n"
        "I delete the message right after saving.\n"
        "✖️ /login cancel"
    ),
    "deezer": (
        "🎧 Deezer login\n\n"
        "1. Log in at deezer.com\n"
        "2. DevTools → Application → Cookies → deezer.com\n"
        "3. Copy the value of the arl cookie and paste it here.\n\n"
        "I delete the message right after saving.\n"
        "✖️ /login cancel"
    ),
}


def prune_login_sessions(now: int | None = None) -> None:
    now = int(now if now is not None else time.time())
    for chat_id in [
        chat
        for chat, session in LOGIN_SESSIONS.items()
        if now - int(session.get("ts", 0)) > LOGIN_SESSION_TTL_SEC
    ]:
        LOGIN_SESSIONS.pop(chat_id, None)


def start_login_session(chat_id: int, service: str, step: str) -> None:
    prune_login_sessions()
    LOGIN_SESSIONS[chat_id] = {"service": service, "step": step, "data": {}, "ts": int(time.time())}


def read_streamrip_ready_sources() -> set[str]:
    try:
        with open(str(streamrip_manager.READY_FILE), "r", encoding="utf-8") as f:
            return {source for source in f.read().split() if source}
    except OSError:
        return set()


def build_login_card(ready: set[str] | None = None) -> tuple[str, InlineKeyboardMarkup]:
    ready = ready if ready is not None else read_streamrip_ready_sources()
    lines = ["🔑 Sources"]
    for source, label in LOGIN_SOURCE_LABELS:
        mark = "✅" if source in ready else "❌"
        note = "ready" if source in ready else "not logged in"
        lines.append(f"{mark} {label} — {note}")
    rows = [
        [
            InlineKeyboardButton(label, callback_data=f"login:{source}")
            for source, label in LOGIN_SOURCE_LABELS
        ],
        [InlineKeyboardButton("🔄 Refresh", callback_data="login:refresh")],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def login_line(lines: list[str], prefix: str) -> str:
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


async def run_music_login(
    args: list[str], env_extra: dict | None = None
) -> tuple[int, list[str]]:
    """Run music-login and capture its protocol lines. Secrets go via env only."""
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    try:
        proc = await asyncio.create_subprocess_exec(
            MUSIC_LOGIN_BIN,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
        )
    except (OSError, ValueError):
        return 127, []
    lines: list[str] = []
    try:
        while True:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=600)
            if not raw:
                break
            line = raw.decode("utf-8", "replace").strip()
            if line:
                lines.append(line)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, lines
    rc = await proc.wait()
    return rc, lines


async def delete_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Remove a credential message from the chat (best effort)."""
    try:
        await context.bot.delete_message(
            chat_id=update.effective_chat.id, message_id=update.message.message_id
        )
    except Exception:
        pass


def _ready_set_from_line(ready_line: str) -> set[str] | None:
    if not ready_line:
        return None
    return {part for part in ready_line.split(",") if part}


async def finish_password_login(
    update: Update, context: ContextTypes.DEFAULT_TYPE, service: str
) -> None:
    """Run music-login for qobuz/deezer and refresh the status card."""
    session = LOGIN_SESSIONS.pop(update.effective_chat.id, None) or {}
    data = session.get("data") or {}
    if service == "qobuz" and data.get("token"):
        args = ["qobuz-token"]
        env_extra = {"QOBUZ_TOKEN": data["token"]}
    elif service == "qobuz":
        args = ["qobuz"]
        env_extra = {
            "QOBUZ_EMAIL": data.get("email", ""),
            "QOBUZ_PASSWORD": data.get("password", ""),
        }
    else:
        args = [service]
        env_extra = {"DEEZER_ARL": data.get("arl", "")}
    status = await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"⏳ Saving & validating {service.capitalize()}…",
    )
    rc, lines = await run_music_login(args, env_extra=env_extra)
    result = login_line(lines, "RESULT ")
    ready = _ready_set_from_line(login_line(lines, "READY "))
    card_text, card_kb = build_login_card(ready)
    if rc == 0 and result == "ready":
        await safe_edit(
            status,
            f"✅ {service.capitalize()} is ready — /dl is live for it.\n\n{card_text}",
            reply_markup=card_kb,
        )
    else:
        await safe_edit(
            status,
            f"❌ {service.capitalize()} login failed (invalid token or app config).\n\n{card_text}",
            reply_markup=card_kb,
        )


async def run_tidal_device_login(
    update: Update, context: ContextTypes.DEFAULT_TYPE, status
) -> None:
    """Tidal OAuth device flow: button with the login link, then poll."""
    chat_id = update.effective_chat.id
    try:
        proc = await asyncio.create_subprocess_exec(
            MUSIC_LOGIN_BIN,
            "tidal",
            "device",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=dict(os.environ),
        )
    except (OSError, ValueError):
        await safe_edit(status, "❌ music-login is not installed on the server.")
        return
    lines: list[str] = []
    url_sent = False
    while True:
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=640)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            await safe_edit(status, "⌛ Tidal login timed out. /login -t to retry.")
            return
        if not raw:
            break
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        lines.append(line)
        if line.startswith("LOGIN_URL ") and not url_sent:
            url_sent = True
            url = line.split(" ", 1)[1].strip()
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="🌊 Approve Tidal access in the browser (valid a few minutes):",
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("🔗 Log in at Tidal", url=url)]]
                    ),
                )
            except Exception:
                pass
            await safe_edit(status, "⏳ Waiting for Tidal approval…")
    rc = await proc.wait()
    result = login_line(lines, "RESULT ")
    ready = _ready_set_from_line(login_line(lines, "READY "))
    card_text, card_kb = build_login_card(ready)
    if rc == 0 and result == "ready":
        await safe_edit(status, f"✅ Tidal is ready — /dl is live for it.\n\n{card_text}", reply_markup=card_kb)
    elif result == "timeout":
        await safe_edit(status, "⌛ Tidal login timed out. /login -t to retry.")
    else:
        await safe_edit(status, f"❌ Tidal login failed.\n\n{card_text}", reply_markup=card_kb)


async def handle_login_text(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    """Intercept credential input while a /login session is active."""
    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is None:
        return False
    prune_login_sessions()
    session = LOGIN_SESSIONS.get(chat_id)
    if not session:
        return False
    lowered = text.strip().lower()
    if lowered in ("cancel", "/cancel", "✖️ cancel"):
        LOGIN_SESSIONS.pop(chat_id, None)
        await update.message.reply_text("Login cancelled.")
        return True
    service = session.get("service")
    if service == "qobuz" and session.get("step") == "email":
        value = text.strip()
        if QOBUZ_TOKEN_RE.fullmatch(value):
            # A pasted Qobuz user auth token skips the email+password flow.
            session["data"]["token"] = value
            await delete_user_message(update, context)
            await finish_password_login(update, context, "qobuz")
            return True
        if " " in value or "@" not in value:
            await update.message.reply_text(
                "That doesn't look like an email or token. Send your Qobuz email, "
                "paste a Qobuz token, or ✖️ /login cancel."
            )
            return True
        session["data"]["email"] = value
        session["step"] = "password"
        session["ts"] = int(time.time())
        await delete_user_message(update, context)
        await context.bot.send_message(
            chat_id=chat_id,
            text="🔒 Got it. Now send your Qobuz password — deleted immediately after saving.\n✖️ /login cancel",
        )
        return True
    if service == "qobuz" and session.get("step") == "password":
        session["data"]["password"] = text.strip()
        await delete_user_message(update, context)
        await finish_password_login(update, context, "qobuz")
        return True
    if service == "deezer" and session.get("step") == "arl":
        session["data"]["arl"] = text.strip()
        await delete_user_message(update, context)
        await finish_password_login(update, context, "deezer")
        return True
    return False


async def login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    chat_id = update.effective_chat.id
    args = context.args or []
    flag = (args[0].lower() if args else "").lstrip("-")
    prune_login_sessions()
    if flag in ("q", "qobuz"):
        start_login_session(chat_id, "qobuz", "email")
        await update.message.reply_text(LOGIN_PROMPTS["qobuz"])
        return
    if flag in ("d", "deezer"):
        start_login_session(chat_id, "deezer", "arl")
        await update.message.reply_text(LOGIN_PROMPTS["deezer"])
        return
    if flag in ("t", "tidal"):
        status = await update.message.reply_text("🌊 Tidal login — preparing device code…")
        await run_tidal_device_login(update, context, status)
        return
    if flag == "cancel":
        LOGIN_SESSIONS.pop(chat_id, None)
        await update.message.reply_text("Login cancelled.")
        return
    card_text, card_kb = build_login_card()
    await update.message.reply_text(card_text, reply_markup=card_kb)


async def handle_login_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> bool:
    """Buttons for the /login card. Returns True when the callback was handled."""
    q = update.callback_query
    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is None:
        return False
    if action == "cancel":
        LOGIN_SESSIONS.pop(chat_id, None)
        await q.answer("Cancelled.")
        await q.edit_message_text("Login cancelled.")
        return True
    if action == "refresh":
        await q.answer("Validating…")
        status = await q.edit_message_text("🔄 Validating sources…")
        rc, lines = await run_music_login(["status"])
        ready = _ready_set_from_line(login_line(lines, "READY "))
        card_text, card_kb = build_login_card(ready)
        await safe_edit(status, card_text, reply_markup=card_kb)
        return True
    if action in ("qobuz", "tidal", "deezer"):
        await q.answer()
        if action == "tidal":
            try:
                status = await q.edit_message_text("🌊 Tidal login — preparing device code…")
            except Exception:
                status = await context.bot.send_message(chat_id=chat_id, text="🌊 Tidal login — preparing device code…")
            await run_tidal_device_login(update, context, status)
        else:
            start_login_session(chat_id, action, "email" if action == "qobuz" else "arl")
            await q.edit_message_text(LOGIN_PROMPTS[action])
        return True
    return False


# ---------------------------------------------------------------- password gate
# Users who are not on the allow-list (arriving via invite link or by finding the
# bot's username) must send the access password before they are authorized.
JOIN_PASSWORD = os.getenv("ECHO_DUB_JOIN_PASSWORD", "bonkdj")
PASSWORD_AUTH_MAX_ATTEMPTS = int(os.getenv("ECHO_DUB_JOIN_PASSWORD_ATTEMPTS", "5"))
PASSWORD_AUTH_LOCKOUT_SEC = int(os.getenv("ECHO_DUB_JOIN_PASSWORD_LOCKOUT", "600"))
PRIVATE_GATE_PROMPT = (
    "🔒 This bot is private.\n\n"
    "Send the access password to continue."
)
PENDING_PASSWORD_AUTH: set[int] = set()
PENDING_PASSWORD_INVITE: dict[int, str] = {}
PASSWORD_ATTEMPTS: dict[int, dict] = {}


def register_password_pending(chat_id: int, invite_token: str = "") -> None:
    PENDING_PASSWORD_AUTH.add(int(chat_id))
    if invite_token:
        PENDING_PASSWORD_INVITE[int(chat_id)] = invite_token


def clear_password_pending(chat_id: int) -> None:
    PENDING_PASSWORD_AUTH.discard(int(chat_id))
    PENDING_PASSWORD_INVITE.pop(int(chat_id), None)


def password_lock_info(chat_id: int) -> dict:
    return PASSWORD_ATTEMPTS.setdefault(int(chat_id), {"count": 0, "locked_until": 0})


def grant_password_access(update: Update) -> tuple[str, bool]:
    """Add the opener's Telegram user id to the bot-managed allow-list."""
    user = update.effective_user
    if not user:
        return "Could not read your Telegram user id. Try again from the Telegram app.", False
    uid = str(user.id)
    if uid in read_invite_redeem_blocklist():
        log_admin_action(update, "password_join", "denied", "revoked")
        return (
            "Your access was revoked. Ask a manager to clear your block "
            "(/inviteallow) before joining again.",
            False,
        )
    dyn = read_dynamic_allowed_ids()
    dyn.add(uid)
    write_dynamic_allowed_ids(dyn)
    log_admin_action(update, "password_join", "success", "")
    return "Access granted. Try /dl", True


async def handle_password_auth(
    update: Update, context: ContextTypes.DEFAULT_TYPE, text: str
) -> bool:
    """Check a pending password gate. Returns True when the input was consumed."""
    chat = update.effective_chat
    if chat is None or chat.id not in PENDING_PASSWORD_AUTH:
        return False
    chat_id = chat.id
    info = password_lock_info(chat_id)
    now = int(time.time())
    if int(info.get("locked_until") or 0) > now:
        remaining = int(info["locked_until"]) - now
        await update.message.reply_text(
            f"🔒 Too many wrong attempts. Try again in {max(1, remaining // 60) + 1} min."
        )
        return True
    if text.strip() == JOIN_PASSWORD:
        PASSWORD_ATTEMPTS.pop(chat_id, None)
        token = PENDING_PASSWORD_INVITE.pop(chat_id, "")
        clear_password_pending(chat_id)
        grant_msg, granted = grant_password_access(update)
        manager = can_manage_allowed_users(update)
        await update.message.reply_text(grant_msg, reply_markup=clear_reply_keyboard())
        if not granted:
            return True
        if token:
            invite_msg = redeem_invite_token(update, token) or ""
            if invite_msg:
                await update.message.reply_text(
                    invite_msg, reply_markup=clear_reply_keyboard()
                )
        if chat.type == "private":
            try:
                await sync_commands_for_private_chat(context.application, chat_id, manager=manager)
            except Exception:  # noqa: BLE001
                pass
            await update.message.reply_text(
                "Home menu:",
                reply_markup=build_member_home_keyboard(can_manage=manager),
            )
        return True
    log_admin_action(update, "password_join", "denied", "")
    info["count"] = int(info.get("count") or 0) + 1
    if info["count"] >= PASSWORD_AUTH_MAX_ATTEMPTS:
        info["locked_until"] = now + PASSWORD_AUTH_LOCKOUT_SEC
        info["count"] = 0
        await update.message.reply_text(
            "🔒 Too many wrong attempts. Locked for 10 minutes."
        )
    else:
        left = PASSWORD_AUTH_MAX_ATTEMPTS - info["count"]
        await update.message.reply_text(
            f"❌ Wrong password. Try again ({left} attempt{'' if left == 1 else 's'} left)."
        )
    return True


# ---------------------------------------------------------------- /history
HISTORY_PICK_TTL_SEC = 86400
_HISTORY_PICK_BY_TOKEN: dict[str, dict] = {}

# Retry tokens: failure status messages carry a 🔄 button that re-queues the
# same URL. In-memory; a bot restart simply expires old buttons.
RETRY_TTL_SEC = 7 * 86400
_RETRY_BY_TOKEN: dict[str, dict] = {}


def register_retry_token(url: str, title: str, chat_id: str) -> str:
    now_ts = int(time.time())
    for token in [
        tok
        for tok, payload in _RETRY_BY_TOKEN.items()
        if now_ts - int(payload.get("ts") or 0) > RETRY_TTL_SEC
    ]:
        _RETRY_BY_TOKEN.pop(token, None)
    token = secrets.token_urlsafe(8)
    _RETRY_BY_TOKEN[token] = {
        "url": (url or "").strip(),
        "title": (title or "").strip(),
        "chat_id": str(chat_id),
        "ts": now_ts,
    }
    return token


async def handle_retry_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE, token: str
) -> None:
    q = update.callback_query
    if not q:
        return
    payload = _RETRY_BY_TOKEN.get(token or "")
    if not payload or not payload.get("url"):
        await q.answer("Expired — send /dl again.", show_alert=True)
        return
    if str(update.effective_chat.id) != str(payload.get("chat_id")):
        await q.answer("Not your job.", show_alert=True)
        return
    await q.answer("Re-queuing…")
    await queue_lossless_dl(
        update,
        context,
        title=str(payload.get("title") or ""),
        url=str(payload.get("url") or ""),
    )


# ---------------------------------------------------------------- error handler
_ERROR_NOTIFY_COOLDOWN: dict[str, float] = {}


async def on_bot_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log unhandled exceptions and DM managers (rate-limited per error type)."""
    err = context.error
    try:
        import traceback

        tb = "".join(
            traceback.format_exception(type(err), err, err.__traceback__)
        )[-1500:]
    except Exception:  # noqa: BLE001
        tb = str(err)
    print(f"echodubbot error: {tb}", flush=True)
    key = type(err).__name__ if err is not None else "unknown"
    now = time.time()
    if now - _ERROR_NOTIFY_COOLDOWN.get(key, 0.0) < 300:
        return
    _ERROR_NOTIFY_COOLDOWN[key] = now
    chat_desc = ""
    try:
        chat = getattr(update, "effective_chat", None)
        if chat is not None:
            chat_desc = f" in chat {chat.id}"
    except Exception:  # noqa: BLE001
        pass
    text = f"⚠️ Bot error: {key}{chat_desc}\n{str(err)[:300]}"
    for manager_id in USER_MANAGER_IDS:
        try:
            await context.bot.send_message(int(manager_id), text)
        except Exception:  # noqa: BLE001
            continue


def register_history_picks(chat_id: str | int, rows: list[dict]) -> list[tuple[str, dict]]:
    """Map opaque tokens -> history rows for re-send buttons."""
    now_ts = int(time.time())
    for token in [
        tok
        for tok, payload in _HISTORY_PICK_BY_TOKEN.items()
        if now_ts - int(payload.get("ts") or 0) > HISTORY_PICK_TTL_SEC
    ]:
        _HISTORY_PICK_BY_TOKEN.pop(token, None)
    registered: list[tuple[str, dict]] = []
    for row in rows:
        url = (row.get("url") or "").strip()
        if not url:
            continue
        artist = str(row.get("artist") or "").strip()
        title = str(row.get("title") or "").strip()
        display = " - ".join(part for part in (artist, title) if part) or str(
            row.get("job_title") or "track"
        )
        token = secrets.token_urlsafe(8)
        _HISTORY_PICK_BY_TOKEN[token] = {
            "url": url,
            "title": display,
            "chat_id": str(chat_id),
            "ts": now_ts,
        }
        registered.append((token, row))
    return registered


def format_history_reply(rows: list[dict]) -> str:
    if not rows:
        return "No downloads yet. Send /dl <url> or a music link."
    lines = ["🗂 Recent downloads:"]
    for i, row in enumerate(rows, start=1):
        artist = str(row.get("artist") or "").strip()
        title = str(row.get("title") or "").strip()
        display = " - ".join(part for part in (artist, title) if part) or str(
            row.get("job_title") or "track"
        )
        source = str(row.get("source") or "?").capitalize()
        size_mb = int(row.get("size") or 0) / (1024 * 1024)
        size_bit = f" · {size_mb:.0f} MB" if size_mb >= 1 else ""
        when = str(row.get("sent_at") or "")
        lines.append(f"{i}. {display} · {source}{size_bit}")
    return "\n".join(lines)


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    chat_id = str(update.effective_chat.id)
    try:
        rows = await asyncio.to_thread(
            music_library.history, chat_id, 10
        )
    except Exception as exc:  # noqa: BLE001
        await update.message.reply_text(f"History unavailable: {type(exc).__name__}")
        return
    rows = [row for row in rows if row.get("url")]
    picks = register_history_picks(chat_id, rows)
    text = format_history_reply(rows)
    if picks:
        keyboard: list[list[InlineKeyboardButton]] = []
        row: list[InlineKeyboardButton] = []
        for i, (token, _row) in enumerate(picks, start=1):
            if i > 10:
                break
            row.append(InlineKeyboardButton(f"↗️ {i}", callback_data=f"his:{token}"))
            if len(row) == 5:
                keyboard.append(row)
                row = []
        if row:
            keyboard.append(row)
        await update.message.reply_text(
            text + "\n\nTap a number to download & deliver it again:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
    else:
        await update.message.reply_text(text)


async def handle_history_resend_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE, token: str
) -> None:
    q = update.callback_query
    payload = _HISTORY_PICK_BY_TOKEN.get(token or "")
    if not q:
        return
    if not payload:
        await q.answer("Expired — use /history again.", show_alert=True)
        return
    if str(update.effective_chat.id) != str(payload.get("chat_id")):
        await q.answer("Not your history entry.", show_alert=True)
        return
    await q.answer("Re-queuing…")
    await queue_lossless_dl(
        update,
        context,
        title=str(payload.get("title") or ""),
        url=str(payload.get("url") or ""),
    )


def clear_reply_keyboard():
    """Hide the sticky reply keyboard under the chat input (client-side until sent)."""
    return ReplyKeyboardRemove()


def settings_body_text(chat_id: int | str | None = None) -> str:
    prev = read_pref_bool(chat_id, "preview", read_preview_pref)
    dev = read_devtools_pref()
    spek = read_user_spek(chat_id) or read_spek_prefs()
    lossy = read_pref_bool(chat_id, "lossy320", read_lossy320_pref)
    album_zip = read_pref_bool(chat_id, "album_zip", lambda: True)
    scale = "log" if spek["log"] else "lin"
    roll = "rolloff" if spek["rolloff"] else "no-roll"
    size = "tg" if spek["size"] == "tg" else "hi"
    lines = [
        f"Preview: {'ON' if prev else 'OFF'} · DevTools: {'ON' if dev else 'OFF'}",
        (
            f"320 kbps: {'ON' if lossy else 'OFF'}"
            f"{'' if lossy else ' (lossless only)'}"
        ),
        (
            f"Album zip: {'ON' if album_zip else 'OFF'}"
            f"{'' if album_zip else ' (individual files)'}"
        ),
        (
            f"Spek: {'ON' if spek['enabled'] else 'OFF'} · {spek['palette']} · "
            f"{scale} · {roll} · {size}"
        ),
    ]
    if dev:
        conv = read_convert_pref()
        delf = read_delete_flac_pref()
        lines.append(
            f"Legacy AIFF: {'ON' if conv else 'OFF'} · Del FLAC: {'ON' if delf else 'OFF'}"
        )
    return "\n".join(lines)


def spek_settings_body_text(chat_id: int | str | None = None) -> str:
    spek = read_user_spek(chat_id) or read_spek_prefs()
    return (
        "🎚 Spek (spectrogram)\n"
        f"Enabled: {'ON' if spek['enabled'] else 'OFF'}\n"
        f"Palette: {spek['palette']}\n"
        f"Scale: {'log' if spek['log'] else 'linear'}\n"
        f"Rolloff: {'ON' if spek['rolloff'] else 'OFF'}\n"
        f"Size: {spek_size_label(spek['size'])}\n"
        "Applies to the next download preview."
    )


def build_settings_keyboard(chat_id: int | str | None = None) -> InlineKeyboardMarkup:
    conv_on = read_convert_pref()
    prev_on = read_pref_bool(chat_id, "preview", read_preview_pref)
    delf_on = read_delete_flac_pref()
    dev_on = read_devtools_pref()
    lossy_on = read_pref_bool(chat_id, "lossy320", read_lossy320_pref)
    azip_on = read_pref_bool(chat_id, "album_zip", lambda: True)
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                ("✅ " if prev_on else "○ ") + "Preview ON",
                callback_data="prev:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not prev_on else "○ ") + "Preview OFF",
                callback_data="prev:off",
            ),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if lossy_on else "○ ") + "320 kbps ON",
                callback_data="lossy:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not lossy_on else "○ ") + "320 kbps OFF",
                callback_data="lossy:off",
            ),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if azip_on else "○ ") + "Album zip ON",
                callback_data="azip:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not azip_on else "○ ") + "Album zip OFF",
                callback_data="azip:off",
            ),
        ],
        [
            InlineKeyboardButton("🎚 Spek…", callback_data="spek:open"),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if dev_on else "○ ") + "DevTools ON",
                callback_data="devtools:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not dev_on else "○ ") + "DevTools OFF",
                callback_data="devtools:off",
            ),
        ],
    ]
    # AIFF / delete-FLAC only apply to legacy music-fetch; /dl Orpheus forces them OFF.
    # Hide from the default member UI so the toggles match what /dl actually does.
    if dev_on:
        rows[4:4] = [
            [
                InlineKeyboardButton(
                    ("✅ " if conv_on else "○ ") + "AIFF ON",
                    callback_data="conv:on",
                ),
                InlineKeyboardButton(
                    ("✅ " if not conv_on else "○ ") + "AIFF OFF",
                    callback_data="conv:off",
                ),
            ],
            [
                InlineKeyboardButton(
                    ("✅ " if delf_on else "○ ") + "Del FLAC ON",
                    callback_data="dfc:on",
                ),
                InlineKeyboardButton(
                    ("✅ " if not delf_on else "○ ") + "Del FLAC OFF",
                    callback_data="dfc:off",
                ),
            ],
        ]
    rows.append(build_home_nav_row())
    return InlineKeyboardMarkup(rows)


def build_spek_settings_keyboard(chat_id: int | str | None = None) -> InlineKeyboardMarkup:
    spek = read_user_spek(chat_id) or read_spek_prefs()
    pal = spek["palette"]
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                ("✅ " if spek["enabled"] else "○ ") + "Spek ON",
                callback_data="spek:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not spek["enabled"] else "○ ") + "Spek OFF",
                callback_data="spek:off",
            ),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if pal == name else "○ ") + name,
                callback_data=f"spek:pal:{name}",
            )
            for name in SPEK_PALETTES[:3]
        ],
        [
            InlineKeyboardButton(
                ("✅ " if pal == name else "○ ") + name,
                callback_data=f"spek:pal:{name}",
            )
            for name in SPEK_PALETTES[3:]
        ],
        [
            InlineKeyboardButton(
                ("✅ " if spek["log"] else "○ ") + "Log",
                callback_data="spek:log:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not spek["log"] else "○ ") + "Linear",
                callback_data="spek:log:off",
            ),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if spek["rolloff"] else "○ ") + "Rolloff ON",
                callback_data="spek:roll:on",
            ),
            InlineKeyboardButton(
                ("✅ " if not spek["rolloff"] else "○ ") + "Rolloff OFF",
                callback_data="spek:roll:off",
            ),
        ],
        [
            InlineKeyboardButton(
                ("✅ " if spek["size"] == "tg" else "○ ") + "Telegram size",
                callback_data="spek:sz:tg",
            ),
            InlineKeyboardButton(
                ("✅ " if spek["size"] == "hi" else "○ ") + "Hi-res",
                callback_data="spek:sz:hi",
            ),
        ],
        [InlineKeyboardButton("← Settings", callback_data="spek:back")],
    ]
    return InlineKeyboardMarkup(rows)


async def run_orpheus_catalog_search(
    query: str, *, kind: str = "track", limit: int = 8
) -> dict:
    proc = await asyncio.create_subprocess_exec(
        "orpheus-search-json",
        query,
        kind,
        str(limit),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        err = stderr.decode("utf-8", errors="replace").strip() or stdout.decode(
            "utf-8", errors="replace"
        ).strip()
        raise RuntimeError(err or f"orpheus-search-json exit {proc.returncode}")
    try:
        return json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid orpheus-search-json response: {exc}") from exc


async def run_qobuz_search(
    query: str, offset: int = 0, limit: int = SEARCH_PAGE_SIZE, kind: str = "all"
) -> dict:
    proc = await asyncio.create_subprocess_exec(
        "qobuz-search-json",
        query,
        str(offset),
        str(limit),
        kind,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    raw = stdout.decode("utf-8", errors="replace").strip()
    err = stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        detail = raw or err or f"exit {proc.returncode}"
        raise RuntimeError(detail)
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        raise RuntimeError("Invalid qobuz-search-json response")
    if data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data


def build_search_keyboard(
    results: list[dict], offset: int, total: int, session_id: str
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx, item in enumerate(results):
        kind = (item.get("kind") or "track").strip().lower()
        artist = (item.get("artist") or "Unknown artist").strip()
        title = (item.get("title") or "Unknown title").strip()
        album = (item.get("album") or "").strip()
        kind_tag = {"track": "TRACK", "album": "ALBUM", "artist": "ARTIST"}.get(
            kind, kind.upper()
        )
        badge = ""
        if item.get("artist_match") and item.get("title_match"):
            badge = "✅ "
        elif item.get("artist_match"):
            badge = "🎯 "
        label = f"{badge}{idx+1}. [{kind_tag}] {artist} - {title}"
        if album and len(label) < 58:
            label = f"{label} [{album}]"
        if len(label) > 64:
            label = label[:61] + "..."
        rows.append(
            [InlineKeyboardButton(label, callback_data=f"qs:pick:{session_id}:{idx}")]
        )

    nav: list[InlineKeyboardButton] = []
    prev_offset = max(0, offset - SEARCH_PAGE_SIZE)
    next_offset = offset + SEARCH_PAGE_SIZE
    current_page = (offset // SEARCH_PAGE_SIZE) + 1
    total_pages = max(1, (max(total, 1) + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE)
    if offset > 0:
        prev_page = max(1, current_page - 1)
        nav.append(
            InlineKeyboardButton(
                f"⬅️ Prev ({prev_page}/{total_pages})",
                callback_data=f"qs:nav:{session_id}:{prev_offset}",
            )
        )
    if next_offset < total:
        next_page = min(total_pages, current_page + 1)
        nav.append(
            InlineKeyboardButton(
                f"Next ➡️ ({next_page}/{total_pages})",
                callback_data=f"qs:nav:{session_id}:{next_offset}",
            )
        )
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(rows)


def build_search_filter_row(session_id: str, kind: str) -> list[InlineKeyboardButton]:
    options = [("all", "All"), ("track", "Track"), ("album", "Album"), ("artist", "Artist")]
    row: list[InlineKeyboardButton] = []
    for opt, label in options:
        prefix = "✅ " if kind == opt else "○ "
        row.append(
            InlineKeyboardButton(
                f"{prefix}{label}", callback_data=f"qs:flt:{session_id}:{opt}:0"
            )
        )
    return row


def build_query_suggestions(query: str) -> list[str]:
    q = " ".join(query.strip().split())
    if not q:
        return []
    out: list[str] = []
    if " - " in q:
        artist, title = q.split(" - ", 1)
        artist = artist.strip()
        title = title.strip()
        if artist and title:
            out.append(f"{artist} {title}")
            out.append(title)
            out.append(artist)
    else:
        out.append(q.replace("-", " ").strip())
    seen: set[str] = set()
    deduped: list[str] = []
    for s in out:
        key = s.lower().strip()
        if key and key != q.lower() and key not in seen:
            seen.add(key)
            deduped.append(s)
    return deduped[:2]


def build_queue_keyboard(mode: str, *, can_manage: bool = False) -> InlineKeyboardMarkup:
    filters_top = [
        ("all", "All"),
        ("active", "Active"),
    ]
    filters_bot = [
        ("failed", "Failed"),
        ("recent", "Recent"),
    ]

    def _filter_row(options: list[tuple[str, str]]) -> list[InlineKeyboardButton]:
        row: list[InlineKeyboardButton] = []
        for key, label in options:
            prefix = "✅ " if mode == key else "○ "
            row.append(
                InlineKeyboardButton(f"{prefix}{label}", callback_data=f"qc:queue:{key}")
            )
        return row

    rows = [_filter_row(filters_top), _filter_row(filters_bot)]
    action_row = [
        InlineKeyboardButton("🔄 Refresh", callback_data=f"qc:queue:{mode}"),
        InlineKeyboardButton("🏠 Home", callback_data="home:home"),
    ]
    rows.append(action_row)
    if can_manage:
        rows.append(
            [
                InlineKeyboardButton("🧹 Clear", callback_data="qc:clearqueue"),
                InlineKeyboardButton("🛑 Stop", callback_data="qc:stopall"),
            ]
        )
    return InlineKeyboardMarkup(rows)


def build_admin_confirm_keyboard(token: str, action_label: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"✅ Confirm {action_label}", callback_data=f"adm:ok:{token}"
                ),
                InlineKeyboardButton("❌ Cancel", callback_data=f"adm:cancel:{token}"),
            ]
        ]
    )


def register_pending_admin_action(
    context: ContextTypes.DEFAULT_TYPE, action: str, payload: dict | None = None
) -> str:
    token = f"{int(time.time())%100000:05d}-{action}"
    context.chat_data["pending_admin_action"] = {
        "token": token,
        "action": action,
        "payload": payload or {},
        "ts": int(time.time()),
    }
    return token


def log_admin_action(update: Update, command: str, outcome: str, details: str = "") -> None:
    os.makedirs(os.path.dirname(ADMIN_AUDIT_FILE), exist_ok=True)
    row = {
        "ts": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "command": command,
        "outcome": outcome,
        "details": details,
        "chat_id": str(update.effective_chat.id) if update.effective_chat else "",
        "user_id": str(update.effective_user.id) if update.effective_user else "",
        "username": (update.effective_user.username if update.effective_user else "") or "",
    }
    try:
        with open(ADMIN_AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
    except OSError:
        pass


def run_transient_systemd_job(unit_prefix: str, cmd: str) -> bool:
    """Schedule a detached one-shot command under systemd-run."""
    unit_name = f"{unit_prefix}-{int(time.time())}"
    try:
        subprocess.run(
            [
                "/bin/systemd-run",
                "--unit",
                unit_name,
                "--property=Type=oneshot",
                "/bin/bash",
                "-lc",
                cmd,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def stop_workers_and_restart_bot() -> bool:
    """
    Stop active background downloader workers, then restart this bot service.
    """
    notify_snippet = restart_notify_bash_snippet()
    cmd = (
        "pkill -f '/usr/local/bin/music-run-download' || true; "
        "pkill -f '/usr/local/bin/music-job-wrapper' || true; "
        "pkill -f '/usr/local/bin/music-orpheus-dl' || true; "
        "pkill -f 'qobuz-dl -d /srv/music/qobuz dl' || true; "
        "pkill -f '/root/apps/tidalwave/src/index.js --url' || true; "
        "pkill -f '/root/apps/orpheusdl/orpheus.sh' || true; "
        "sleep 1; "
        "if pgrep -f '/usr/local/bin/music-run-download|/usr/local/bin/music-job-wrapper|/usr/local/bin/music-orpheus-dl|qobuz-dl -d /srv/music/qobuz dl|/root/apps/tidalwave/src/index.js --url|/root/apps/orpheusdl/orpheus.sh' >/dev/null; then "
        "  exit 1; "
        "else "
        "  /bin/systemctl restart echodubbot && sleep 2 && /bin/systemctl is-active --quiet echodubbot && "
        + notify_snippet
        + "; "
        "fi"
    )
    return run_transient_systemd_job("echodubbot-stop-restart", cmd)


def restart_bot_and_notify() -> bool:
    # Schedule restart in a transient systemd unit so the restart command
    # survives even when this bot service stops itself.
    cmd = (
        "/bin/systemctl restart echodubbot; "
        "sleep 2; "
        "/bin/systemctl is-active --quiet echodubbot && "
        + restart_notify_bash_snippet()
    )
    return run_transient_systemd_job("echodubbot-restart", cmd)


# Match legacy music-fetch workers and Orpheus /dl background bash (music-orpheus-dl
# exits after nohup; the wrapper cmdline contains "orpheus-dl start" + log path).
WORKER_PGREP_PATTERN = (
    "/usr/local/bin/music-job-wrapper|/usr/local/bin/music-run-download|"
    "orpheus-dl start|/tmp/music-orpheus-marker"
)


def log_paths_from_worker_cmdlines(pgrep_stdout: str) -> set[str]:
    """Extract /srv/music/logs/*.log tokens from pgrep -af output."""
    logs: set[str] = set()
    for line in (pgrep_stdout or "").splitlines():
        for token in line.split():
            if token.startswith("/srv/music/logs/") and token.endswith(".log"):
                logs.add(token.strip())
    return logs


def running_worker_log_paths() -> set[str]:
    """
    Collect log paths from live downloader worker command lines
    (legacy music-job-wrapper / music-run-download, and Orpheus /dl).
    """
    try:
        proc = subprocess.run(
            [
                "/bin/bash",
                "-lc",
                f"pgrep -af '{WORKER_PGREP_PATTERN}'",
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return log_paths_from_worker_cmdlines(proc.stdout or "")
    except Exception:  # noqa: BLE001
        return set()


async def read_queue_status(limit_recent: int = 8) -> tuple[list[dict], list[dict]]:
    """
    Return (active_jobs, recent_finished) from /root/music-automation/events.jsonl.
    """
    path = "/root/music-automation/events.jsonl"
    if not os.path.isfile(path):
        return [], []
    active_by_log: dict[str, dict] = {}
    recent_finished: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return [], []
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        log = str(ev.get("log") or "")
        event = str(ev.get("event") or "")
        if event == "queued" and log:
            active_by_log[log] = ev
        elif event in ("completed", "failed"):
            if log and log in active_by_log:
                active_by_log.pop(log, None)
            recent_finished.append(ev)

    # Keep "active" strictly to jobs that still have a live worker process.
    live_logs = running_worker_log_paths()
    if live_logs:
        active_by_log = {k: v for k, v in active_by_log.items() if k in live_logs}
    else:
        # If no workers are running, queued-only remnants are stale.
        active_by_log = {}

    active_jobs = sorted(
        active_by_log.values(),
        key=lambda x: str(x.get("ts") or ""),
        reverse=True,
    )
    recent_finished.sort(key=lambda x: str(x.get("ts") or ""), reverse=True)
    return active_jobs[:limit_recent], recent_finished[:limit_recent]


def render_queue_text(active: list[dict], recent: list[dict], mode: str) -> str:
    def clean_title(raw: str) -> str:
        t = (raw or "").strip()
        if t.lower().startswith("album: "):
            t = t[7:].strip()
        elif t.lower().startswith("artist: "):
            t = t[8:].strip()
        if t.startswith("http://") or t.startswith("https://"):
            host = "link"
            low = t.lower()
            if "tidal.com" in low:
                host = "Tidal"
            elif "deezer.com" in low:
                host = "Deezer"
            elif "spotify.com" in low:
                host = "Spotify"
            elif "qobuz.com" in low:
                host = "Qobuz"
            return f"{host} download"
        return t or "Untitled"

    lines: list[str] = ["📦 Queue"]
    if mode in ("all", "active"):
        if active:
            lines.append(f"\n🟡 Active ({len(active)})")
            seen_active: set[str] = set()
            for ev in active:
                provider = str(ev.get("provider") or "?")
                title = clean_title(
                    str(ev.get("title") or "").strip()
                    or str(ev.get("url") or "").strip()
                )
                log = str(ev.get("log") or "")
                short_log = os.path.basename(log) if log else "-"
                key = f"{provider}:{short_log}:{title.lower()}"
                if key in seen_active:
                    continue
                seen_active.add(key)
                if len(title) > 60:
                    title = title[:57] + "..."
                lines.append(f"• {title}")
                lines.append(f"  [{provider}] {short_log}")
        else:
            lines.append("\n🟡 Active: none")
            if mode == "all":
                lines.append('  Tip: /dl "Artist - Title" to start a download')

    if mode in ("all", "recent", "failed"):
        scope = recent
        if mode == "failed":
            scope = [ev for ev in recent if str(ev.get("event") or "") == "failed"]
        if scope:
            header = "🔴 Failed" if mode == "failed" else "🟢 Recent"
            lines.append(f"\n{header}")
            seen_recent: set[str] = set()
            for ev in scope:
                provider = str(ev.get("provider") or "?")
                item_title = clean_title(
                    str(ev.get("title") or "").strip()
                    or str(ev.get("url") or "").strip()
                )
                event = str(ev.get("event") or "?")
                key = f"{event}:{provider}:{item_title.lower()}"
                if key in seen_recent:
                    continue
                seen_recent.add(key)
                if len(item_title) > 52:
                    item_title = item_title[:49] + "..."
                emoji = "✅" if event == "completed" else "❌"
                lines.append(f"• {emoji} {item_title} [{provider}]")
                if len(seen_recent) >= 5:
                    break
        elif mode != "all":
            lines.append("\nNothing here yet.")
    return "\n".join(lines)


async def send_queue_view(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    mode: str = "all",
    *,
    edit: bool = False,
) -> None:
    active, recent = await read_queue_status(limit_recent=10)
    text = render_queue_text(active, recent, mode)
    kb = build_queue_keyboard(mode, can_manage=can_manage_allowed_users(update))
    if edit and update.callback_query:
        try:
            await update.callback_query.edit_message_text(text=text, reply_markup=kb)
        except BadRequest as exc:
            # Refresh / filter tap with unchanged content - ignore Telegram no-op.
            if "message is not modified" not in str(exc).lower():
                raise
    elif update.message:
        await update.message.reply_text(text, reply_markup=kb)


def clear_active_queue_entries(active_jobs: list[dict]) -> int:
    """
    Mark active queued jobs as failed (rc=130) so they disappear from active queue view.
    """
    cleared = 0
    for ev in active_jobs:
        provider = str(ev.get("provider") or "").strip() or "qobuz"
        title = str(ev.get("title") or "").strip()
        url = str(ev.get("url") or "").strip()
        log = str(ev.get("log") or "").strip()
        subprocess.run(
            [
                "/usr/local/bin/music-event-log",
                "failed",
                provider,
                title,
                url,
                log,
                "130",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cleared += 1
    return cleared


async def send_search_results(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query: str,
    offset: int = 0,
    *,
    callback_edit: bool = False,
    kind: str = "all",
) -> None:
    payload = await run_qobuz_search(query, offset=offset, limit=SEARCH_PAGE_SIZE, kind=kind)
    tracks = payload.get("results", payload.get("tracks", [])) or []
    total = int(payload.get("total", 0))
    now_ts = int(time.time())
    session_id = context.chat_data.get("search_session_id")
    if not session_id or offset == 0:
        session_id = f"{now_ts % 100000:05d}"
    chat_data = context.chat_data
    chat_data["search_session_id"] = session_id
    chat_data["search_ts"] = now_ts
    chat_data["search_query"] = query
    chat_data["search_kind"] = kind
    chat_data["search_offset"] = offset
    chat_data["search_total"] = total
    chat_data["search_tracks"] = tracks
    if not tracks:
        text = f"No Qobuz results for: {query}"
        if callback_edit and update.callback_query:
            await update.callback_query.edit_message_text(text)
        elif update.message:
            await update.message.reply_text(text)
        return

    shown_start = offset + 1
    shown_end = offset + len(tracks)
    strong_count = sum(
        1 for t in tracks if t.get("artist_match") and t.get("title_match")
    )
    artist_only_count = sum(
        1 for t in tracks if t.get("artist_match") and not t.get("title_match")
    )
    quality_note = ""
    if strong_count > 0:
        quality_note = f"\nQuality: {strong_count} strong match(es) on this page."
    elif artist_only_count > 0:
        quality_note = (
            "\nQuality: artist matched but title is fuzzy; verify before queuing."
        )
    else:
        quality_note = "\nQuality: no strong match found; broaden/refine your query."
    suggestions = []
    if strong_count == 0:
        suggestions = build_query_suggestions(query)
    chat_data["search_suggestions"] = suggestions
    kind_label = {"all": "All", "track": "Track", "album": "Album", "artist": "Artist"}.get(
        kind, "All"
    )
    text = (
        f"Qobuz results for: {query}\n"
        f"Type: {kind_label}\n"
        f"Showing {shown_start}-{shown_end} of {total}. Tap to queue."
        f"{quality_note}"
    )
    base_keyboard = build_search_keyboard(tracks, offset, total, session_id)
    rows = [build_search_filter_row(session_id, kind)]
    if suggestions and offset == 0:
        sug_row: list[InlineKeyboardButton] = []
        for i, s in enumerate(suggestions):
            label = f"Try: {s}"
            if len(label) > 30:
                label = label[:27] + "..."
            sug_row.append(
                InlineKeyboardButton(label, callback_data=f"qs:sug:{session_id}:{i}")
            )
        if sug_row:
            rows.append(sug_row)
    rows.extend([list(r) for r in base_keyboard.inline_keyboard])
    keyboard = InlineKeyboardMarkup(rows)
    if callback_edit and update.callback_query:
        try:
            await update.callback_query.edit_message_text(text=text, reply_markup=keyboard)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
    elif update.message:
        await update.message.reply_text(text, reply_markup=keyboard)


def requester_chat_id_for_env(update: Update) -> int | None:
    """Chat id for scoping download Telegram previews to the requester."""
    if update.effective_chat:
        return int(update.effective_chat.id)
    return None


async def queue_music_fetch(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    title: str,
    url: str,
    *,
    track_count: int | None = None,
) -> int:
    ok_quota, quota_msg = await check_download_quotas(update)
    if not ok_quota:
        target = update.callback_query.message if update.callback_query else update.message
        if target:
            await target.reply_text(quota_msg)
        return 1

    proc = await asyncio.create_subprocess_exec(
        "music-fetch",
        title,
        url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=subprocess_env_for_music_fetch(
            requester_chat_id=requester_chat_id_for_env(update),
        ),
    )
    stdout, stderr = await proc.communicate()
    out = (stdout.decode("utf-8", errors="replace") + stderr.decode("utf-8", errors="replace")).strip()
    ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%SZ")
    count_line = (
        f"{track_count} tracks added to queue.\n"
        if proc.returncode == 0 and track_count is not None and track_count > 1
        else ""
    )
    preview_line = (
        "Job started - you'll get previews here only.\n"
        if proc.returncode == 0 and read_preview_pref()
        else ""
    )
    reply = (
        f"Queued at {ts}\n{preview_line}{count_line}{out}"
        if proc.returncode == 0
        else f"Failed (exit {proc.returncode}) at {ts}\n{out}"
    )
    target = update.callback_query.message if update.callback_query else update.message
    if target:
        await target.reply_text(reply)
        if proc.returncode == 0:
            uid = str(update.effective_user.id) if update.effective_user else ""
            if uid:
                record_quota_queue_start(uid)
            await send_queue_view(update, context, mode="all", edit=False)
    return proc.returncode


async def maybe_send_id_once(update: Update):
    chat_id = str(update.effective_chat.id) if update.effective_chat else "unknown"
    user_id = str(update.effective_user.id) if update.effective_user else "unknown"
    key = f"{chat_id}:{user_id}"
    seen = read_seen_keys()
    if key not in seen and update.message:
        add_seen_key(key)
        await update.message.reply_text(f"chat_id={chat_id} user_id={user_id}")


def build_bot_command_list(
    *, manager: bool = False, devtools: bool | None = None
) -> list[BotCommand]:
    """
    Compact member menu by default. Managers get invite/access commands.
    DevTools ON adds rare operator tools to the ⋮ menu (never dumps
    manager-only invite cmds onto non-managers).
    """
    if devtools is None:
        devtools = read_devtools_pref()
    rows: list[tuple[str, str]] = list(BOT_COMMANDS_USER)
    if manager:
        rows.extend(BOT_COMMANDS_MANAGER)
    if devtools:
        rows.extend(BOT_COMMANDS_OPERATOR)
    seen: set[str] = set()
    out: list[BotCommand] = []
    for name, description in rows:
        if name in seen:
            continue
        seen.add(name)
        out.append(BotCommand(name, description))
    return out


async def sync_commands_for_private_chat(
    application: Application,
    chat_id: int,
    *,
    manager: bool = False,
) -> None:
    """
    Re-publish commands + menu button for one private chat (positive chat_id).

    Telegram clients cache the / suggestion list; scoped setMyCommands + setChatMenuButton
    for the active private chat invalidates that cache faster than default-only updates.
    See: core.telegram.org/bots/api#setmycommands and #setchatmenubutton
    """
    if chat_id <= 0:
        return
    commands = build_bot_command_list(manager=manager)
    await application.bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=chat_id))
    await application.bot.set_my_commands(commands, scope=BotCommandScopeChat(chat_id=chat_id))
    await application.bot.set_chat_menu_button(
        chat_id=chat_id, menu_button=MenuButtonCommands()
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    chat = update.effective_chat
    user = update.effective_user
    manager = can_manage_allowed_users(update)
    # Password gate: unauthorized users (invite link or username) must send the
    # access password before any invite is redeemed or access is granted.
    if chat and chat.type == "private" and not is_allowed(update):
        invite_token = context.args[0] if context.args else ""
        register_password_pending(chat.id, invite_token)
        prompt = PRIVATE_GATE_PROMPT
        if invite_token:
            prompt = (
                "🔒 This bot is private.\n\n"
                "Send the access password to claim your invite."
            )
        await update.message.reply_text(prompt, reply_markup=clear_reply_keyboard())
        return
    invite_msg = ""
    if context.args:
        invite_msg = redeem_invite_token(update, context.args[0]) or ""
    if chat and chat.type == "private":
        cid = chat.id
        uid = str(user.id) if user else ""
        eff = effective_allowed_ids()
        allowed_now = not ALLOWED_IDS or str(cid) in eff or uid in eff
        if allowed_now:
            try:
                await sync_commands_for_private_chat(
                    context.application, cid, manager=manager
                )
            except Exception:  # noqa: BLE001
                pass
    if invite_msg:
        if is_allowed(update):
            # Clear sticky reply keyboard, then show home inline buttons.
            await update.message.reply_text(
                invite_msg,
                reply_markup=clear_reply_keyboard(),
            )
            await update.message.reply_text(
                "Home menu:",
                reply_markup=build_member_home_keyboard(can_manage=manager),
            )
            return
        await update.message.reply_text(
            invite_msg,
            reply_markup=clear_reply_keyboard(),
        )
    if is_allowed(update):
        await update.message.reply_text(
            build_member_home_text(can_manage=manager),
            reply_markup=clear_reply_keyboard(),
        )
        await update.message.reply_text(
            "Home menu:",
            reply_markup=build_member_home_keyboard(can_manage=manager),
        )
        return
    await update.message.reply_text(
        build_public_start_text(),
        reply_markup=clear_reply_keyboard(),
    )
    await update.message.reply_text(
        "Options:",
        reply_markup=build_public_start_keyboard(),
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    manager = can_manage_allowed_users(update) if is_allowed(update) else False
    await update.message.reply_text(
        build_help_reply_text(can_manage=manager),
        reply_markup=clear_reply_keyboard(),
    )


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat else "unknown"
    user_id = update.effective_user.id if update.effective_user else "unknown"
    await update.message.reply_text(f"chat_id={chat_id} user_id={user_id}")


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await update.message.reply_text(format_status_card(update))


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "Admin tools are only available to EchoDub access managers."
        )
        return
    await update.message.reply_text(
        build_admin_panel_text(),
        reply_markup=build_admin_panel_keyboard(),
    )


async def restart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only. Use /admin for access tools.")
        return
    await update.message.reply_text(
        "Restarting EchoDubBot… Back in a few seconds. Send /start if the menu looks stale."
    )
    if not restart_bot_and_notify():
        await update.message.reply_text(
            "Restart failed on the server. Ask an operator to run: sudo systemctl restart echodubbot"
        )


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only. Use /queue to check progress.")
        return
    token = register_pending_admin_action(context, "stop")
    await update.message.reply_text(
        "Stop workers and restart the bot?",
        reply_markup=build_admin_confirm_keyboard(token, "Stop"),
    )


async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    chat_id = update.effective_chat.id if update.effective_chat else None
    await update.message.reply_text(
        settings_body_text(chat_id),
        reply_markup=build_settings_keyboard(chat_id),
    )


async def convert_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return

    args = context.args or []
    if not args:
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return

    sub = args[0].lower()
    if sub in ("on", "1", "true", "yes"):
        write_convert_pref(True)
        await update.message.reply_text("FLAC→AIFF conversion: ON (saved).")
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
    elif sub in ("off", "0", "false", "no"):
        write_convert_pref(False)
        await update.message.reply_text("FLAC→AIFF conversion: OFF (saved).")
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
    else:
        await update.message.reply_text("Usage: /convert  or  /convert on  or  /convert off")


async def preview_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return

    args = context.args or []
    if not args:
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return

    sub = args[0].lower()
    if sub in ("on", "1", "true", "yes"):
        write_preview_pref(True)
        await update.message.reply_text("Telegram download preview: ON (saved).")
    elif sub in ("off", "0", "false", "no"):
        write_preview_pref(False)
        await update.message.reply_text("Telegram download preview: OFF (saved).")
    else:
        await update.message.reply_text("Usage: /preview  or  /preview on  or  /preview off")
        return

    await update.message.reply_text(
        settings_body_text(),
        reply_markup=build_settings_keyboard(),
    )


async def deleteflac_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return

    args = context.args or []
    if not args:
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return

    sub = args[0].lower()
    if sub in ("on", "1", "true", "yes"):
        write_delete_flac_pref(True)
        await update.message.reply_text("Delete FLAC after AIFF: ON (saved).")
    elif sub in ("off", "0", "false", "no"):
        write_delete_flac_pref(False)
        await update.message.reply_text("Delete FLAC after AIFF: OFF (saved).")
    else:
        await update.message.reply_text(
            "Usage: /deleteflac  or  /deleteflac on  or  /deleteflac off"
        )
        return

    await update.message.reply_text(
        settings_body_text(),
        reply_markup=build_settings_keyboard(),
    )


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    query = " ".join(context.args or []).strip()
    if not query:
        await update.message.reply_text("Usage: /search <artist - track>")
        return
    try:
        await send_search_results(update, context, query, offset=0, kind="all")
    except Exception as exc:  # noqa: BLE001
        print(f"search failed: {type(exc).__name__}", flush=True)
        await update.message.reply_text("Search failed. Try again in a moment.")


async def dl_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Queue an Orpheus FLAC download (/dl). Independent of music-fetch."""
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    if not ORPHEUS_DL_ENABLED:
        await update.message.reply_text(
            "Orpheus /dl is disabled (ECHO_DUB_ORPHEUS_DL=0)."
        )
        return

    raw = " ".join(context.args or []).strip()
    if not raw and update.message.text:
        # Allow "/dl" with URL on same line already consumed into args; else help.
        raw = ""
    if not raw:
        await update.message.reply_text(
            "Download FLAC with /dl\n\n"
            "• /dl <url>\n"
            "• /dl \"Artist - Title\"\n"
            "• /dl \"Artist - Album\" album\n\n"
            "Exact search matches queue automatically; otherwise tap a result.",
            reply_markup=build_dl_howto_keyboard(),
        )
        return

    url, title = extract_url_and_title(raw)
    if url:
        if playlist_converter.detect(url):
            await queue_playlist_link(update, context, url, title=title)
            return
        if is_spotify_url(url):
            if "/album/" in url.lower():
                # Spotify albums resolve to a full lossless release on the
                # three download services; queue_spotify_dl is track-only.
                await queue_any_link_dl(update, context, title=title, url=url)
            else:
                await queue_spotify_dl(update, context, title=title, url=url)
            return
        if is_orpheus_dl_url(url):
            await queue_lossless_dl(update, context, title=title, url=url)
            return
        # Any other host (Bandcamp, Apple Music, YouTube, arbitrary page):
        # resolve the release, then download lossless if it exists.
        await queue_any_link_dl(update, context, title=title, url=url)
        return
        return

    # Text query: Artist - Title / album (no URL).
    kind, artist, track_or_album = parse_dl_text_query(raw)
    if not track_or_album:
        await update.message.reply_text(
            "Could not parse query. Try /dl \"Artist - Title\" or /dl <url>."
        )
        return
    search_q = f"{artist} {track_or_album}".strip() if artist else track_or_album
    resolver_task = None
    if kind == "track" and artist:
        resolver_task = asyncio.create_task(
            asyncio.to_thread(track_resolver.resolve, f"{artist} - {track_or_album}")
        )
    # No “Searching…” chatter - go straight to match, buttons, or error.
    try:
        payload = await run_orpheus_catalog_search(search_q, kind=kind, limit=8)
    except Exception as exc:  # noqa: BLE001
        if resolver_task:
            resolver_task.cancel()
        print(f"dl search failed: {type(exc).__name__}", flush=True)
        await update.message.reply_text("Search failed. Try again in a moment.")
        return

    resolution = None
    if resolver_task:
        try:
            resolution = await resolver_task
        except Exception:  # Independent catalogs are advisory; Orpheus still works.
            pass
    winner, tidal_rows, qobuz_rows, deezer_rows = pick_orpheus_dl_match(
        payload, query_artist=artist, query_title=track_or_album
    )
    match_artist, match_title = verified_resolver_query(
        resolution, artist, track_or_album
    )
    if not winner and (match_artist, match_title) != (artist, track_or_album):
        winner, *_ = pick_orpheus_dl_match(
            payload, query_artist=match_artist, query_title=match_title
        )
    if not winner:
        flat = flatten_orpheus_candidates(tidal_rows, deezer_rows, qobuz_rows=qobuz_rows)
        chat_id = update.effective_chat.id if update.effective_chat else ""
        token_rows = register_orpheus_candidate_picks(chat_id, flat) if flat else []
        kb = build_orpheus_candidates_keyboard(token_rows)
        text = format_orpheus_candidates_reply(
            kind=kind,
            artist=artist,
            title=track_or_album,
            tidal_rows=tidal_rows,
            qobuz_rows=qobuz_rows,
            deezer_rows=deezer_rows,
            errors=payload.get("errors") if isinstance(payload, dict) else None,
            with_buttons=bool(kb),
        )
        await update.message.reply_text(text, reply_markup=kb)
        return

    match_url = (winner.get("url") or "").strip()
    if not match_url or not is_orpheus_dl_url(match_url):
        await update.message.reply_text("Match had no usable URL. Try /dl <url>.")
        return

    service = (winner.get("service") or "orpheus").strip().capitalize()
    display = (
        f"{', '.join(winner.get('artists') or [winner.get('artist') or ''])} - "
        f"{winner.get('title') or track_or_album}"
    ).strip(" -")
    job_title = display or (f"{artist} - {track_or_album}" if artist else track_or_album)
    if service:
        job_title = f"{service}: {job_title}"
    await queue_lossless_dl(update, context, title=job_title, url=match_url)


async def queue_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    await send_queue_view(update, context, mode="all", edit=False)


async def clearqueue_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only. Use /queue to check progress.")
        return
    token = register_pending_admin_action(context, "clearqueue")
    await update.message.reply_text(
        "Clear the queue (stop workers + mark active jobs cleared)?",
        reply_markup=build_admin_confirm_keyboard(token, "Clear"),
    )


async def cleanup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only.")
        return
    token = register_pending_admin_action(context, "cleanup")
    await update.message.reply_text(
        "Cleanup old logs/temp files?",
        reply_markup=build_admin_confirm_keyboard(token, "Cleanup"),
    )


async def purge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only.")
        return
    token = register_pending_admin_action(context, "purge")
    await update.message.reply_text(
        "Purge queue event history? (A backup is created.)",
        reply_markup=build_admin_confirm_keyboard(token, "Purge"),
    )


def safe_music_delete_path(raw_path: str) -> str:
    """Return a real path strictly inside /srv/music, or empty string."""
    raw = (raw_path or "").strip()
    if not raw:
        return ""
    try:
        real = os.path.realpath(raw)
        root = os.path.realpath("/srv/music")
    except OSError:
        return ""
    if real == root:
        return ""
    try:
        if os.path.commonpath([root, real]) != root:
            return ""
    except ValueError:
        return ""
    return real


async def delete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only.")
        return
    path = " ".join(context.args or []).strip()
    if not path:
        await update.message.reply_text("Usage: /delete <absolute path under /srv/music>")
        return
    safe_path = safe_music_delete_path(path)
    if not safe_path:
        await update.message.reply_text("Delete allowed only under /srv/music/")
        return
    token = register_pending_admin_action(context, "delete", {"path": safe_path})
    await update.message.reply_text(
        f"Delete this path?\n`{path}`",
        reply_markup=build_admin_confirm_keyboard(token, "Delete"),
        parse_mode="Markdown",
    )


def remove_id_from_dotenv_allowed_chat_ids(env_path: str, tid: str) -> tuple[bool, str]:
    """
    Remove tid from ALLOWED_CHAT_IDS= in env_path (single line, atomic replace).
    Does not restart the service - caller should restart so ALLOWED_IDS reloads.
    """
    tid_n = normalize_tgid(tid)
    if not tid_n:
        return False, "Invalid id."
    if not os.path.isfile(env_path):
        return False, f"Env file not found ({env_path}). Set ECHO_DUB_DOTENV_PATH if non-standard."
    try:
        with open(env_path, "r", encoding="utf-8-sig") as f:
            raw_lines = f.read().splitlines()
    except OSError as exc:
        return False, f"Cannot read env file: {exc}"
    idx: int | None = None
    for i, line in enumerate(raw_lines):
        stripped = line.strip()
        if stripped.startswith("ALLOWED_CHAT_IDS") and "=" in stripped:
            idx = i
            break
    if idx is None:
        return False, "No ALLOWED_CHAT_IDS= line found in .env."
    line = raw_lines[idx]
    _, _, rhs = line.partition("=")
    rhs = rhs.strip().strip('"').strip("'")
    parts_in_order: list[str] = []
    for chunk in rhs.split(","):
        t = normalize_tgid(chunk)
        if t:
            parts_in_order.append(t)
    if tid_n not in parts_in_order:
        return (
            False,
            f"{tid_n} is not in ALLOWED_CHAT_IDS in .env (use /disapprove for invite/dynamic file only).",
        )
    new_order = [p for p in parts_in_order if p != tid_n]
    if not new_order:
        return (
            False,
            "Refusing: that would clear ALLOWED_CHAT_IDS completely (open bot). "
            "Leave at least one bootstrap id or edit .env on the server by hand.",
        )
    new_line = f"ALLOWED_CHAT_IDS={','.join(new_order)}"
    out_lines = raw_lines[:idx] + [new_line] + raw_lines[idx + 1 :]
    body = "\n".join(out_lines) + "\n"
    tmp = env_path + ".tmp.echodub"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp, env_path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False, f"Cannot write env file: {exc}"
    extra = ""
    if tid_n in read_dynamic_allowed_ids():
        extra = " Note: this id is still in the bot-managed invite file - use /disapprove to drop it there too."
    return True, f"Removed {tid_n} from ALLOWED_CHAT_IDS in .env.{extra}"


async def envdisapprove_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "You cannot edit .env allow-list. Use an account in USER_MANAGER_TELEGRAM_IDS."
        )
        return
    await maybe_send_id_once(update)
    if not ALLOWED_IDS:
        await update.message.reply_text(
            "ALLOWED_CHAT_IDS is empty - the bot is in open mode; nothing to remove from .env."
        )
        return
    if len(context.args or []) != 1:
        await update.message.reply_text(
            "Usage: /envdisapprove <telegram_id>\n"
            "Removes that id from ALLOWED_CHAT_IDS in the server .env (not the invite/dynamic file). "
            "Confirms inline, then schedules a bot restart."
        )
        return
    tid = normalize_tgid(context.args[0])
    if not tid:
        await update.message.reply_text("Invalid id.")
        return
    if tid not in ALLOWED_IDS:
        await update.message.reply_text(
            f"{tid} is not in ALLOWED_CHAT_IDS in the running config. "
            "If it was never restarted after a manual .env edit, /restart first; "
            "otherwise use /disapprove for invite-only ids."
        )
        return
    uid = str(update.effective_user.id) if update.effective_user else ""
    warn = ""
    if uid and tid == uid:
        warn = "\n\n⚠️ You are removing your own id from .env - after restart you may lose access unless you stay in the invite file or you re-add yourself."
    token = register_pending_admin_action(context, "envdisapprove", {"tid": tid})
    await update.message.reply_text(
        f"Remove `{tid}` from **ALLOWED_CHAT_IDS** in `.env` on this server and restart the bot?\n"
        f"File: `{BOT_ENV_FILE}`{warn}",
        reply_markup=build_admin_confirm_keyboard(token, ".env remove"),
        parse_mode="Markdown",
    )


async def disapprove_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "You cannot remove users from the list. Set USER_MANAGER_TELEGRAM_IDS or use an "
            "account that is already allowed (when USER_MANAGER is unset)."
        )
        return
    await maybe_send_id_once(update)
    if not ALLOWED_IDS:
        await update.message.reply_text(
            "ALLOWED_CHAT_IDS is empty - the bot is in open mode; there is no allow-list to edit in-bot."
        )
        return
    if len(context.args or []) != 1:
        await update.message.reply_text(
            "Usage: /disapprove <telegram_id>\n"
            "Aliases: /revoke, /deauthorize … (inline confirm)"
        )
        return
    tid = normalize_tgid(context.args[0])
    if not tid:
        await update.message.reply_text("Invalid id.")
        return
    cur = read_dynamic_allowed_ids()
    if tid not in cur:
        if tid in ALLOWED_IDS:
            await update.message.reply_text(
                f"{tid} is only in `.env` (**ALLOWED_CHAT_IDS**), not the invite file. "
                f"Use **`/envdisapprove {tid}`** to remove it from `.env` (confirms, then restarts the bot)."
            )
        else:
            await update.message.reply_text(f"{tid} is not in the allow-list.")
        return
    token = register_pending_admin_action(context, "disapprove", {"tid": tid})
    await update.message.reply_text(
        f"Remove `{tid}` from the bot-managed allow-list?",
        reply_markup=build_admin_confirm_keyboard(token, "Remove access"),
        parse_mode="Markdown",
    )


async def invite_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "You cannot create invites. Set USER_MANAGER_TELEGRAM_IDS or use an allowed account "
            "when USER_MANAGER is unset."
        )
        return
    if not ALLOWED_IDS:
        await update.message.reply_text(
            "Set ALLOWED_CHAT_IDS in .env first. Invites add users to the bot-managed file on top "
            "of that base allow-list."
        )
        return
    await maybe_send_id_once(update)
    args = list(context.args or [])
    redeem_only_uid: str | None = None
    if len(args) >= 2 and str(args[-2]).strip().lower() == "for":
        redeem_only_uid = normalize_tgid(str(args[-1]))
        if not redeem_only_uid:
            await update.message.reply_text(
                "Invalid Telegram user id after `for`.\n"
                "Usage: /invite [max_uses] [expiry] for <user_id>\n"
                "Examples: /invite for 123456789  |  /invite 10 7d for 123456789"
            )
            return
        args = args[:-2]
    max_uses = INVITE_DEFAULT_MAX_USES
    exp_hours: int | None = None
    if INVITE_DEFAULT_EXPIRE_HOURS > 0:
        exp_hours = INVITE_DEFAULT_EXPIRE_HOURS
    if len(args) >= 1:
        try:
            max_uses = max(1, min(INVITE_MAX_USES_CAP, int(args[0])))
        except ValueError:
            await update.message.reply_text(
                "Usage: /invite [max_uses] [expiry] [for <user_id>]\n"
                "Examples: /invite  |  /invite 10  |  /invite 10 7d  |  /invite 5 48h  |  "
                "/invite for 123456789  |  /invite 10 7d for 123456789"
            )
            return
    if len(args) >= 2:
        dh = parse_invite_duration_hours(args[1])
        if dh is None:
            await update.message.reply_text(
                "Invalid expiry. Use something like 7d (days) or 48h (hours)."
            )
            return
        exp_hours = dh
    now = int(time.time())
    expire_ts = None
    if exp_hours and exp_hours > 0:
        expire_ts = now + exp_hours * 3600
    creator = str(update.effective_user.id) if update.effective_user else ""
    tok, err = create_invite_record(
        max_uses, expire_ts, creator, redeem_only_uid=redeem_only_uid
    )
    if err or not tok:
        await update.message.reply_text(err or "Could not create invite.")
        return
    me = await context.bot.get_me()
    if not me.username:
        data = read_invites_state()
        inv = data.setdefault("invites", {})
        if isinstance(inv, dict):
            inv.pop(tok, None)
        write_invites_state(data)
        await update.message.reply_text(
            "This bot has no @username. Set one in @BotFather, then run /invite again."
        )
        return
    link = f"https://t.me/{me.username}?start={tok}"
    exp_note = ""
    if expire_ts:
        exp_note = f"\nExpires (server UTC): {datetime.utcfromtimestamp(expire_ts).strftime('%Y-%m-%d %H:%MZ')}"
    only_note = ""
    if redeem_only_uid:
        only_note = (
            f"\nThis link only works for Telegram user id {redeem_only_uid} "
            "(any other account sees “wrong account”)."
        )
    log_admin_action(update, "invite_create", "success", tok[:24])
    await update.message.reply_text(
        "Invite link created\n\n"
        f"{link}\n\n"
        "Share it with the person. They open it and tap Start - they're added.\n"
        f"Max joins: {max_uses}.{exp_note}{only_note}\n"
        f"Revoke early: /inviterevoke {tok[:12]}…"
    )


def format_invites_text() -> str:
    data = read_invites_state()
    inv = data.get("invites")
    if not isinstance(inv, dict) or not inv:
        return "No active invites."
    lines = [
        f"Active invites (max {INVITE_MAX_ACTIVE} total; token = full deep-link secret):",
    ]
    for k in sorted(
        inv.keys(),
        key=lambda x: (inv.get(x) or {}).get("created_ts", 0) if isinstance(inv.get(x), dict) else 0,
    ):
        rec = inv.get(k)
        if not isinstance(rec, dict):
            continue
        try:
            mu = max(1, int(rec.get("max_uses") or 1))
        except (TypeError, ValueError):
            mu = 1
        try:
            us = max(0, int(rec.get("used") or 0))
        except (TypeError, ValueError):
            us = 0
        ex = rec.get("expires_ts")
        exs = ""
        if ex is not None:
            try:
                exs = f" expires {datetime.utcfromtimestamp(int(ex)).strftime('%Y-%m-%d %H:%MZ')}"
            except (TypeError, ValueError, OSError):
                exs = ""
        short = f"{k[:8]}…{k[-4:]}" if len(k) > 14 else k
        ro_raw = rec.get("redeem_only_uid")
        ro_n = (
            normalize_tgid(str(ro_raw))
            if ro_raw is not None and str(ro_raw).strip()
            else None
        )
        ro_s = f" · personal→{ro_n}" if ro_n else ""
        lines.append(f"• {short} - used {us}/{mu}{exs}{ro_s}")
    body = "\n".join(lines)
    if len(body) > 4000:
        body = body[:3990] + "\n…(truncated)"
    return body


async def create_default_invite_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str:
    if not ALLOWED_IDS:
        return (
            "Set ALLOWED_CHAT_IDS in .env first. Invites add users to the bot-managed list "
            "on top of that base allow-list."
        )
    now = int(time.time())
    expire_ts = None
    if INVITE_DEFAULT_EXPIRE_HOURS > 0:
        expire_ts = now + INVITE_DEFAULT_EXPIRE_HOURS * 3600
    creator = str(update.effective_user.id) if update.effective_user else ""
    tok, err = create_invite_record(INVITE_DEFAULT_MAX_USES, expire_ts, creator)
    if err or not tok:
        return err or "Could not create invite."
    me = await context.bot.get_me()
    if not me.username:
        data = read_invites_state()
        inv = data.setdefault("invites", {})
        if isinstance(inv, dict):
            inv.pop(tok, None)
        write_invites_state(data)
        return "This bot has no @username. Set one in @BotFather, then create the invite again."
    link = f"https://t.me/{me.username}?start={tok}"
    exp_note = ""
    if expire_ts:
        exp_note = f"\nExpires (server UTC): {datetime.utcfromtimestamp(expire_ts).strftime('%Y-%m-%d %H:%MZ')}"
    log_admin_action(update, "invite_create", "success", tok[:24])
    return (
        "Invite link created\n\n"
        f"{link}\n\n"
        "Share it with the person. They open it and tap Start - they're added.\n"
        f"Max joins: {INVITE_DEFAULT_MAX_USES}.{exp_note}\n"
        f"Revoke early: /inviterevoke {tok[:12]}…"
    )


def format_admin_audit_summary(limit: int = 6) -> str:
    if not os.path.isfile(ADMIN_AUDIT_FILE):
        return "Audit summary\n\nNo admin audit file found yet."
    try:
        with open(ADMIN_AUDIT_FILE, "r", encoding="utf-8") as f:
            rows = [line.strip() for line in f if line.strip()]
    except OSError as exc:
        return f"Audit summary\n\nCould not read audit file: {exc}"
    if not rows:
        return "Audit summary\n\nNo admin actions recorded yet."
    lines = ["Audit summary", ""]
    for raw in rows[-limit:]:
        try:
            item = json.loads(raw)
        except json.JSONDecodeError:
            continue
        command = str(item.get("command") or "action")
        outcome = str(item.get("outcome") or "unknown")
        ts = str(item.get("ts") or "")
        user = str(item.get("user_id") or "")
        detail = str(item.get("details") or "")
        if len(detail) > 80:
            detail = detail[:77] + "..."
        lines.append(f"• {ts} · {command} · {outcome} · user {user}")
        if detail:
            lines.append(f"  {detail}")
    return "\n".join(lines)


async def invites_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Not authorized to list invites.")
        return
    await update.message.reply_text(format_invites_text())


async def inviterevoke_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Not authorized to revoke invites.")
        return
    arg = (context.args or [])
    if len(arg) != 1:
        await update.message.reply_text(
            "Usage: /inviterevoke <token_prefix>\n"
            "Use at least 8 hex characters copied from the invite URL (after start=)."
        )
        return
    code, detail = revoke_invite_by_prefix(arg[0])
    if code == 1:
        log_admin_action(update, "invite_revoke", "success", detail)
        await update.message.reply_text("OK - " + detail)
    elif code == -1:
        await update.message.reply_text(detail)
    elif code == -2:
        await update.message.reply_text(detail)
    else:
        await update.message.reply_text(detail)


async def inviteallow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Not authorized to clear invite blocks.")
        return
    arg = context.args or []
    if len(arg) != 1:
        await update.message.reply_text(
            "Usage: /inviteallow <telegram_user_id>\n"
            "Clears the post-/revoke block so they may redeem shared /invite links again "
            "(they must still not already be on the allow-list)."
        )
        return
    tid = normalize_tgid(arg[0])
    if not tid:
        await update.message.reply_text("Invalid Telegram user id.")
        return
    was_blocked = tid in read_invite_redeem_blocklist()
    remove_from_invite_redeem_blocklist(tid)
    if was_blocked:
        log_admin_action(update, "inviteallow", "success", tid)
        await update.message.reply_text(
            f"Cleared invite-redeem block for user id {tid}. "
            "They can use normal /invite deep links again (until another /revoke)."
        )
    else:
        await update.message.reply_text(
            f"User id {tid} was not on the invite-redeem block list (no change)."
        )


async def accesshelp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "Not authorized. Only invite/access managers can view /accesshelp."
        )
        return
    await update.message.reply_text(ACCESS_HELP_TEXT, parse_mode="Markdown")


async def accessdoc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send operator reference text file as a Telegram document."""
    if not update.message:
        return
    if not can_manage_allowed_users(update):
        await update.message.reply_text(
            "Not authorized. Only invite/disapprove managers can download this file "
            "(see USER_MANAGER_TELEGRAM_IDS / accesshelp)."
        )
        return
    if not os.path.isfile(ACCESS_DOC_FILE):
        await update.message.reply_text(
            f"File not found on this server:\n{ACCESS_DOC_FILE}\n\n"
            "Copy `ACCESS_AND_INVITES.txt` from the repo to that path (or set "
            "ECHO_DUB_ACCESS_DOC_PATH in .env), then try again."
        )
        return
    try:
        with open(ACCESS_DOC_FILE, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        await update.message.reply_text(f"Could not read access doc: {exc}")
        return
    doc = InputFile(obj=raw, filename="ACCESS_AND_INVITES.txt")
    await update.message.reply_document(
        document=doc,
        caption="EchoDub access & invites (operator reference).",
    )


async def build_selftest_report() -> str:
    """Run EchoDubBot health probes; return the Telegram report text."""
    checks: list[tuple[str, bool, str]] = []

    # Check core env for this bot process.
    has_token = bool(TOKEN)
    checks.append(("TELEGRAM_BOT_TOKEN present", has_token, "missing token"))
    checks.append(
        (
            "ALLOWED_CHAT_IDS configured",
            bool(ALLOWED_IDS),
            "empty allow-list (open access)",
        )
    )
    checks.append(
        (
            "FIREWORKS_API_KEY configured",
            bool(FIREWORKS_API_KEY),
            "missing FIREWORKS_API_KEY (intent classifier disabled)",
        )
    )

    # Check binaries on PATH.
    for cmd in ("music-fetch", "qobuz-search-json", "orpheus-search-json"):
        proc = await asyncio.create_subprocess_exec(
            "bash",
            "-lc",
            f"command -v {cmd}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await proc.communicate()
        ok = proc.returncode == 0 and bool(out.decode("utf-8", errors="replace").strip())
        checks.append((f"{cmd} on PATH", ok, f"{cmd} not found"))

    # Orpheus /dl helper (optional parallel path).
    proc = await asyncio.create_subprocess_exec(
        "bash",
        "-lc",
        "command -v music-orpheus-dl",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    orpheus_bin = proc.returncode == 0 and bool(
        out.decode("utf-8", errors="replace").strip()
    )
    checks.append(
        (
            "music-orpheus-dl on PATH",
            orpheus_bin,
            "music-orpheus-dl not found (/dl unavailable)",
        )
    )
    checks.append(
        (
            "ECHO_DUB_ORPHEUS_DL enabled",
            ORPHEUS_DL_ENABLED,
            "set to 0 ( /dl disabled )",
        )
    )

    # Spek spectrogram (optional; soft-fail in post-download when missing/disabled).
    proc = await asyncio.create_subprocess_exec(
        "bash",
        "-lc",
        "command -v spek-cli && command -v music-spek-spectrogram",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    spek_ok = proc.returncode == 0 and bool(
        out.decode("utf-8", errors="replace").strip()
    )
    spek_prefs = read_spek_prefs()
    checks.append(
        (
            "spek-cli + music-spek-spectrogram",
            spek_ok,
            "install scripts/vps-music/install-spek-cli.sh + deploy music-spek-spectrogram",
        )
    )
    checks.append(
        (
            f"Spek prefs ({spek_prefs['palette']}/{spek_prefs['size']})",
            bool(spek_prefs["enabled"]),
            "disabled in /settings → Spek…",
        )
    )

    # Check queue event-log readability.
    try:
        _active, _recent = await read_queue_status(limit_recent=2)
        checks.append(("event log readable", True, ""))
    except Exception as exc:  # noqa: BLE001
        checks.append(("event log readable", False, str(exc)))

    # Lightweight search smoke check.
    try:
        payload = await run_qobuz_search("Adele - Hello", offset=0, limit=1, kind="track")
        rows = payload.get("results", payload.get("tracks", [])) or []
        checks.append(("Qobuz search helper", len(rows) > 0, "no rows returned"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("Qobuz search helper", False, str(exc)))

    # Intent-classifier smoke check (best-effort; bot still works without it).
    intent_probe = classify_text_intent("show queue status")
    classifier_ok = bool(intent_probe and intent_probe.get("intent"))
    checks.append(
        (
            "Fireworks intent classifier",
            classifier_ok,
            (
                "not reachable/invalid response (falls back to legacy flow)"
                if FIREWORKS_API_KEY
                else "skipped (missing FIREWORKS_API_KEY)"
            ),
        )
    )

    passed = sum(1 for _, ok, _ in checks if ok)
    total = len(checks)
    lines = [f"🧪 Self-test: {passed}/{total} checks passed"]
    for name, ok, detail in checks:
        mark = "✅" if ok else "❌"
        line = f"- {mark} {name}"
        if not ok and detail:
            if len(detail) > 120:
                detail = detail[:117] + "..."
            line += f" ({detail})"
        lines.append(line)

    return "\n".join(lines)


async def selftest_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await maybe_send_id_once(update)
    if not can_manage_allowed_users(update):
        await update.message.reply_text("Managers only. Use /status for your own access card.")
        return

    await update.message.reply_text(await build_selftest_report())


def load_download_media_manifest(token: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{12}", token or ""):
        return None
    path = os.path.join(DL_MEDIA_DIR, f"{token}.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


async def safe_edit(message, text: str, **kwargs) -> bool:
    """Edit a Telegram message without crashing on an expired/deleted target."""
    try:
        await message.edit_text(text, **kwargs)
        return True
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return True
        return False
    except Exception:
        return False


async def edit_or_send(message, text: str, **kwargs) -> bool:
    """Edit in place; if that is impossible, send a fresh message."""
    if await safe_edit(message, text, **kwargs):
        return True
    try:
        await message.reply_text(text, **kwargs)
        return True
    except Exception:
        return False


async def _delete_message_later(message, seconds: int = 60) -> None:
    await asyncio.sleep(seconds)
    try:
        await message.delete()
    except Exception:
        pass


def _playlist_sessions_dir() -> str:
    os.makedirs(PLAYLIST_STATE_DIR, mode=0o700, exist_ok=True)
    return PLAYLIST_STATE_DIR


def save_playlist_session(
    playlist: playlist_converter.Playlist,
    chat_id: int | str,
    requester_id: int | str,
) -> str:
    directory = _playlist_sessions_dir()
    now = int(time.time())
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(path) > 7 * 24 * 3600:
                os.remove(path)
        except OSError:
            pass
    token = secrets.token_hex(6)
    payload = {
        "token": token,
        "created_at": now,
        "chat_id": str(chat_id),
        "requester_id": str(requester_id),
        "playlist": playlist.as_dict(),
        "qobuz": None,
    }
    path = os.path.join(directory, f"{token}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    os.chmod(path, 0o600)
    return token


def load_playlist_session(token: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{12}", token or ""):
        return None
    path = os.path.join(PLAYLIST_STATE_DIR, f"{token}.json")
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def save_playlist_payload(payload: dict) -> None:
    token = str(payload.get("token") or "")
    if not re.fullmatch(r"[0-9a-f]{12}", token):
        return
    os.makedirs(PLAYLIST_STATE_DIR, mode=0o700, exist_ok=True)
    path = os.path.join(PLAYLIST_STATE_DIR, f"{token}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    os.chmod(path, 0o600)


def save_playlist_qobuz(token: str, result: dict) -> None:
    payload = load_playlist_session(token)
    if not payload:
        return
    payload["qobuz"] = result
    save_playlist_payload(payload)


def _candidate_labels(track: playlist_converter.Track) -> list[str]:
    titles = [str(item.get("title") or "Unknown") for item in track.candidates[:4]]
    pending = []
    for candidate in track.candidates[:4]:
        title = str(candidate.get("title") or "Unknown")
        artist = str(candidate.get("artist") or "")
        label = f"{title} - {artist}" if titles.count(title) > 1 and artist else title
        pending.append((label, str(candidate.get("service") or "")))
    labels = []
    for label, service in pending:
        if labels.count(label) or sum(1 for other, _ in pending if other == label) > 1:
            label = f"{label} [{service.capitalize()}]"
        labels.append(label[:60])
    return labels


BACKGROUND_TASKS: set[asyncio.Task] = set()


def _background_done(task: asyncio.Task) -> None:
    BACKGROUND_TASKS.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc:
        print(f"background task failed: {type(exc).__name__}", flush=True)


def spawn_background(coro):
    """Keep a strong reference so asyncio does not garbage-collect the task."""
    task = asyncio.create_task(coro)
    BACKGROUND_TASKS.add(task)
    task.add_done_callback(_background_done)
    return task


def build_playlist_review(
    token: str, playlist: playlist_converter.Playlist
) -> tuple[str, InlineKeyboardMarkup | None, playlist_converter.Track | None]:
    pending = playlist_converter.uncertain_tracks(playlist)
    if not pending:
        return ("", None, None)
    track = pending[0]
    total = len(pending)
    text = (
        f"🔎 Review {total} uncertain track{'s' if total != 1 else ''}\n"
        f"Source: {track.artist} - {track.title}\n"
        "Pick the closest lossless match:"
    )
    labels = _candidate_labels(track)
    buttons = [
        InlineKeyboardButton(
            label or f"Candidate {index + 1}",
            callback_data=f"plc:{token}:{track.position}:{index}",
        )
        for index, label in enumerate(labels)
    ]
    rows = [[button] for button in buttons]
    return text, InlineKeyboardMarkup(rows), track


def playlist_from_session(payload: dict) -> playlist_converter.Playlist:
    data = payload.get("playlist") or {}
    tracks = [
        playlist_converter.Track(**track)
        for track in data.get("tracks", [])
        if isinstance(track, dict)
    ]
    return playlist_converter.Playlist(
        source=str(data.get("source") or ""),
        kind=str(data.get("kind") or ""),
        title=str(data.get("title") or "Playlist"),
        url=str(data.get("url") or ""),
        cover=str(data.get("cover") or ""),
        truncated=bool(data.get("truncated")),
        tracks=tracks,
    )


def build_playlist_keyboard(
    token: str, playlist: playlist_converter.Playlist | None = None
) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton("⬇️ Download all", callback_data=f"pl:dl:{token}")
    ]
    if playlist is None or playlist_converter.qobuz_tracks(playlist):
        row.append(
            InlineKeyboardButton(
                "🎧 Create Qobuz playlist", callback_data=f"pl:mk:{token}"
            )
        )
    return InlineKeyboardMarkup([row])


def build_playlist_summary(playlist: playlist_converter.Playlist) -> str:
    matched = sum(1 for track in playlist.tracks if track.match_status == "matched")
    uncertain = sum(1 for track in playlist.tracks if track.match_status == "uncertain")
    missing = len(playlist.tracks) - matched - uncertain
    counts = {
        service: sum(
            1
            for track in playlist.tracks
            if track.match_status == "matched" and track.target_service == service
        )
        for service in ("qobuz", "tidal", "deezer")
    }
    lines = [
        f"🎧 {playlist.title}",
        f"{playlist.source.capitalize()} · {len(playlist.tracks)} tracks",
        f"Matched {matched} · Qobuz {counts['qobuz']} · Tidal {counts['tidal']} · Deezer {counts['deezer']}",
        f"Uncertain {uncertain} · Missing {missing}",
    ]
    if playlist.truncated:
        lines.append("Source list was truncated; showing the first portion.")
    if not matched:
        lines.append("No confident Qobuz/Tidal/Deezer matches. Nothing will be added.")
    else:
        lines.append("Choose an action below. Uncertain tracks are excluded.")
    return "\n".join(lines)


async def queue_playlist_link(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    url: str,
    title: str = "",
) -> int:
    target = update.callback_query.message if update.callback_query else update.message
    if not target:
        return 1
    detected = playlist_converter.detect(url)
    if not detected:
        return 1
    status = await target.reply_text(
        f"🎧 {detected['source'].capitalize()} playlist · reading track list…"
    )

    async def run() -> None:
        loop = asyncio.get_running_loop()
        last_percent = {"value": -1}

        def progress(done: int, total: int) -> None:
            if not total:
                return
            percent = int(done * 100 / total)
            if done < total and percent < last_percent["value"] + 10:
                return
            last_percent["value"] = percent
            text = f"🎧 Matching tracks · {done}/{total}"
            async def _progress_edit():
                await safe_edit(status, text)
            try:
                asyncio.run_coroutine_threadsafe(_progress_edit(), loop)
            except RuntimeError:
                pass

        try:
            playlist = await asyncio.to_thread(
                playlist_converter.analyze, url, progress
            )
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            await safe_edit(status, f"❌ Playlist read failed.\n{detail[:300]}")
            return
        chat_id = update.effective_chat.id if update.effective_chat else ""
        requester = update.effective_user.id if update.effective_user else ""
        token = await asyncio.to_thread(
            save_playlist_session, playlist, chat_id, requester
        )
        payload = await asyncio.to_thread(load_playlist_session, token) or {}
        payload["summary_message_id"] = status.message_id
        await asyncio.to_thread(save_playlist_payload, payload)
        matched = sum(
            1 for track in playlist.tracks if track.match_status == "matched"
        )
        keyboard = build_playlist_keyboard(token, playlist) if matched else None
        if not await safe_edit(
            status, build_playlist_summary(playlist), reply_markup=keyboard
        ):
            return
        review_text, review_keyboard, _track = build_playlist_review(token, playlist)
        if review_text and review_keyboard is not None:
            review = await target.reply_text(
                review_text, reply_markup=review_keyboard
            )
            payload["review_message_id"] = review.message_id
            await asyncio.to_thread(save_playlist_payload, payload)

    async def guarded() -> None:
        try:
            await run()
        except Exception as exc:
            await safe_edit(status, f"❌ Playlist failed.\n{type(exc).__name__}")

    spawn_background(guarded())
    return 0


async def on_playlist_choice_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
):
    q = update.callback_query
    if not q:
        return
    match = PLAYLIST_CHOICE_RE.match((q.data or "").strip())
    if not match:
        await q.answer()
        return
    token, position_raw, candidate_raw = match.groups()
    payload = load_playlist_session(token)
    if not payload:
        await q.answer("This playlist session has expired.", show_alert=True)
        return
    requester = str(payload.get("requester_id") or "")
    user_id = str(update.effective_user.id) if update.effective_user else ""
    if requester and user_id and requester != user_id:
        await q.answer("This playlist belongs to someone else.", show_alert=True)
        return
    playlist = playlist_from_session(payload)
    track = playlist_converter.apply_choice(
        playlist, int(position_raw), int(candidate_raw)
    )
    if not track:
        await q.answer("That choice is no longer available.", show_alert=True)
        return
    payload["playlist"] = playlist.as_dict()
    try:
        save_playlist_payload(payload)
    except OSError:
        await q.answer("Could not save that match. Try again.", show_alert=True)
        return
    await q.answer("Match saved.")

    review_text, review_keyboard, _next_track = build_playlist_review(token, playlist)
    if review_text and review_keyboard is not None:
        try:
            await q.edit_message_text(review_text, reply_markup=review_keyboard)
        except Exception:
            pass
        return

    try:
        await q.edit_message_text("✅ Review complete. All uncertain tracks are resolved.")
    except Exception:
        pass
    summary_id = payload.get("summary_message_id")
    chat_id = payload.get("chat_id")
    if summary_id and chat_id:
        try:
            await context.bot.edit_message_text(
                chat_id=int(chat_id),
                message_id=int(summary_id),
                text=build_playlist_summary(playlist),
                reply_markup=build_playlist_keyboard(token, playlist),
            )
        except Exception:
            pass


async def queue_playlist_download(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    playlist: playlist_converter.Playlist,
    token: str,
    status,
) -> int:
    matched = playlist_converter.matched_tracks(playlist)
    if not matched:
        await status.edit_text("❌ No Qobuz, Tidal, or Deezer matches to download.")
        return 1
    tracks = [
        {
            "service": track.target_service,
            "url": track.target_url,
            "title": f"{track.artist} - {track.title}",
            "position": track.position,
        }
        for track in sorted(matched, key=lambda item: item.position)
        if track.target_url
    ]
    manifest_path = os.path.join(PLAYLIST_STATE_DIR, f"{token}.download.json")
    try:
        with open(manifest_path, "w", encoding="utf-8") as handle:
            json.dump({"tracks": tracks}, handle)
        os.chmod(manifest_path, 0o600)
    except OSError:
        await safe_edit(status, "❌ Could not save the playlist download manifest.")
        return 1

    env = subprocess_env_for_orpheus_dl(
        requester_chat_id=requester_chat_id_for_env(update)
    )
    env["ECHO_DUB_STATUS_MESSAGE_ID"] = str(status.message_id)
    env["ECHO_DUB_DELIVERY_ASK"] = "1"
    env["ECHO_DUB_DELIVERY_TOKEN"] = token
    env["ECHO_DUB_DELIVERY_DIR"] = PLAYLIST_DELIVERY_DIR
    if update.effective_user:
        env["ECHO_DUB_REQUESTER_USER_ID"] = str(update.effective_user.id)

    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/local/bin/music-playlist-dl",
            manifest_path,
            playlist.title,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=3600)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await safe_edit(status, "❌ Playlist download queue timed out.")
        return 1
    except OSError as exc:
        await safe_edit(status, f"❌ Could not start playlist download.\n{type(exc).__name__}")
        return 1
    if proc.returncode != 0:
        detail = (stdout + stderr).decode("utf-8", errors="replace").strip()
        await safe_edit(
            status,
            "❌ Playlist download failed."
            + (f"\n{detail[:200]}" if detail else ""),
        )
    return proc.returncode


async def on_playlist_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    match = PLAYLIST_CALLBACK_RE.match((q.data or "").strip())
    if not match:
        await q.answer()
        return
    action, token = match.groups()
    payload = load_playlist_session(token)
    if not payload:
        await q.answer("This playlist session has expired.", show_alert=True)
        return
    requester = str(payload.get("requester_id") or "")
    user_id = str(update.effective_user.id) if update.effective_user else ""
    if requester and user_id and requester != user_id:
        await q.answer("This playlist belongs to someone else.", show_alert=True)
        return
    playlist = playlist_from_session(payload)
    if not playlist_converter.matched_tracks(playlist):
        await q.answer("No confident Qobuz/Tidal/Deezer matches.", show_alert=True)
        return

    status = q.message
    result = payload.get("qobuz") or {}
    if action == "dl":
        await q.answer()
        await status.edit_text(
            f"⬇️ Downloading {len(playlist_converter.matched_tracks(playlist))} tracks"
        )
        await queue_playlist_download(update, context, playlist, token, status)
        return

    if not playlist_converter.qobuz_tracks(playlist):
        await q.answer("No Qobuz matches to create a playlist.", show_alert=True)
        return
    if not result.get("url"):
        try:
            await status.edit_text("🎧 Creating private Qobuz playlist…")
            result = await asyncio.to_thread(
                playlist_converter.create_qobuz_playlist,
                playlist,
                f"{playlist.title} · {playlist.source.capitalize()} → Qobuz",
            )
            save_playlist_qobuz(token, result)
            await q.answer()
        except Exception as exc:
            await q.answer("Qobuz playlist creation failed.", show_alert=True)
            await status.edit_text(f"❌ Qobuz playlist creation failed.\n{type(exc).__name__}")
            return
    else:
        await q.answer()

    await status.edit_text(
        f"🎧 {result.get('name') or playlist.title}\n"
        f"{result.get('tracks', 0)} Qobuz tracks · private\n{result['url']}",
        reply_markup=build_playlist_keyboard(token, playlist),
    )


def load_playlist_delivery(token: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{12}", token or ""):
        return None
    path = os.path.join(PLAYLIST_DELIVERY_DIR, f"{token}.json")
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    files = [item for item in payload.get("files") or [] if os.path.isfile(item)]
    if not files:
        return None
    payload["files"] = files
    return payload


async def _croc_store_file(file_path: str, token: str) -> tuple[str, str, str]:
    """Upload through the Boxd croc worker, then fall back to local croc."""
    if CROC_WORKER_URL:
        if not CROC_WORKER_SECRET:
            return "", "", "croc worker secret is not configured"

        async def croc_worker_attempt() -> tuple[int, str, str]:
            proc = await asyncio.create_subprocess_exec(
                "curl",
                "-sS",
                "--max-time",
                str(CROC_WORKER_TIMEOUT_SEC),
                "-X",
                "POST",
                "-H",
                f"X-Croc-Secret: {CROC_WORKER_SECRET}",
                "-H",
                f"X-Croc-Token: {token}",
                "-H",
                "Content-Type: application/octet-stream",
                "--data-binary",
                f"@{file_path}",
                f"{CROC_WORKER_URL}/store",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=CROC_WORKER_TIMEOUT_SEC + 60
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                return 124, "", ""
            return (
                proc.returncode or 0,
                stdout.decode("utf-8", errors="replace").strip(),
                stderr.decode("utf-8", errors="replace").strip(),
            )

        error = ""
        # The worker lives on a machine that sleeps between uses (wake on
        # demand). The first request wakes it via boxd HTTPS; if the proxy
        # blips during a cold wake, wait and retry once before falling back.
        for attempt in (1, 2):
            rc, body, detail = await croc_worker_attempt()
            if rc == 124:
                return "", "", "croc worker timed out"
            try:
                data = json.loads(body)
            except ValueError:
                data = {}
            if rc == 0 and data.get("ok"):
                browser = str(data.get("browser") or "")
                cli = str(data.get("cli") or "")
                if browser and cli:
                    return browser, cli, ""
            error = str(data.get("error") or detail or body or "croc worker failed")
            if attempt == 1 and error:
                await asyncio.sleep(10)
        if not CROC_WORKER_FALLBACK:
            return "", "", error[:500]
        print(f"croc worker failed, falling back locally: {error[:200]}", flush=True)

    log_dir = CROC_LOG_DIR
    os.makedirs(log_dir, mode=0o700, exist_ok=True)
    log_path = os.path.join(log_dir, f"croc-store-{token}.log")
    try:
        with open(log_path, "wb") as log_handle:
            proc = await asyncio.create_subprocess_exec(
                CROC_BIN,
                "--yes",
                "--ignore-stdin",
                "store",
                "--downloads",
                "3",
                "--expiration",
                "1d",
                file_path,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log_handle,
                stderr=asyncio.subprocess.STDOUT,
            )
            await asyncio.wait_for(proc.wait(), timeout=CROC_UPLOAD_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
        return "", "", "croc upload timed out"
    except OSError as exc:
        return "", "", type(exc).__name__
    try:
        with open(log_path, encoding="utf-8", errors="replace") as handle:
            output = handle.read()
    except OSError:
        output = ""
    browser, stored_token = _croc_store_links(output)
    if proc.returncode != 0 or not browser or not stored_token:
        return "", "", "croc upload failed"
    return browser, stored_token, ""


async def deliver_playlist_croc(status, delivery: dict) -> None:
    files = delivery.get("files") or []
    await asyncio.to_thread(fix_audio_metadata, files)
    token = str(delivery.get("token") or secrets.token_hex(6))
    title = str(delivery.get("title") or "EchoDub playlist")
    total = sum(os.path.getsize(path) for path in files if os.path.isfile(path))
    if total > 1024 * 1024 * 1024:
        await status.edit_text(
            "❌ This playlist is over 1 GB, which is larger than a single croc store."
        )
        return

    send_path = files[0]
    if len(files) > 1:
        await status.edit_text(f"📦 Zipping {len(files)} tracks…")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-") or "playlist"
        zip_dir = CROC_TMP_DIR
        os.makedirs(zip_dir, mode=0o700, exist_ok=True)
        send_path = os.path.join(zip_dir, f"{token}-{safe}.zip")

        def _zip() -> None:
            with zipfile.ZipFile(send_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for index, path in enumerate(files, 1):
                    zf.write(path, arcname=f"{index:02d} - {os.path.basename(path)}")

        await asyncio.to_thread(_zip)
        total = os.path.getsize(send_path)

    await status.edit_text(
        f"🔐 Encrypting and uploading {total / 1048576:.1f} MB to croc…"
    )
    browser, stored_token, error = await _croc_store_file(send_path, token)
    if error or not browser:
        await status.edit_text(
            f"❌ Croc upload failed.\n{error[:300] or 'unknown error'}"
        )
        return

    if len(files) > 1:
        try:
            os.remove(send_path)
        except OSError:
            pass

    label = os.path.basename(send_path) if len(files) == 1 else f"{len(files)} tracks"
    body = (
        f"🔐 {label}\n"
        f"{total / 1048576:.1f} MB · expires in 24 hours · 3 downloads\n\n"
        f"{browser}"
    )
    if stored_token:
        body += f"\n\nCLI token:\n{stored_token}"
    await edit_or_send(status, body)


def split_playlist_sizes(files: list[str]) -> tuple[list[str], list[str]]:
    """Split a delivery into Telegram-sized files and croc-only files."""
    small: list[str] = []
    oversize: list[str] = []
    for path in files:
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        (oversize if size > TELEGRAM_MAX_DOC_BYTES else small).append(path)
    return small, oversize


async def deliver_playlist_telegram(status, delivery: dict) -> None:
    files = delivery.get("files") or []
    small, oversize = split_playlist_sizes(files)
    token = str(delivery.get("token") or secrets.token_hex(6))
    marker = os.path.join(PLAYLIST_DELIVERY_DIR, f"{token}.marker")
    os.makedirs(PLAYLIST_DELIVERY_DIR, mode=0o700, exist_ok=True)

    notice = None
    if oversize:
        lines = [
            f"⚠️ {len(oversize)} track{'s' if len(oversize) != 1 else ''} "
            f"over Telegram's 50 MB limit.",
            "The rest will be sent here first; the over-limit "
            f"track{'s' if len(oversize) != 1 else ''} will go via croc at the end.",
            "",
        ]
        for path in oversize[:10]:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            lines.append(f"• {os.path.basename(path)} — {size / 1048576:.1f} MB")
        if len(oversize) > 10:
            lines.append(f"• +{len(oversize) - 10} more")
        try:
            notice = await status.reply_text("\n".join(lines))
        except Exception:
            notice = None

    if small:
        with open(marker, "w", encoding="utf-8"):
            pass
        await status.edit_text(f"📱 Sending {len(small)} tracks to Telegram…")
    else:
        await status.edit_text("📱 No tracks fit Telegram's 50 MB limit.")

    if small:
        env = subprocess_env_for_orpheus_dl(
            requester_chat_id=int(delivery["chat_id"])
            if str(delivery.get("chat_id") or "").lstrip("-").isdigit()
            else None
        )
        env["ECHO_DUB_TELEGRAM_CHAT_ID"] = str(delivery.get("chat_id") or "")
        env["ECHO_DUB_STATUS_MESSAGE_ID"] = str(status.message_id)
        env["ECHO_DUB_REQUESTER_USER_ID"] = str(delivery.get("requester_id") or "")
        env["ECHO_DUB_FILE_MANIFEST"] = os.path.join(
            PLAYLIST_DELIVERY_DIR, f"{token}.json"
        )
        env["ECHO_DUB_PREVIEW_AFTER_AIFF_DELETE"] = "0"
        env["SEND_DOWNLOAD_PREVIEW"] = "1"
        if oversize:
            env["ECHO_DUB_SKIP_OVERSIZE"] = "1"
        proc = await asyncio.create_subprocess_exec(
            "/usr/local/bin/music-telegram-post-download",
            "orpheus",
            "/srv/music",
            marker,
            str(delivery.get("title") or "EchoDub playlist"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=TELEGRAM_DELIVERY_TIMEOUT_SEC
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            await status.edit_text("❌ Telegram delivery timed out.")
            return
        finally:
            try:
                os.remove(marker)
            except OSError:
                pass
        if proc.returncode != 0:
            detail = (stdout + stderr).decode("utf-8", errors="replace").strip()
            await status.edit_text(
                "❌ Telegram delivery failed."
                + (f"\n{detail[-300:]}" if detail else "")
            )
        else:
            await edit_or_send(status, f"✅ Sent {len(small)} tracks to Telegram.")

    if oversize:
        croc_delivery = dict(delivery)
        croc_delivery["files"] = oversize
        croc_delivery["title"] = f"{delivery.get('title') or 'EchoDub playlist'} · over-limit"
        await deliver_playlist_croc(notice or status, croc_delivery)
        if notice is not None:
            await edit_or_send(
                status,
                f"✅ Telegram: {len(small)} track{'s' if len(small) != 1 else ''} · "
                f"croc: {len(oversize)} track{'s' if len(oversize) != 1 else ''}",
            )


async def on_playlist_delivery_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    match = PLAYLIST_DELIVERY_RE.match((q.data or "").strip())
    if not match:
        await q.answer()
        return
    action, token = match.groups()
    delivery = load_playlist_delivery(token)
    if not delivery:
        await q.answer("This delivery has expired.", show_alert=True)
        return
    requester = str(delivery.get("requester_id") or "")
    user_id = str(update.effective_user.id) if update.effective_user else ""
    if requester and user_id and requester != user_id:
        await q.answer("This playlist belongs to someone else.", show_alert=True)
        return
    await q.answer()
    try:
        if action == "z":
            await deliver_playlist_croc(q.message, delivery)
        else:
            await deliver_playlist_telegram(q.message, delivery)
    except Exception as exc:
        await edit_or_send(
            q.message, f"❌ Delivery failed.\n{type(exc).__name__}"
        )


def reset_inflight_croc_offers() -> None:
    """A bot restart kills croc children; make those offers retryable."""
    try:
        names = os.listdir(CROC_OFFER_DIR)
    except OSError:
        return
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(CROC_OFFER_DIR, name)
        try:
            with open(path, encoding="utf-8") as handle:
                offer = json.load(handle)
        except (OSError, ValueError):
            continue
        if offer.get("status") == "uploading":
            offer["status"] = "failed"
            try:
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(offer, handle)
                os.chmod(path, 0o600)
            except OSError:
                pass


def load_croc_offer(token: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{12}", token or ""):
        return None
    path = os.path.join(CROC_OFFER_DIR, f"{token}.json")
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def save_croc_offer(payload: dict) -> None:
    token = str(payload.get("token") or "")
    if not re.fullmatch(r"[0-9a-f]{12}", token):
        return
    try:
        os.makedirs(CROC_OFFER_DIR, mode=0o700, exist_ok=True)
        path = os.path.join(CROC_OFFER_DIR, f"{token}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.chmod(path, 0o600)
    except OSError:
        pass


def fix_audio_metadata(paths: list[str]) -> None:
    """Write missing embedded tags before a file goes to Telegram or croc."""
    if not os.access(MUSIC_TAG_FIX_BIN, os.X_OK):
        return
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            subprocess.run(
                [MUSIC_TAG_FIX_BIN, path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=180,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


def _croc_file_allowed(path: str) -> bool:
    try:
        real = os.path.realpath(path)
    except OSError:
        return False
    roots = ("/srv/music/", "/root/bots/echodubbot/")
    return os.path.isfile(real) and any(real.startswith(root) for root in roots)


def _croc_store_links(log_text: str) -> tuple[str, str]:
    browser = ""
    token = ""
    match = re.search(r"https?://[^\s/]+/s/[^\s]+", log_text)
    if match:
        browser = match.group(0).strip()
    match = re.search(r"croc-store-v1\.[^\s]+", log_text)
    if match:
        token = match.group(0).strip()
    return browser, token


async def on_croc_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    match = CROC_CALLBACK_RE.match((q.data or "").strip())
    if not match:
        await q.answer()
        return
    action, token = match.groups()
    offer = load_croc_offer(token)
    if not offer:
        await q.answer("This transfer offer has expired.", show_alert=True)
        return
    chat_id = str(offer.get("chat_id") or "")
    requester = str(offer.get("requester_id") or "")
    user_id = str(update.effective_user.id) if update.effective_user else ""
    if chat_id and update.effective_chat and str(update.effective_chat.id) != chat_id:
        await q.answer("This offer belongs to another chat.", show_alert=True)
        return
    if requester and user_id and requester != user_id:
        await q.answer("This offer belongs to someone else.", show_alert=True)
        return

    if action == "n":
        await q.answer("Skipped.")
        try:
            await q.edit_message_text(
                f"Okay - {offer.get('base')} is still on the server, but was not sent."
            )
        except Exception:
            pass
        return

    if offer.get("status") in {"uploading", "complete"}:
        await q.answer("This transfer was already started.", show_alert=True)
        return
    file_path = str(offer.get("file") or "")
    if not _croc_file_allowed(file_path):
        await q.answer("The file is no longer available.", show_alert=True)
        return
    if not CROC_WORKER_URL and not os.access(CROC_BIN, os.X_OK):
        await q.answer("croc is not installed on the server.", show_alert=True)
        return

    await asyncio.to_thread(fix_audio_metadata, [file_path])
    offer["status"] = "uploading"
    save_croc_offer(offer)
    await q.answer("Encrypting and uploading…")
    status = q.message
    try:
        await status.edit_text("🔐 Encrypting and uploading to croc…")
    except Exception:
        pass

    browser, stored_token, error = await _croc_store_file(file_path, token)
    if error or not browser or not stored_token:
        offer["status"] = "failed"
        save_croc_offer(offer)
        await status.edit_text(
            f"❌ croc upload failed.\n{error[:300] or 'unknown error'}"
        )
        return

    offer["status"] = "complete"
    offer["stored_link"] = browser
    offer["stored_token"] = stored_token
    save_croc_offer(offer)
    if offer.get("temp_zip"):
        try:
            os.remove(file_path)
        except OSError:
            pass
    await edit_or_send(
        status,
        "🔐 Encrypted croc link ready\n"
        f"{offer.get('base')} · {int(offer.get('size') or 0) / 1048576:.1f} MB\n\n"
        f"{browser}\n\n"
        "CLI token:\n"
        f"`{stored_token}`\n\n"
        "Expires in 24 hours · 3 verified downloads."
    )


async def on_download_media_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    match = DL_MEDIA_CALLBACK_RE.match((q.data or "").strip())
    if not match:
        await q.answer()
        return
    token, action = match.groups()
    manifest = load_download_media_manifest(token)
    if not manifest:
        await q.answer("This download has expired.", show_alert=True)
        return
    requester = str(manifest.get("requester_id") or "")
    user_id = str(update.effective_user.id) if update.effective_user else ""
    if requester and user_id and requester != user_id:
        await q.answer("This download belongs to someone else.", show_alert=True)
        return

    if action == "m":
        meta = str(manifest.get("meta") or "").strip()
        original = str(manifest.get("caption") or "").strip()
        if not meta:
            await q.answer("Metadata is unavailable.", show_alert=True)
            return
        await q.answer()
        current = (q.message.caption or "").strip() if q.message else ""
        new_caption = original if current == meta[:1024] else meta[:1024]
        try:
            await q.edit_message_caption(
                caption=new_caption,
                reply_markup=q.message.reply_markup if q.message else None,
            )
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await q.answer("Could not open metadata.", show_alert=True)
        return

    audio = str(manifest.get("audio") or "")
    base = str(manifest.get("base") or "track")
    if not audio or not os.path.isfile(audio):
        await q.answer("The audio file is no longer available.", show_alert=True)
        return
    helper = "/usr/local/bin/music-spek-spectrogram"
    if not os.access(helper, os.X_OK):
        await q.answer("Spectrogram helper is unavailable.", show_alert=True)
        return
    proc = None
    await q.answer("Generating spectrogram…")
    try:
        proc = await asyncio.create_subprocess_exec(
            helper,
            audio,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        spek_path = stdout.decode("utf-8", errors="replace").strip().splitlines()
        spek_path = spek_path[-1] if spek_path else ""
    except Exception:
        spek_path = ""
    if proc is None or proc.returncode != 0 or not spek_path or not os.path.isfile(spek_path):
        note = await q.message.reply_text("Could not generate the spectrogram.")
        spawn_background(_delete_message_later(note, 10))
        return
    try:
        with open(spek_path, "rb") as photo:
            sent = await q.message.reply_photo(
                photo=photo,
                caption=f"Spectrogram - {base}\nDisappears in 60 seconds.",
            )
        spawn_background(_delete_message_later(sent, 60))
    except Exception:
        note = await q.message.reply_text("Could not send the spectrogram.")
        spawn_background(_delete_message_later(note, 10))
    finally:
        try:
            os.remove(spek_path)
        except OSError:
            pass


async def on_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    data = (q.data or "").strip()

    if data == "home:show_id":
        await q.answer()
        chat_id = update.effective_chat.id if update.effective_chat else "unknown"
        user_id = update.effective_user.id if update.effective_user else "unknown"
        await q.message.reply_text(f"chat_id={chat_id} user_id={user_id}")
        return
    if data == "home:request_access":
        await q.answer()
        await q.message.reply_text(build_request_access_text(update))
        return
    if data == "home:invite":
        await q.answer()
        await q.message.reply_text(
            "Open the private invite link you were sent. It should look like "
            "`https://t.me/<bot>?start=<token>`. If it expired, request a new one.",
            parse_mode="Markdown",
        )
        return
    if data == "home:help_public":
        await q.answer()
        await q.message.reply_text(
            "EchoDubBot is invite-only. Send your Telegram ID to an EchoDub admin; "
            "they can verify you and send a private invite link. After access is granted, "
            "/start becomes your member home screen."
        )
        return

    if not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return

    async def _send_member_home() -> None:
        manager = can_manage_allowed_users(update)
        text = build_member_home_text(can_manage=manager)
        kb = build_member_home_keyboard(can_manage=manager)
        try:
            await q.edit_message_text(text=text, reply_markup=kb)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await q.message.reply_text(text, reply_markup=kb)

    if data in ("home:home", "home:start"):
        await q.answer()
        await _send_member_home()
        return
    if data == "home:admin":
        if not can_manage_allowed_users(update):
            await q.answer("Admin tools are managers only.", show_alert=True)
            return
        await q.answer()
        await q.message.reply_text(
            build_admin_panel_text(),
            reply_markup=build_admin_panel_keyboard(),
        )
        return
    await q.answer()
    if data == "home:queue":
        await send_queue_view(update, context, mode="all", edit=True)
        return
    if data in ("home:dl_help", "home:search"):
        await q.message.reply_text(
            build_dl_howto_text(),
            reply_markup=build_dl_howto_keyboard(),
        )
        return
    if data == "home:settings":
        await q.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return
    if data == "home:status":
        await q.message.reply_text(
            format_status_card(update),
            reply_markup=InlineKeyboardMarkup([build_home_nav_row()]),
        )
        return
    if data == "home:help_member":
        await q.message.reply_text(
            build_welcome_text(can_manage=can_manage_allowed_users(update)),
            reply_markup=clear_reply_keyboard(),
        )
        return

async def on_admin_panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    if not can_manage_allowed_users(update):
        await q.answer("Admin tools are managers only.", show_alert=True)
        return
    data = (q.data or "").strip()
    await q.answer()

    if data == "admin:create_invite":
        await q.message.reply_text(await create_default_invite_link(update, context))
        return
    if data == "admin:list_invites":
        await q.message.reply_text(format_invites_text())
        return
    if data == "admin:remove_access":
        context.chat_data["admin_awaiting"] = "remove_access"
        await q.message.reply_text(
            "Send the Telegram user id to remove next. "
            "For invite-managed users I will show a confirmation button. "
            "For .env bootstrap ids, I will point you to /envdisapprove."
        )
        return
    if data == "admin:access_model":
        await q.message.reply_text(ACCESS_HELP_TEXT, parse_mode="Markdown")
        return
    if data == "admin:selftest":
        await q.message.reply_text("Running health check…")
        report = await build_selftest_report()
        await q.message.reply_text(report)
        return
    if data == "admin:audit_summary":
        await q.message.reply_text(format_admin_audit_summary())
        return
    if data == "admin:clearqueue":
        token = register_pending_admin_action(context, "clearqueue")
        await q.message.reply_text(
            "Clear the queue (stop workers + mark active jobs cleared)?",
            reply_markup=build_admin_confirm_keyboard(token, "Clear"),
        )
        return
    if data == "admin:stop":
        token = register_pending_admin_action(context, "stop")
        await q.message.reply_text(
            "Stop workers and restart the bot?",
            reply_markup=build_admin_confirm_keyboard(token, "Stop"),
        )
        return


async def on_settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    if not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return

    data = (q.data or "").strip()
    if data == "spek:open":
        chat_id = update.effective_chat.id if update.effective_chat else None
        await q.answer()
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data == "spek:back":
        chat_id = update.effective_chat.id if update.effective_chat else None
        await q.answer()
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
        return
    if data in ("spek:on", "spek:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        spek = read_user_spek(chat_id) or read_spek_prefs()
        spek["enabled"] = (data == "spek:on")
        write_user_pref(chat_id, "spek", json.dumps(spek))
        await q.answer("Saved.")
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data.startswith("spek:pal:"):
        palette = data.split(":", 2)[2]
        if palette not in SPEK_PALETTES:
            await q.answer("Unknown palette.", show_alert=True)
            return
        chat_id = update.effective_chat.id if update.effective_chat else None
        spek = read_user_spek(chat_id) or read_spek_prefs()
        spek["palette"] = palette
        write_user_pref(chat_id, "spek", json.dumps(spek))
        await q.answer("Saved.")
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data in ("spek:log:on", "spek:log:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        spek = read_user_spek(chat_id) or read_spek_prefs()
        spek["log"] = (data == "spek:log:on")
        write_user_pref(chat_id, "spek", json.dumps(spek))
        await q.answer("Saved.")
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data in ("spek:roll:on", "spek:roll:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        spek = read_user_spek(chat_id) or read_spek_prefs()
        spek["rolloff"] = (data == "spek:roll:on")
        write_user_pref(chat_id, "spek", json.dumps(spek))
        await q.answer("Saved.")
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data in ("spek:sz:tg", "spek:sz:hi"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        spek = read_user_spek(chat_id) or read_spek_prefs()
        spek["size"] = data.rsplit(":", 1)[-1]
        write_user_pref(chat_id, "spek", json.dumps(spek))
        await q.answer("Saved.")
        await q.edit_message_text(
            text=spek_settings_body_text(chat_id),
            reply_markup=build_spek_settings_keyboard(chat_id),
        )
        return
    if data.startswith("login:"):
        if await handle_login_callback(update, context, data.split(":", 1)[1]):
            return
    if data.startswith("his:"):
        await handle_history_resend_callback(update, context, data.split(":", 1)[1])
        return
    if data.startswith("rty:"):
        await handle_retry_callback(update, context, data.split(":", 1)[1])
        return
    if data in ("conv:on", "conv:off"):
        if not read_devtools_pref():
            await q.answer(
                "Turn DevTools ON to change AIFF (legacy music-fetch only).",
                show_alert=True,
            )
            return
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_convert_pref(data == "conv:on")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
    elif data in ("prev:on", "prev:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_user_pref(chat_id, "preview", "1" if data == "prev:on" else "0")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
    elif data in ("lossy:on", "lossy:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_user_pref(chat_id, "lossy320", "1" if data == "lossy:on" else "0")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
    elif data in ("azip:on", "azip:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_user_pref(chat_id, "album_zip", "1" if data == "azip:on" else "0")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
    elif data in ("dfc:on", "dfc:off"):
        if not read_devtools_pref():
            await q.answer(
                "Turn DevTools ON to change delete-FLAC (legacy music-fetch only).",
                show_alert=True,
            )
            return
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_delete_flac_pref(data == "dfc:on")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
    elif data in ("devtools:on", "devtools:off"):
        chat_id = update.effective_chat.id if update.effective_chat else None
        write_devtools_pref(data == "devtools:on")
        await q.answer("Saved.")
        await q.edit_message_text(
            text=settings_body_text(chat_id),
            reply_markup=build_settings_keyboard(chat_id),
        )
        chat = update.effective_chat
        if chat and chat.type == "private":
            try:
                await sync_commands_for_private_chat(
                    context.application,
                    chat.id,
                    manager=can_manage_allowed_users(update),
                )
            except Exception:  # noqa: BLE001
                pass
    else:
        await q.answer()


async def on_orpheus_dl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tap a /dl catalog candidate button → queue Orpheus FLAC for that URL."""
    q = update.callback_query
    if not q:
        return
    if not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return
    if not ORPHEUS_DL_ENABLED:
        await q.answer("Orpheus /dl is disabled.", show_alert=True)
        return

    data = (q.data or "").strip()
    if not data.startswith("od:pick:"):
        await q.answer()
        return
    token = data[len("od:pick:") :].strip()
    prune_orpheus_pick_tokens()
    payload = _ORPHEUS_PICK_BY_TOKEN.get(token)
    if not payload:
        await q.answer("That pick expired. Run /dl search again.", show_alert=True)
        return
    chat_id = str(update.effective_chat.id) if update.effective_chat else ""
    if payload.get("chat_id") and chat_id and str(payload.get("chat_id")) != chat_id:
        await q.answer("That pick belongs to another chat.", show_alert=True)
        return
    url = (payload.get("url") or "").strip()
    if not url or not is_orpheus_dl_url(url):
        await q.answer("Invalid URL for this pick.", show_alert=True)
        _ORPHEUS_PICK_BY_TOKEN.pop(token, None)
        return

    title = (payload.get("title") or "").strip()
    service = (payload.get("service") or "").strip().capitalize() or "Orpheus"
    await q.answer(f"Queuing {service}…")
    _ORPHEUS_PICK_BY_TOKEN.pop(token, None)
    try:
        await q.edit_message_reply_markup(reply_markup=None)
    except BadRequest:
        pass
    await queue_lossless_dl(update, context, title=title, url=url)


async def on_search_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    if not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return

    data = (q.data or "").strip()
    now_ts = int(time.time())
    search_ts = int(context.chat_data.get("search_ts", 0))
    if search_ts and (now_ts - search_ts > SEARCH_SESSION_TTL_SEC):
        await q.answer("Search expired. Run /search again.", show_alert=True)
        return

    if data.startswith("qs:nav:"):
        await q.answer()
        parts = data.split(":")
        if len(parts) != 4:
            await q.answer("Invalid page.", show_alert=True)
            return
        _, _, session_id, offset_raw = parts
        try:
            offset = int(offset_raw)
        except ValueError:
            await q.answer("Invalid page.", show_alert=True)
            return
        if session_id != str(context.chat_data.get("search_session_id", "")):
            await q.answer("Search expired. Run /search again.", show_alert=True)
            return
        query = context.chat_data.get("search_query", "")
        kind = context.chat_data.get("search_kind", "all")
        total = int(context.chat_data.get("search_total", 0))
        if not query:
            await q.answer("Search expired. Run /search again.", show_alert=True)
            return
        if offset < 0:
            offset = 0
        if total > 0:
            max_offset = ((max(1, total) - 1) // SEARCH_PAGE_SIZE) * SEARCH_PAGE_SIZE
            offset = min(offset, max_offset)
        try:
            await send_search_results(
                update, context, query, offset=offset, callback_edit=True, kind=kind
            )
        except Exception as exc:  # noqa: BLE001
            await q.answer("Search failed.", show_alert=True)
            print(f"search callback failed: {type(exc).__name__}", flush=True)
            await q.message.reply_text("Search failed. Try again in a moment.")
        return

    if data.startswith("qs:flt:"):
        await q.answer()
        parts = data.split(":")
        if len(parts) != 5:
            await q.answer("Invalid filter.", show_alert=True)
            return
        _, _, session_id, kind, _ = parts
        if session_id != str(context.chat_data.get("search_session_id", "")):
            await q.answer("Search expired. Run /search again.", show_alert=True)
            return
        if kind not in {"all", "track", "album", "artist"}:
            await q.answer("Invalid filter.", show_alert=True)
            return
        query = context.chat_data.get("search_query", "")
        if not query:
            await q.answer("Search expired. Run /search again.", show_alert=True)
            return
        try:
            await send_search_results(
                update, context, query, offset=0, callback_edit=True, kind=kind
            )
        except Exception as exc:  # noqa: BLE001
            await q.answer("Search failed.", show_alert=True)
            print(f"search callback failed: {type(exc).__name__}", flush=True)
            await q.message.reply_text("Search failed. Try again in a moment.")
        return

    if data.startswith("qs:pick:"):
        parts = data.split(":")
        if len(parts) != 4:
            await q.answer("Invalid selection.", show_alert=True)
            return
        _, _, session_id, idx_raw = parts
        try:
            idx = int(idx_raw)
        except ValueError:
            await q.answer("Invalid selection.", show_alert=True)
            return
        if session_id != str(context.chat_data.get("search_session_id", "")):
            await q.answer("Selection expired. Search again.", show_alert=True)
            return
        tracks = context.chat_data.get("search_tracks", []) or []
        if idx < 0 or idx >= len(tracks):
            await q.answer("Selection expired. Search again.", show_alert=True)
            return
        pick = tracks[idx]
        url = (pick.get("url") or "").strip()
        if not url:
            await q.answer("No URL for this track.", show_alert=True)
            return
        kind = (pick.get("kind") or "track").strip().lower()
        if kind == "artist":
            title = f"Artist: {pick.get('artist', '').strip()}"
        elif kind == "album":
            title = f"Album: {pick.get('artist', '').strip()} - {pick.get('title', '').strip()}".strip(
                " -"
            )
        else:
            title = f"{pick.get('artist', '').strip()} - {pick.get('title', '').strip()}".strip(" -")
        token = f"{int(time.time())%100000:05d}-{idx}"
        tc = track_count_from_search_pick(pick)
        pending = {"token": token, "title": title, "url": url}
        if tc is not None:
            pending["track_count"] = tc
        context.chat_data["pending_pick"] = pending
        await q.answer("Selected.")
        count_hint = f"\n({tc} tracks)" if tc is not None and tc > 1 else ""
        await q.message.reply_text(
            f"Selected: {title}{count_hint}\nQueue this now?",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("✅ Confirm", callback_data=f"qs:ok:{token}"),
                        InlineKeyboardButton("❌ Cancel", callback_data=f"qs:cancel:{token}"),
                    ]
                ]
            ),
        )
        return

    if data.startswith("qs:sug:"):
        await q.answer()
        parts = data.split(":")
        if len(parts) != 4:
            await q.answer("Invalid suggestion.", show_alert=True)
            return
        _, _, session_id, idx_raw = parts
        if session_id != str(context.chat_data.get("search_session_id", "")):
            await q.answer("Search expired. Run /search again.", show_alert=True)
            return
        try:
            idx = int(idx_raw)
        except ValueError:
            await q.answer("Invalid suggestion.", show_alert=True)
            return
        suggestions = context.chat_data.get("search_suggestions", []) or []
        if idx < 0 or idx >= len(suggestions):
            await q.answer("Suggestion expired.", show_alert=True)
            return
        query = suggestions[idx]
        try:
            await send_search_results(
                update, context, query, offset=0, callback_edit=True, kind="all"
            )
        except Exception as exc:  # noqa: BLE001
            await q.answer("Search failed.", show_alert=True)
            print(f"search callback failed: {type(exc).__name__}", flush=True)
            await q.message.reply_text("Search failed. Try again in a moment.")
        return

    if data.startswith("qs:ok:"):
        await q.answer()
        token = data.split(":")[-1]
        pending = context.chat_data.get("pending_pick") or {}
        if token != str(pending.get("token", "")):
            await q.answer("Selection expired. Pick again.", show_alert=True)
            try:
                await q.edit_message_text(
                    text="⚠️ This confirm prompt expired. Search again and pick a track.",
                    reply_markup=None,
                )
            except BadRequest:
                pass
            return
        title = str(pending.get("title", "")).strip()
        url = str(pending.get("url", "")).strip()
        if not title or not url:
            await q.answer("Selection invalid. Pick again.", show_alert=True)
            try:
                await q.edit_message_text(
                    text="⚠️ Invalid selection. Run /search again.",
                    reply_markup=None,
                )
            except BadRequest:
                pass
            return
        tc_raw = pending.get("track_count")
        try:
            track_n = int(tc_raw) if tc_raw is not None else None
        except (TypeError, ValueError):
            track_n = None
        if track_n is not None and track_n < 1:
            track_n = None
        context.chat_data.pop("pending_pick", None)
        try:
            await q.edit_message_text(
                text=f"⏳ Queuing…\n{title}",
                reply_markup=None,
            )
        except BadRequest:
            pass
        rc = await queue_music_fetch(
            update, context, title=title, url=url, track_count=track_n
        )
        n_suffix = (
            f" ({track_n} tracks)"
            if rc == 0 and track_n is not None and track_n > 1
            else ""
        )
        summary = (
            f"✅ Queued (details below){n_suffix}\n{title}"
            if rc == 0
            else f"❌ Queue failed (exit {rc})\n{title}"
        )
        try:
            await q.edit_message_text(text=summary, reply_markup=None)
        except BadRequest:
            pass
        return

    if data.startswith("qs:cancel:"):
        await q.answer("Cancelled.")
        token = data.split(":")[-1]
        pending = context.chat_data.get("pending_pick") or {}
        pick_title = str(pending.get("title", "")).strip()
        if token == str(pending.get("token", "")):
            context.chat_data.pop("pending_pick", None)
            body = (
                f"❌ Cancelled - not queued.\n{pick_title}"
                if pick_title
                else "❌ Cancelled - not queued."
            )
        else:
            body = "ℹ️ This prompt was already used or expired. Buttons cleared."
        try:
            await q.edit_message_text(text=body, reply_markup=None)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                try:
                    await q.edit_message_reply_markup(reply_markup=None)
                except BadRequest:
                    pass
                await q.message.reply_text(body)
        return

    await q.answer()


async def on_quick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    if not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return
    data = (q.data or "").strip()
    if data.startswith("qc:queue:"):
        await q.answer()
        mode = data.split(":")[-1]
        if mode not in {"all", "active", "failed", "recent"}:
            await q.answer("Invalid queue filter.", show_alert=True)
            return
        await send_queue_view(update, context, mode=mode, edit=True)
        return
    if data == "qc:settings":
        await q.answer()
        await q.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return
    if data == "qc:searchhelp":
        await q.answer()
        await q.message.reply_text(
            build_dl_howto_text()
        )
        return
    if data == "qc:clearqueue":
        if not can_manage_allowed_users(update):
            await q.answer("Managers only.", show_alert=True)
            return
        await q.answer("Confirm clear queue.")
        token = register_pending_admin_action(context, "clearqueue")
        await q.message.reply_text(
            "Clear the queue (stop workers + mark active jobs cleared)?",
            reply_markup=build_admin_confirm_keyboard(token, "Clear"),
        )
        return
    if data == "qc:stopall":
        if not can_manage_allowed_users(update):
            await q.answer("Managers only.", show_alert=True)
            return
        await q.answer("Confirm stop.")
        token = register_pending_admin_action(context, "stop")
        await q.message.reply_text(
            "Stop workers and restart the bot?",
            reply_markup=build_admin_confirm_keyboard(token, "Stop"),
        )
        return
    await q.answer()


async def on_admin_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    data = (q.data or "").strip()
    parts = data.split(":")
    if len(parts) != 3:
        await q.answer("Invalid action.", show_alert=True)
        return
    _, mode, token = parts
    pending = context.chat_data.get("pending_admin_action") or {}
    if token != str(pending.get("token", "")):
        await q.answer("Action expired. Run command again.", show_alert=True)
        return
    action = str(pending.get("action") or "")
    manager_actions = {
        "disapprove",
        "envdisapprove",
        "clearqueue",
        "cleanup",
        "purge",
        "delete",
        "stop",
    }
    if action in manager_actions:
        if not can_manage_allowed_users(update):
            await q.answer("Not authorized.", show_alert=True)
            return
    elif not is_allowed(update):
        await q.answer("Not authorized.", show_alert=True)
        return
    payload = pending.get("payload") or {}
    if mode == "cancel":
        context.chat_data.pop("pending_admin_action", None)
        log_admin_action(update, action, "cancelled")
        await q.answer("Cancelled.")
        await q.message.reply_text("Cancelled.")
        return
    if mode != "ok":
        await q.answer("Invalid action.", show_alert=True)
        return

    context.chat_data.pop("pending_admin_action", None)
    await q.answer("Running…")
    ok = True
    msg = ""
    if action == "stop":
        ok = stop_workers_and_restart_bot()
        msg = (
            "Stopping workers and restarting bot…"
            if ok
            else "Failed to schedule stop/restart job on VPS."
        )
    elif action == "clearqueue":
        subprocess.run(
            [
                "/bin/bash",
                "-lc",
                "pkill -f '/usr/local/bin/music-run-download' || true; "
                "pkill -f '/usr/local/bin/music-job-wrapper' || true; "
                "pkill -f '/usr/local/bin/music-orpheus-dl' || true; "
                "pkill -f 'qobuz-dl -d /srv/music/qobuz dl' || true; "
                "pkill -f '/root/apps/tidalwave/src/index.js --url' || true; "
                "pkill -f '/root/apps/orpheusdl/orpheus.sh' || true",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        active, _recent = await read_queue_status(limit_recent=50)
        cleared = clear_active_queue_entries(active)
        msg = f"Cleared {cleared} active queue entr{'y' if cleared == 1 else 'ies'}."
    elif action == "cleanup":
        subprocess.run(
            [
                "/bin/bash",
                "-lc",
                "find /srv/music/logs -type f -name '*.log' -size 0 -delete 2>/dev/null || true; "
                "find /tmp -type f -name 'music-dl-marker.*' -mtime +1 -delete 2>/dev/null || true; "
                "find /srv/music/logs -type f -name '*.log-*' -mtime +14 -delete 2>/dev/null || true",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        msg = "Cleanup complete."
    elif action == "purge":
        ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
        backup = f"/root/music-automation/events.{ts}.bak.jsonl"
        subprocess.run(
            [
                "/bin/bash",
                "-lc",
                f"test -f /root/music-automation/events.jsonl && cp /root/music-automation/events.jsonl {backup} && : > /root/music-automation/events.jsonl || true",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        msg = f"Purged history (backup: {os.path.basename(backup)})."
    elif action == "delete":
        path = safe_music_delete_path(str(payload.get("path") or ""))
        if not path:
            ok = False
            msg = "Delete rejected: path outside /srv/music/"
        elif not os.path.exists(path):
            ok = False
            msg = "Delete skipped: path not found."
        else:
            try:
                subprocess.run(["/bin/rm", "-rf", path], check=True)
                msg = f"Deleted: {path}"
            except Exception as exc:  # noqa: BLE001
                ok = False
                msg = f"Delete failed: {exc}"
    elif action == "disapprove":
        tid = normalize_tgid(str(payload.get("tid") or ""))
        if not tid:
            ok = False
            msg = "Invalid id in pending action."
        else:
            cur = read_dynamic_allowed_ids()
            if tid not in cur:
                ok = False
                msg = f"{tid} is no longer in the bot-managed file (already removed?)."
            else:
                cur.discard(tid)
                write_dynamic_allowed_ids(cur)
                extra = ""
                if tid not in effective_allowed_ids():
                    add_to_invite_redeem_blocklist(tid)
                    extra = " They cannot use generic invite links again until a manager runs /inviteallow or /invite … for <their id>."
                msg = (
                    f"Removed {tid}. Effective allow-list size: {len(effective_allowed_ids())}."
                    f"{extra}"
                )
    elif action == "envdisapprove":
        tid = normalize_tgid(str(payload.get("tid") or ""))
        if not tid:
            ok = False
            msg = "Invalid id in pending action."
        else:
            ok_rm, detail = remove_id_from_dotenv_allowed_chat_ids(BOT_ENV_FILE, tid)
            if not ok_rm:
                ok, msg = False, detail
            else:
                add_to_invite_redeem_blocklist(tid)
                ok_rs = restart_bot_and_notify()
                if ok_rs:
                    ok, msg = True, detail + " Bot restart scheduled."
                else:
                    ok, msg = (
                        False,
                        detail
                        + " .env updated on disk; restart scheduling failed - run: sudo systemctl restart echodubbot",
                    )
    else:
        ok = False
        msg = "Unknown pending action."

    log_admin_action(update, action, "success" if ok else "failed", msg)
    await q.message.reply_text(("✅ " if ok else "❌ ") + msg)
    if action in ("clearqueue", "cleanup", "purge", "delete"):
        await send_queue_view(update, context, mode="all", edit=False)


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is not None and chat_id in PENDING_PASSWORD_AUTH:
        if await handle_password_auth(update, context, update.message.text):
            return

    await maybe_send_id_once(update)

    if not is_allowed(update):
        if update.effective_chat and update.effective_chat.type == "private":
            register_password_pending(update.effective_chat.id)
            await update.message.reply_text(
                PRIVATE_GATE_PROMPT,
                reply_markup=clear_reply_keyboard(),
            )
        else:
            await update.message.reply_text(
                build_public_start_text(),
                reply_markup=build_public_start_keyboard(),
            )
        return

    text = update.message.text.strip()
    # Some clients/users send escaped commands like \/refreshui.
    # Treat them as normal slash commands for resilience.
    if text.startswith("\\/"):
        text = text[1:]
    lowered = text.lower()
    if await handle_login_text(update, context, text):
        return
    if lowered == "/refreshui":
        await refreshui_cmd(update, context)
        return
    if lowered in ("/help", "/start"):
        await start(update, context)
        return
    if lowered == "/settings":
        await settings_cmd(update, context)
        return
    if lowered == "/queue":
        await queue_cmd(update, context)
        return
    if can_manage_allowed_users(update) and context.chat_data.get("admin_awaiting") == "remove_access":
        context.chat_data.pop("admin_awaiting", None)
        tid = normalize_tgid(text)
        if not tid:
            await update.message.reply_text(
                "That was not a valid numeric Telegram id. Tap Remove access in /admin to try again."
            )
            return
        cur = read_dynamic_allowed_ids()
        if tid in cur:
            token = register_pending_admin_action(context, "disapprove", {"tid": tid})
            await update.message.reply_text(
                f"Remove `{tid}` from the bot-managed allow-list?",
                reply_markup=build_admin_confirm_keyboard(token, "Remove access"),
                parse_mode="Markdown",
            )
            return
        if tid in ALLOWED_IDS:
            await update.message.reply_text(
                f"{tid} is a bootstrap .env id. Use /envdisapprove {tid} to remove it with confirmation and restart."
            )
            return
        await update.message.reply_text(f"{tid} is not in the current allow-list.")
        return
    quick_action = detect_quick_action(text)
    if quick_action == "settings":
        await update.message.reply_text(
            settings_body_text(),
            reply_markup=build_settings_keyboard(),
        )
        return
    if quick_action == "queue":
        await send_queue_view(update, context, mode="all", edit=False)
        return
    if quick_action == "searchhelp":
        await update.message.reply_text(
            build_dl_howto_text()
        )
        return
    if quick_action == "clearqueue":
        if not can_manage_allowed_users(update):
            await update.message.reply_text("Managers only. Use /queue to check progress.")
            return
        token = register_pending_admin_action(context, "clearqueue")
        await update.message.reply_text(
            "Clear the queue (stop workers + mark active jobs cleared)?",
            reply_markup=build_admin_confirm_keyboard(token, "Clear"),
        )
        return
    if quick_action == "stopall":
        if not can_manage_allowed_users(update):
            await update.message.reply_text("Managers only.")
            return
        token = register_pending_admin_action(context, "stop")
        await update.message.reply_text(
            "Stop workers and restart the bot?",
            reply_markup=build_admin_confirm_keyboard(token, "Stop"),
        )
        return

    if lowered in ("settings", "/settings"):
        await settings_cmd(update, context)
        return

    url, title = extract_url_and_title(text)
    if url and playlist_converter.detect(url):
        await queue_playlist_link(update, context, url, title=title)
        return
    if url and ORPHEUS_DL_ENABLED and is_spotify_url(url):
        if "/album/" in url.lower():
            await queue_any_link_dl(update, context, title=title, url=url)
        else:
            await queue_spotify_dl(update, context, title=title, url=url)
        return
    if url and ORPHEUS_DL_ENABLED and is_orpheus_dl_url(url):
        await queue_lossless_dl(update, context, title=title, url=url)
        return
    if url and ORPHEUS_DL_ENABLED:
        # Any pasted link (Bandcamp, Apple Music, YouTube, ...): resolve it to
        # Qobuz/Tidal/Deezer and return lossless when it exists there.
        await queue_any_link_dl(update, context, title=title, url=url)
        return
    if url and not INCO_API_KEY and not FIREWORKS_API_KEY:
        await queue_music_fetch(update, context, title=title, url=url)
        return

    # Use AI for natural language and as a fallback for unsupported links.
    intent = classify_text_intent(text)
    if intent:
        name = intent["intent"]
        if name == "queue_status":
            await send_queue_view(update, context, mode="all", edit=False)
            return
        if name == "account_status":
            await status_cmd(update, context)
            return
        if name == "settings":
            chat_id = update.effective_chat.id if update.effective_chat else None
            await update.message.reply_text(
                settings_body_text(chat_id),
                reply_markup=build_settings_keyboard(chat_id),
            )
            return
        if name == "search_help":
            await update.message.reply_text(
                build_dl_howto_text()
            )
            return
        if name == "clear_queue":
            if not can_manage_allowed_users(update):
                await update.message.reply_text(
                    "Managers only. Use /queue to check progress."
                )
                return
            token = register_pending_admin_action(context, "clearqueue")
            await update.message.reply_text(
                "Clear the queue (stop workers + mark active jobs cleared)?",
                reply_markup=build_admin_confirm_keyboard(token, "Clear"),
            )
            return
        if name == "stop_workers":
            if not can_manage_allowed_users(update):
                await update.message.reply_text("Managers only.")
                return
            token = register_pending_admin_action(context, "stop")
            await update.message.reply_text(
                "Stop workers and restart the bot?",
                reply_markup=build_admin_confirm_keyboard(token, "Stop"),
            )
            return
        if name == "help":
            await help_cmd(update, context)
            return

    if url and (
        not intent
        or intent["intent"] != "search_query"
        or not intent["normalized_query"]
    ):
        await queue_music_fetch(update, context, title=title, url=url)
        return

    query_for_search = text
    if intent and intent["intent"] == "search_query" and intent["normalized_query"]:
        query_for_search = intent["normalized_query"]
    try:
        await send_search_results(update, context, query_for_search, offset=0, kind="all")
    except Exception as exc:  # noqa: BLE001
        await update.message.reply_text(
            "Try /dl <url> or /dl \"Artist - Title\".\n"
            f"Search error: {exc}"
        )
    return


def normalize_command_name(raw: str) -> str:
    cmd = (raw or "").strip()
    if cmd.startswith("/"):
        cmd = cmd[1:]
    cmd = cmd.split("@", 1)[0]
    return cmd.lower()


def detect_quick_action(text: str) -> str | None:
    """Robust match for quick-action button text across emoji/style variants."""
    t = " ".join((text or "").strip().lower().split())
    if not t:
        return None
    if "clear queue" in t:
        return "clearqueue"
    if "stop workers" in t or ("stop" in t and "workers" in t):
        return "stopall"
    if (
        "how to dl" in t
        or "how to download" in t
        or "search help" in t
        or ("search" in t and "help" in t)
    ):
        return "searchhelp"
    if "settings" in t:
        return "settings"
    if "queue" in t:
        return "queue"
    return None


def classify_text_intent(text: str) -> dict | None:
    """
    Classify with Inco, falling back to Fireworks when Inco is not configured.
    Returns None on any failure so deterministic handling can continue.
    """
    if INCO_API_KEY and INCO_INTENT_MODEL:
        api_key, base_url, model = INCO_API_KEY, INCO_BASE_URL, INCO_INTENT_MODEL
    elif FIREWORKS_API_KEY and FIREWORKS_INTENT_MODEL:
        api_key, base_url, model = (
            FIREWORKS_API_KEY,
            FIREWORKS_BASE_URL,
            FIREWORKS_INTENT_MODEL,
        )
    else:
        return None
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        "response_format": {"type": "json_schema", "json_schema": INTENT_SCHEMA},
    }
    if api_key == INCO_API_KEY:
        payload["reasoning_effort"] = "low"
        payload["max_tokens"] = 300
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=INTENT_CLASSIFIER_TIMEOUT_SEC) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        outer = json.loads(body)
        content = outer["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        urllib.error.URLError,
        TimeoutError,
    ):
        return None
    intent = str(parsed.get("intent", "")).strip()
    normalized_query = str(parsed.get("normalized_query", "")).strip()
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    if intent not in {
        "queue_status",
        "account_status",
        "settings",
        "search_help",
        "clear_queue",
        "stop_workers",
        "help",
        "search_query",
        "unknown",
    }:
        return None
    return {
        "intent": intent,
        "normalized_query": normalized_query,
        "confidence": confidence,
    }


def suggest_commands(command_name: str) -> list[str]:
    if not command_name:
        return []
    prefix_matches = [cmd for cmd in KNOWN_COMMANDS if cmd.startswith(command_name)]
    fuzzy_matches = difflib.get_close_matches(command_name, KNOWN_COMMANDS, n=4, cutoff=0.45)
    merged: list[str] = []
    for cmd in prefix_matches + fuzzy_matches:
        if cmd not in merged:
            merged.append(cmd)
    return merged[:5]


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    token = update.message.text.strip().split(maxsplit=1)[0]
    command_name = normalize_command_name(token)
    suggestions = suggest_commands(command_name)
    if suggestions:
        suggested = "\n".join(f"/{cmd}" for cmd in suggestions)
        await update.message.reply_text(
            f"Unknown command: /{command_name}\nDid you mean:\n{suggested}"
        )
        return
    await update.message.reply_text("Unknown command. Use /help to see available commands.")


async def refreshui_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not is_allowed(update):
        await update.message.reply_text("Not authorized.")
        return
    manager = can_manage_allowed_users(update)
    try:
        await post_init(context.application)
        chat = update.effective_chat
        if chat and chat.type == "private":
            await sync_commands_for_private_chat(
                context.application, chat.id, manager=manager
            )
    except Exception as exc:  # noqa: BLE001
        await update.message.reply_text(
            f"Refresh failed: {exc}",
            reply_markup=clear_reply_keyboard(),
        )
        return
    await update.message.reply_text(
        "Menu refreshed. Sticky buttons cleared - use /queue, /dl, or /start. Send /help for the short guide.",
        reply_markup=clear_reply_keyboard(),
    )


async def post_init(application: Application) -> None:
    # Global default: compact member commands. Per-chat sync on /start adds manager items.
    commands = build_bot_command_list(manager=False, devtools=False)
    scopes = [
        BotCommandScopeDefault(),
        BotCommandScopeAllPrivateChats(),
        BotCommandScopeAllGroupChats(),
        BotCommandScopeAllChatAdministrators(),
    ]
    for scope in scopes:
        try:
            await application.bot.delete_my_commands(scope=scope)
            await application.bot.set_my_commands(commands, scope=scope)
        except Exception as exc:
            print(f"menu scope update failed: {type(exc).__name__}", flush=True)
    for raw_id in effective_allowed_ids():
        try:
            chat_id = int(raw_id)
        except ValueError:
            continue
        try:
            await application.bot.delete_my_commands(
                scope=BotCommandScopeChat(chat_id=chat_id)
            )
            # USER_MANAGER_IDS members get manager menu; others get member menu.
            # DevTools is per-VPS preference; when ON, expand to full operator list.
            is_manager = bool(USER_MANAGER_IDS) and str(chat_id) in USER_MANAGER_IDS
            await application.bot.set_my_commands(
                build_bot_command_list(manager=is_manager),
                scope=BotCommandScopeChat(chat_id=chat_id),
            )
            if chat_id > 0:
                await application.bot.set_chat_menu_button(
                    chat_id=chat_id, menu_button=MenuButtonCommands()
                )
        except Exception as exc:
            print(f"menu chat update failed: {type(exc).__name__}", flush=True)
    try:
        await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception as exc:
        print(f"menu button update failed: {type(exc).__name__}", flush=True)


async def main():
    reset_inflight_croc_offers()
    if not TOKEN:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN")

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("login", login_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_error_handler(on_bot_error)
    app.add_handler(CommandHandler("id", show_id))
    app.add_handler(CommandHandler("user", show_id))
    app.add_handler(CommandHandler("restart", restart_cmd))
    app.add_handler(CommandHandler("convert", convert_cmd))
    app.add_handler(CommandHandler("preview", preview_cmd))
    app.add_handler(CommandHandler("deleteflac", deleteflac_cmd))
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("dl", dl_cmd))
    app.add_handler(CommandHandler("queue", queue_cmd))
    app.add_handler(CommandHandler("clearqueue", clearqueue_cmd))
    app.add_handler(CommandHandler("cleanup", cleanup_cmd))
    app.add_handler(CommandHandler("purge", purge_cmd))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CommandHandler("disapprove", disapprove_cmd))
    app.add_handler(CommandHandler("envdisapprove", envdisapprove_cmd))
    app.add_handler(CommandHandler("revoke", disapprove_cmd))
    app.add_handler(CommandHandler("deauthorize", disapprove_cmd))
    app.add_handler(CommandHandler("invite", invite_cmd))
    app.add_handler(CommandHandler("inviteallow", inviteallow_cmd))
    app.add_handler(CommandHandler("invites", invites_cmd))
    app.add_handler(CommandHandler("inviterevoke", inviterevoke_cmd))
    app.add_handler(CommandHandler("accesshelp", accesshelp_cmd))
    app.add_handler(CommandHandler("accessdoc", accessdoc_cmd))
    app.add_handler(CommandHandler("selftest", selftest_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("refreshui", refreshui_cmd))
    app.add_handler(
        CallbackQueryHandler(
            on_settings_callback,
            pattern=(
                r"^(conv|prev|dfc|devtools):(on|off)$|"
                r"^spek:(open|back|on|off|pal:\w+|log:(on|off)|roll:(on|off)|sz:(tg|hi))$"
            ),
        )
    )
    app.add_handler(
        CallbackQueryHandler(on_orpheus_dl_callback, pattern=r"^od:pick:")
    )
    app.add_handler(
        CallbackQueryHandler(on_search_callback, pattern=r"^qs:(pick|nav|flt|sug|ok|cancel):")
    )
    app.add_handler(
        CallbackQueryHandler(on_download_media_callback, pattern=r"^dlm:")
    )
    app.add_handler(
        CallbackQueryHandler(on_croc_callback, pattern=r"^croc:")
    )
    app.add_handler(
        CallbackQueryHandler(on_playlist_delivery_callback, pattern=r"^pld:")
    )
    app.add_handler(
        CallbackQueryHandler(on_playlist_choice_callback, pattern=r"^plc:")
    )
    app.add_handler(
        CallbackQueryHandler(on_playlist_callback, pattern=r"^pl:")
    )
    app.add_handler(CallbackQueryHandler(on_home_callback, pattern=r"^home:"))
    app.add_handler(CallbackQueryHandler(on_admin_panel_callback, pattern=r"^admin:"))
    app.add_handler(CallbackQueryHandler(on_quick_callback, pattern=r"^qc:"))
    app.add_handler(CallbackQueryHandler(on_admin_confirm_callback, pattern=r"^adm:(ok|cancel):"))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
