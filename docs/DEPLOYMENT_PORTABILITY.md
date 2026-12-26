# Moving EchoDub off the current host

This document covers what the bot depends on, what must move, and what changes if EchoDub moves to another VPS, Railway, or Fly.io.

> **Read AGENTS.md first** — it is the canonical operator brief and lists every
> production gotcha (Tidal CloudFront WAF on `auth.tidal.com`, Orpheus settings
> key stripping, loginstorage rewrite behavior, one-poller rule, boxd proxy
> layout, and the current machine inventory). This document covers the generic
> portability mechanics; AGENTS.md covers what actually breaks in practice.

## Current production layout (as of 2026-12)

Two boxd machines in the `nyc` region, both on the operator's primary boxd
account:

- `echodub-bot2.nyc.boxd.sh` — bot poller (`echodubbot.service`), helpers in
  `/usr/local/bin`, Streamrip venv at `/root/apps/streamrip/.venv`, OrpheusDL
  framework at `/root/apps/orpheusdl` (bootstrapped from source, modules
  cloned with `--recurse-submodules`), never auto-suspends. GitHub Actions
  **self-hosted runner** runs here (labels `self-hosted, echodubbot2, boxd`);
  user `github` with passwordless sudo (`/etc/sudoers.d/github`).
- `echodub-croc2.nyc.boxd.sh` — croc-web (:9015, systemd `croc-web`), nginx
  (:9014, `/etc/nginx/conf.d/croc-web.conf`), upload worker (:8099,
  `echodub-croc-worker.service`, env `/etc/echodub-croc-worker.env`), hourly
  cleanup timer. Auto-suspends after 15 min; wakes on demand via boxd HTTPS.

Boxd proxies on the croc machine: default → 9014 (GUI),
`croc-files.*` → 9014 (store download links), `worker.*` → 8099 (upload API).

The **old** machines (`echodub-bot`, `echodub-croc` on the second boxd
account) were drained on 2026-12-26: bot service stopped + disabled, deploy
runner deregistered. Destroy them from that account's console when ready.

## Short answer

| Target | Difficulty | Expected effort | Main constraint |
|---|---|---|---|
| Another VPS / bare host | **Easy** | 1–2 hours | Install systemd, ffmpeg, Orpheus, Streamrip, helpers |
| Fly.io | **Moderate** | 1–2 days | Docker image + volume; one Telegram poller |
| Railway | **Moderate to hard** | 2–3 days | No systemd; ephemeral filesystem; volumes for music/state; long jobs |

The code itself is portable. The hard parts are **persistent credentials, persistent music/state, and the fact that only one process may poll Telegram**.

## Runtime inventory

### Services

- `echodubbot.service` — long-running Python Telegram poller.
- GitHub Actions self-hosted runner — optional; only deploys files and restarts the unit.
- OrpheusDL — Tidal (and fallback) downloader + interactive sessions.
- Streamrip — Qobuz downloader with its own config.
- Orpheus Tidal sessions and Streamrip Qobuz user token — both are credentials, not code.

### Executables / host dependencies

- Python 3.12 in `/root/bots/echodubbot/.venv`
- `ffmpeg` and `ffprobe`
- `spek-cli` at `/usr/local/bin/spek-cli` (spectrogram)
- `croc` v11+ at `/usr/local/bin/croc` (oversized-file delivery)
- `/usr/local/bin/music-*` helpers:
  - `music-orpheus-dl`
  - `music-streamrip-dl`
  - `music-playlist-dl`
  - `music-streamrip-validate`
  - `music-telegram-status`
  - `music-telegram-post-download`
  - `music-spek-spectrogram`
  - `music-run-download`
  - `music-convert-flac-aiff`
  - `orpheus-search-json`
  - `qobuz-search-json`
- Orpheus at `/root/apps/orpheusdl` with its own `.venv`
- Streamrip at `/root/apps/streamrip` with its own `.venv`

### Persistent state

| Path | Contents |
|---|---|
| `/root/bots/echodubbot/.env` | Telegram token, allow-list, feature flags, optional API keys |
| `/root/bots/echodubbot/dynamic_allowed_ids.txt` | Invite-managed access list |
| `/root/bots/echodubbot/invite_tokens.json` | Invite links |
| `/root/bots/echodubbot/quota_daily_starts.json` | Daily download quota |
| `/root/bots/echodubbot/admin_actions_audit.jsonl` | Admin audit trail |
| `/root/bots/echodubbot/send_download_preview.state` | Preview preference |
| `/root/bots/echodubbot/spek_prefs.json` | Spectrogram settings |
| `/root/bots/echodubbot/dl_media/` | Final-message metadata/spectrogram manifests |
| `/root/bots/echodubbot/playlist_sessions/` | Playlist matches and download manifests |
| `/root/bots/echodubbot/croc_offers/` | Pending oversized-file transfer offers |
| `/root/bots/echodubbot/playlist_cache.sqlite3` | 30-day playlist match cache |
| `/root/apps/orpheusdl/config/loginstorage.bin` | Orpheus Tidal/Qobuz sessions |
| `/root/.config/streamrip/config.toml` | Qobuz credentials and download settings |
| `/srv/music/` | Download staging, logs, spectrogram temp inputs |
| `/srv/music/logs/` | Job logs |

Losing `.env`, `loginstorage.bin`, or the Streamrip config means re-authenticating manually. Losing `/srv/music` only loses files that have already been delivered; it is not application state, but it can be several GB.

## Secrets and environment

Never commit the following. Move them through a protected transport and keep the destination file `0600`.

```text
TELEGRAM_BOT_TOKEN
ALLOWED_CHAT_IDS
USER_MANAGER_TELEGRAM_IDS
EXA_API_KEY
INCO_API_KEY / INCO_BASE_URL / INCO_INTENT_MODEL
FIREWORKS_API_KEY / FIREWORKS_BASE_URL
ECHO_DUB_* feature flags
ECHO_DUB_DEEZER_LOSSLESS=0
QOBUZ credentials (Streamrip config)
TIDAL sessions (Orpheus loginstorage)
```

The GitHub repository contains no credentials. A new host must receive them separately.

## Option 1 — another VPS (recommended)

This is the closest to a one-to-one migration.

1. Provision Ubuntu 22.04/24.04 with enough disk. Budget roughly:
   - **2–4 GB per downloaded album**, more for long DJ sets.
   - Separate volume if playlists of 50–100 tracks are common.
2. Install system packages:
   ```bash
   sudo apt update
   sudo apt install -y python3.12 python3.12-venv ffmpeg git curl
   sudo bash scripts/vps-music/install-croc-cli.sh
   ```
3. Recreate `/root/bots/echodubbot`, `/root/apps/orpheusdl`, `/root/apps/streamrip`, `/srv/music`.
4. Copy:
   - bot source and `.venv`
   - Orpheus directory including `config/loginstorage.bin`
   - Streamrip config
   - all persistent state listed above
   - `/usr/local/bin/music-*` helpers
5. Install the systemd unit, enable it, and start **one** poller:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now echodubbot
   systemctl is-active echodubbot
   ```
6. Smoke test before stopping the old host:
   ```bash
   /usr/local/bin/orpheus-search-json "Portway Iridium" track 3
   /root/bots/echodubbot/.venv/bin/python -c "import playlist_converter"
   sudo /usr/local/bin/music-streamrip-validate
   ```
7. Send a real track link, then a duplicate link, then a small playlist.
8. Stop the old poller before enabling the new one. Two pollers cause Telegram `409 Conflict` errors.

**Ease: high.** No code changes if paths are preserved. The only operational risk is copying authenticated sessions incorrectly.

## Option 2 — Railway

Railway can run the bot, but it is not a drop-in systemd host. Treat the bot as a **worker service**, not a web service.

### Required changes

1. Build a Docker image containing:
   - Python 3.12
   - ffmpeg/ffprobe
   - Orpheus and Streamrip virtualenvs
   - all `music-*` helpers copied to `/usr/local/bin`
   - `spek-cli` or the ffmpeg spectrogram fallback
2. Replace systemd with the container entrypoint:
   ```dockerfile
   CMD ["/root/bots/echodubbot/.venv/bin/python", "/root/bots/echodubbot/bot.py"]
   ```
3. Mount a Railway volume at a single persistent path, for example `/data`. Symlink or configure:
   - `/root/bots/echodubbot` state
   - `/root/.config/streamrip`
   - `/root/apps/orpheusdl/config`
   - `/srv/music`
4. Move secrets into Railway variables, not a baked image.
5. Set **exactly one replica**. Telegram polling and duplicate workers will conflict.
6. Do not use Railway's request-time serverless model for downloads. Downloads are long-running background processes; use an always-on worker.
7. Replace the self-hosted GitHub Actions deploy step with a Railway deploy or `railway up`.

### Railway risks

- Container filesystem is ephemeral without a volume.
- Volumes must be mounted before the bot starts; state written to an unmounted path disappears on redeploy.
- Process limits and idle policies can interrupt long playlist jobs.
- Orpheus may expect paths and system tools that are normally present on a VPS; verify inside the image, not just locally.
- Music storage can grow quickly and is billed as volume storage. Delete staging files after delivery or use object storage.

**Ease: moderate to hard.** Expect one to three days for a reliable first deploy, mostly Docker and volume work.

## Option 3 — Fly.io

Fly.io is a better fit than Railway for a long-running Telegram worker because Machines are designed to stay running and volumes are first-class.

### Required changes

1. Build the same Docker image described for Railway.
2. Create one Machine in one region with one volume, for example:
   ```bash
   fly volumes create echodub_data --size 20 --region iad
   ```
3. Mount the volume at `/data` and configure:
   - bot state directory
   - Streamrip config
   - Orpheus sessions
   - `/srv/music`
4. Disable auto-stop for the worker:
   ```toml
   [http_service]
     auto_stop_machines = false
     min_machines_running = 1
   ```
5. Run **one** Machine. Do not scale to two while Telegram polling is active.
6. Put secrets in `fly secrets set`.
7. Deploy with `fly deploy`; verify `fly logs` and the bot's `/status`.

### Fly.io risks

- A volume is tied to one region and one Machine unless you build replication.
- Growing `/srv/music` requires volume expansion.
- The container must include every downloader dependency; there is no host `apt` after deploy.
- Orpheus and Streamrip virtualenvs must be built inside the image or copied in a compatible base.

**Ease: moderate.** Roughly one to two days. Better than Railway for this workload because the process is expected to stay alive.

## Migration checklist

- [ ] Export `.env` and all credential/session files.
- [ ] Export state directories and `playlist_cache.sqlite3`.
- [ ] Record installed helper versions and paths.
- [ ] Provision the destination and persistent volume.
- [ ] Install ffmpeg, Python, Orpheus, Streamrip.
- [ ] **Orpheus bootstrap**: clone OrfiTeam/OrpheusDL core, then modules —
      `Dniel97/orpheusdl-tidal` **with `--recurse-submodules`** (empty
      `mqa_identifier_python` otherwise), `uhwot/orpheusdl-deezer`,
      `OrfiDev/orpheusdl-qobuz`; create `.venv`, install core + module
      requirements **+ `pycryptodomex`**.
- [ ] **Streamrip**: `pip install streamrip==2.1.0` in its own venv, then run
      `streamrip-waf-fix.py` (CloudFront WAF on `auth.tidal.com` — see
      AGENTS.md gotcha 1). Re-run after every streamrip reinstall.
- [ ] Restore credentials with `0600` permissions.
- [ ] Restore state and create required directories.
- [ ] `music-streamrip-validate` until sources are ready.
- [ ] Build the image or systemd unit (**`EnvironmentFile=` required**).
- [ ] Start **one** Telegram poller (stop the old one first).
- [ ] Test track download.
- [ ] Test duplicate download.
- [ ] Test metadata and spectrogram buttons.
- [ ] Test a small Spotify/Apple/SoundCloud/Bandcamp playlist.
- [ ] Verify Qobuz playlist creation.
- [ ] Test the croc leg: file >49 MB → GUI link (`/s/<code>` page 200) + CLI code.
- [ ] Deregister the old deploy runner; register the new one with the SAME
      label set only after the old is gone.
- [ ] Rotate any credentials exposed during migration.

### Migration scripts in this repo

`.github/workflows/migrate-package-state.yml` and
`migrate-package-orpheus.yml` are one-off `workflow_dispatch` helpers that
tar the persistent state (and the OrpheusDL framework) into 1-day artifacts
via the self-hosted runner on the OLD box — only useful while the old runner
is still registered. `migrate-stop-old-bot.yml` stops the old poller for
cutover. Delete them after the next migration is complete.

## Rollback

Keep the old host powered off but intact for at least one week. If the new host fails, stop the new service, start the old one, and restore the latest state files. Never run both pollers at once.

## What is hardest to move

1. **Interactive Orpheus sessions** — these are stored credentials, not regenerable from code.
2. **Persistent filesystem assumptions** — `/root/bots/echodubbot`, `/root/.config/streamrip`, `/srv/music`, and `/usr/local/bin`.
3. **Long-running background jobs** — serverless/request-scoped platforms interrupt them.
4. **Telegram single-poller rule** — one replica, always.
5. **Music storage growth** — plan retention or object storage before moving.

Everything else is ordinary Python and shell.
