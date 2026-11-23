# EchoDubBot — user guide

Day-to-day use in Telegram. No secrets or real Telegram IDs appear in this file — use **your** `/id` output on your server, never paste it into git.

## What the bot does

Downloads **FLAC** to your VPS via **Orpheus** (`/dl`), optionally sends you a Telegram preview (audio + spectrogram), and lets managers invite trusted people.

## Everyday member flow

1. Open the bot → **`/start`** (home buttons).
2. Download:
   - **Link:** `/dl https://tidal.com/…` or a Deezer link  
   - **Search:** `/dl "Artist - Title"`  
     Exact match → queues automatically (Tidal preferred if both hit).  
     Otherwise → tap a candidate button.
   - **Album:** `/dl "Artist - Album" album`
3. Watch progress: **`/queue`**.
4. Previews on/off: **`/settings`**.

If the ⋮ command list looks stale: **`/refreshui`**, or quit and reopen Telegram.

## Commands (member menu)

| Command | Purpose |
|---------|---------|
| `/start` | Home screen |
| `/dl` | Download FLAC (URL or Artist - Title) |
| `/queue` | Active / recent jobs |
| `/settings` | Preview + DevTools |
| `/status` | Access summary (your ids shown **only to you** in chat) |
| `/id` | Print chat/user id (keep private) |
| `/help` | Short guide |

Use the ⋮ menu or `/start` home buttons for Queue / How to DL. Clear / Stop live under `/admin` for managers.

## Managers (access, not streaming logins)

Telegram access is invite-first:

1. `/admin` → **Create invite**, or `/invite`
2. Share `https://t.me/<YourBot>?start=<token>`
3. Friend opens the link and taps Start

Other manager tools: `/invites`, `/inviterevoke`, `/disapprove`, `/selftest`.

Streaming service accounts (Tidal / Deezer for Orpheus) live in Orpheus config on the VPS — **not** in Telegram `/invite`. Do not put passwords or ARL tokens in chat history or in this repo.

## What `/settings` actually controls

| Toggle | Affects |
|--------|---------|
| **Preview** | Telegram audio + spek after `/dl` (and legacy downloads) |
| **Spek…** | Spectrogram palette, log/linear, rolloff, Telegram vs hi-res size |
| **DevTools** | Longer help + rare operator slash commands |
| **AIFF / Del FLAC** | Visible only with DevTools; **legacy music-fetch only** — `/dl` Orpheus always keeps FLAC |

## Tips

- Previews go only to the chat that queued the job.
- Prefer `/dl` over pasting bare links (paste-link uses the older music-fetch path).
- Never commit `.env`, bot tokens, Orpheus `loginstorage.bin`, or invite URLs with live tokens.

More detail: [README.md](../README.md), [ACCESS_AND_INVITES_ELI5.txt](../ACCESS_AND_INVITES_ELI5.txt).
