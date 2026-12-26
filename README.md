# EchoDubBot

Telegram bot for **trusted members** to download **FLAC** on a Linux VPS.

- **Primary path:** resolver → **Streamrip** on a verified Qobuz/Tidal/Deezer account; **Orpheus** fallback
- **Previews:** audio document + optional [spek-cli](https://github.com/SwagRGB/spek-cli) spectrogram (requester chat only)
- **Access:** invite-first allow-list (`/invite`, `/admin`)
- **Legacy (optional):** bare-link **music-fetch** → qobuz-dl / tidalwave, AIFF conversion (DevTools)

Repository: [github.com/dembow-ai/EchoDubBot](https://github.com/dembow-ai/EchoDubBot)

**Day-to-day Telegram guide:** [docs/USER_GUIDE.md](docs/USER_GUIDE.md)  
**Operator & agent brief (read first):** [AGENTS.md](AGENTS.md)  
**Access (plain language):** [ACCESS_AND_INVITES_ELI5.txt](ACCESS_AND_INVITES_ELI5.txt)  
**Access (operators):** [ACCESS_AND_INVITES.txt](ACCESS_AND_INVITES.txt)  
**Self-hosted deploy:** [docs/DEPLOY_SELF_HOSTED_RUNNER.md](docs/DEPLOY_SELF_HOSTED_RUNNER.md)

---

## Secrets & privacy (read this)

Never commit or paste into git / Issues / PR descriptions:

| Keep private | Where it belongs |
|--------------|------------------|
| `TELEGRAM_BOT_TOKEN` | VPS `/root/bots/echodubbot/.env` only |
| `ALLOWED_CHAT_IDS`, `USER_MANAGER_TELEGRAM_IDS` | Same `.env` (numeric ids — treat as sensitive) |
| Fireworks / other API keys | `.env` |
| Orpheus sessions (`loginstorage.bin`, ARL, passwords) | Orpheus `config/` on the VPS — not this repo |
| Invite deep links with live tokens | Share in Telegram privately; revoke when done |
| Real Telegram user/chat ids | Shown by `/id` **in your chat** — do not put them in README, commits, or screenshots you publish |

Docs here use placeholders only, e.g. `<YOUR_TELEGRAM_USER_ID>`, never real values.

Example `.env` shape (placeholders only):

```bash
TELEGRAM_BOT_TOKEN=<FROM_BOTFATHER>
ALLOWED_CHAT_IDS=<YOUR_TELEGRAM_USER_ID>
# Optional: restrict invite tools
# USER_MANAGER_TELEGRAM_IDS=<YOUR_TELEGRAM_USER_ID>
# ECHO_DUB_ORPHEUS_DL=1
# ECHO_DUB_SPEK=1
```

`.env` must stay in `.gitignore`. If a token leaks: BotFather → revoke API token; rotate Orpheus sessions as needed.

---

## For beginners: create your bot with BotFather

You only need the normal **Telegram** app. No coding is required for this part.

### 1. What you are making

A **bot** is a special Telegram account that runs your software on a **server**. People talk to the bot; your server downloads and replies. **BotFather** (`@BotFather`) creates bots.

### 2. Create a bot

1. Open **@BotFather** → `/newbot`
2. Pick a display name, then a username ending in `bot`
3. Save the **`TELEGRAM_BOT_TOKEN`** — treat it like a password (never commit it)
4. Open your bot’s `t.me/…` link and tap **Start**

### 3. Find your Telegram user id (to lock access)

A **user id** is a long number Telegram assigns (not your @username).

1. Temporarily leave `ALLOWED_CHAT_IDS` empty **only for a quick test**, or message the bot once it is live and use **`/id`**
2. Put **your** id(s) into the VPS `.env` as `ALLOWED_CHAT_IDS`
3. Restart the bot — do **not** publish that number

**Groups:** you need the **group chat id** (often negative). Use `/id` in the group after the bot can see messages.

### 4. Security reminder

- Empty `ALLOWED_CHAT_IDS` → anyone who finds the bot can queue work on **your** server  
- Never commit `.env`, tokens, or allow-list ids  

---

## Bot usage (quick)

| Action | How |
|--------|-----|
| Download | `/dl <url>` or `/dl "Artist - Title"` |
| Queue | `/queue` or `/start` → Queue |
| Preview / Spek palette & size | `/settings` → Spek… |
| Invite a friend | Managers: `/admin` → Create invite, or `/invite` |
| Refresh menus | `/refreshui` |

Member ⋮ menu: `start` · `dl` · `queue` · `settings` · `status` · `id` · `help`  
Managers also get invite / admin / `selftest`. DevTools ON unlocks rare operator commands.

**`/dl` notes**

- URL hosts for `/dl`: Tidal, Deezer, Qobuz (whichever pass `music-streamrip-validate`)
- **Any other music link works too** (Spotify album, Bandcamp track/album, Apple Music, YouTube, SoundCloud): `link_metadata.py` extracts artist/title keylessly (AI fallback via Inco/Fireworks), then the catalog search finds the lossless release on the three services
- **All three sources are checked per link** — Tidal, Qobuz, Deezer (via `orpheus-search-json` + Qobuz module); multi-source matches prefer **Tidal → Qobuz → Deezer**, single-source matches use that source
- Text search: exact normalized match auto-queues; else tap a result button (Tidal, Qobuz, Deezer)
- `/dl` is **lossless-or-nothing** by default; a `320 kbps` toggle in `/settings` (state: `allow_lossy_320.state`) opts into lossy, and lossy deliveries are labeled `· 320 kbps (lossy)`
- Delivery: ≤49 MB sent directly (sendAudio); >49 MB offered as an encrypted croc transfer with `[📦 Get file] [🔒 One-time code]` buttons

**`/login` notes**

- `/login` shows the per-source status card (`✅/❌`) with one-tap buttons; `/login -q` (Qobuz email+password), `/login -t` (Tidal OAuth device link), `/login -d` (Deezer ARL cookie)
- Credentials are typed in chat, **deleted immediately** by the bot, passed to `music-login` via env (never argv/logs), and validated with a real catalog search before the source flips to ready

**Access gate**

- Anyone not on the allow-list (arriving via invite link **or** by finding the bot) must send the access password before they are authorized (default `bonkdj`, override with `ECHO_DUB_JOIN_PASSWORD`)
- A pending invite token is stashed and redeemed only after the password is accepted; 5 wrong attempts → 10-minute lockout; `/disapprove`-revoked users cannot rejoin with the password

**Library index & `/history`**

- Every delivered file is registered in a sqlite index (`/root/bots/echodubbot/library.db`, via `music-library`): normalized artist/title, ISRC (from tags), source, path, original URL
- Dedup is **same-source by default and O(1)**: `find_existing_audio` consults the index first, filesystem scan only as fallback — a match in another provider's library is never a substitute for downloading
- `/history` lists the chat's recent downloads with `↗️ n` buttons; tapping re-queues the original URL through the normal chain (streamrip dedups → existing copy is offered for re-send)
- `music-library scan` bootstraps the index from existing `/srv/music` files; `music-library stats` shows per-source counts

**Pro handling**

- **Retry button**: download status messages carry `🔄 Retry` (callback `rty:`); pressing re-queues the exact same URL; tokens live 7 days in memory
- **Quality badge**: every delivery caption shows `FLAC · 24/96 · 78 MB` (codec/bit depth/rate via ffprobe + size); lossy is labeled `320 kbps (lossy)`
- **Per-user settings**: preview, 320 kbps, album zip and Spek knobs are per chat (sqlite `prefs` table); global state files remain the fallback. `/settings` shows and edits the *calling* chat's prefs
- **Album zip**: >10 tracks are zipped into one archive by default (≤49 MB sent directly, larger offered via croc); opt out per chat with `Album zip OFF`
- **Resolver cache**: `track_resolver.resolve` results are cached 6h per query (max 512 entries) so repeat pastes don't re-hit four public APIs
- **Error handler**: unhandled exceptions are logged with traceback and DM'd to `USER_MANAGER_TELEGRAM_IDS` (rate-limited to one message per error type per 5 min)

---

## Architecture

### Primary (resolved `/dl`)

```
Telegram → echodubbot_bot.py
         → text resolver + Tidal/Deezer catalog candidates
         → select a source verified by music-streamrip-validate
         → music-streamrip-dl → Streamrip (single downloader; creds imported from Orpheus)
         → music-telegram-post-download (+ optional spek PNG; lossy 320 deliveries are labeled)
         → music-event-log → /root/music-automation/events.jsonl  (/queue)
```

### Legacy (optional)

```
Paste Qobuz/Tidal URL or legacy /search
  → music-fetch → qobuz-fetch | tidal-fetch
  → music-run-download → qobuz-dl | tidalwave
  → optional AIFF / delete FLAC / preview
```

You host **Streamrip** at `/root/apps/streamrip` (credentials imported from Orpheus via `streamrip-import-orpheus-config`) and optionally music-fetch yourself. This repo supplies the bot + VPS helper scripts.

---

## What this repository contains

| Path | Purpose |
|------|---------|
| `scripts/echodubbot_bot.py` | Telegram bot: `/dl`, invites, queue, settings, compact UX |
| `scripts/vps-music/music-streamrip-dl` | Streamrip download worker (FLAC staging + event log + preview; single downloader) |
| `scripts/vps-music/orpheus-search-json` | Tidal + Deezer catalog search for text `/dl` |
| `scripts/vps-music/music-telegram-post-download` | Cover + audio + optional spek photo (requester chat) |
| `scripts/vps-music/music-spek-spectrogram` | spek-cli / ffmpeg spectrogram helper |
| `scripts/vps-music/install-spek-cli.sh` | Build spek-cli on the VPS (ARM64-friendly) |
| `scripts/vps-music/music-run-download` | Legacy music-fetch orchestrator |
| `scripts/vps-music/music-convert-flac-aiff` | Legacy FLAC→AIFF |
| `scripts/vps-music/qobuz-search-json` | Legacy `/search` helper |
| `scripts/echodubbot_watchdog.py` | Optional second bot for systemd watching |
| `docs/USER_GUIDE.md` | Member-facing usage |
| `docs/DEPLOY_SELF_HOSTED_RUNNER.md` | GitHub Actions on your VPS (Path B) |
| `ACCESS_AND_INVITES*.txt` | Invite / allow-list notes |
| `requirements.txt` | Bot Python deps |

---

## Simple install order

| Step | What |
|------|------|
| 1 | Create bot with BotFather; keep token private |
| 2 | Linux VPS with disk for music |
| 3 | Python 3.10+, ffmpeg, curl; install Orpheus under e.g. `/root/apps/orpheusdl` |
| 4 | Clone repo; `pip install -r requirements.txt` |
| 5 | Install helpers from `scripts/vps-music/` to `/usr/local/bin` (see below) |
| 6 | Create **`.env` on the VPS only** with token + allow-list placeholders filled with **your** ids |
| 7 | Deploy `echodubbot_bot.py` → `/root/bots/echodubbot/bot.py` + systemd |
| 8 | Auth Orpheus services on the VPS (GUI sync or local login) — never commit sessions |
| 9 | `/start` → `/dl` a short test track |

Optional: legacy **music-fetch** pipeline if you still want bare-link Qobuz/Tidal via qobuz-dl / tidalwave.

---

## Server prerequisites

| Component | Why |
|-----------|-----|
| Python 3.10+ | Bot |
| ffmpeg | Spek fallback / legacy AIFF |
| spek-cli | Spectrogram previews (`install-spek-cli.sh`) |
| OrpheusDL + modules | `/dl` downloads |
| curl, bash | Helpers |
| Disk under `/srv/music` | Staging FLACs + logs |

Legacy extras: `qobuz-dl`, tidalwave/Node, `music-fetch` / `music-job-wrapper` / `music-event-log` (you maintain those).

---

## Bot configuration

Path: **`/root/bots/echodubbot/.env`** (never committed).

| Variable | Required | Meaning |
|----------|----------|---------|
| `TELEGRAM_BOT_TOKEN` | Yes | From BotFather |
| `ALLOWED_CHAT_IDS` | Strongly recommended | Bootstrap user/chat ids |
| `USER_MANAGER_TELEGRAM_IDS` | Optional | Who may run invite / disapprove / selftest |
| `ECHO_DUB_ORPHEUS_DL` | Optional | `0` disables `/dl` (default on if unset/1) |
| `ECHO_DUB_SPEK` | Optional | `0` disables spectrograms (default on; also `/settings` → Spek…) |
| `ECHO_DUB_SPEK_PALETTE` / `_LOG` / `_ROLLOFF` / `_WIDTH` / `_HEIGHT` | Optional | Defaults until `spek_prefs.json` is set from Spek… |
| `INCO_API_KEY` | Optional | AI routing for natural language and unsupported links |
| `INCO_INTENT_MODEL` | Optional | Defaults to `glm-5.3-flash` with low reasoning effort |
| `FIREWORKS_API_KEY` | Optional | Fallback AI provider when Inco is unset |

State files under `/root/bots/echodubbot/*.state` override some toggles from Telegram `/settings`.

**Per-job targeting:** the bot sets `ECHO_DUB_TELEGRAM_CHAT_ID` so previews go only to the requester. Do not broadcast unless you intentionally set `ECHO_DUB_TELEGRAM_BROADCAST_ALL=1` for a manual shell run.

---

## Deploying helpers on the VPS

```bash
sudo install -m 0755 scripts/vps-music/music-orpheus-dl /usr/local/bin/music-orpheus-dl
sudo install -m 0755 scripts/vps-music/orpheus-search-json /usr/local/bin/orpheus-search-json
sudo install -m 0755 scripts/vps-music/music-telegram-post-download /usr/local/bin/music-telegram-post-download
sudo install -m 0755 scripts/vps-music/music-spek-spectrogram /usr/local/bin/music-spek-spectrogram
sudo install -m 0755 scripts/vps-music/music-run-download /usr/local/bin/music-run-download
sudo install -m 0755 scripts/vps-music/music-convert-flac-aiff /usr/local/bin/music-convert-flac-aiff
sudo install -m 0755 scripts/vps-music/qobuz-search-json /usr/local/bin/qobuz-search-json
# One-time: bash scripts/vps-music/install-spek-cli.sh
```

Self-hosted Actions deploy (Path B) installs the current set when you push `scripts/echodubbot_bot.py` or listed helpers — see [docs/DEPLOY_SELF_HOSTED_RUNNER.md](docs/DEPLOY_SELF_HOSTED_RUNNER.md). Prefer Path B if you want to avoid GitHub-hosted runner minutes.

SSH-based deploy workflow: `.github/workflows/deploy-echodubbot.yml` (use **one** path only to avoid double deploys).

---

## Deploying the bot service

```bash
sudo mkdir -p /root/bots/echodubbot
sudo install -m 0644 scripts/echodubbot_bot.py /root/bots/echodubbot/bot.py
# Create .env on the server only — never from a committed file
```

Example systemd unit:

```ini
[Unit]
Description=EchoDub Telegram bot
After=network-online.target

[Service]
Type=simple
EnvironmentFile=/root/bots/echodubbot/.env
WorkingDirectory=/root/bots/echodubbot
ExecStart=/usr/bin/python3 /root/bots/echodubbot/bot.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now echodubbot
```

Managers: `/selftest` for a quick PATH / Orpheus helper check.

---

## Watchdog bot (optional)

Separate BotFather bot that watches `echodubbot.service`. See older notes in git history / `scripts/echodubbot_watchdog.py`. Use placeholders only in its `.env` (`WATCHDOG_ALLOWED_CHAT_IDS=<YOUR_TELEGRAM_USER_ID>`).

---

## Local clone (dev)

```bash
git clone https://github.com/dembow-ai/EchoDubBot.git
cd EchoDubBot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 -m unittest discover -s tests -q
```

---

## License

Add a `LICENSE` file if you publish under specific terms; this README does not impose one.

Respect Telegram ToS and streaming-service terms in your jurisdiction.
