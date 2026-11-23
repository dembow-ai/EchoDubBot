# Oversized file delivery with croc

Telegram Bot API uploads stop at about **50 MB**. When a lossless file is larger, EchoDub now offers an encrypted **croc** transfer instead of silently failing.

## Flow

1. The download completes normally.
2. `music-telegram-post-download` checks the file size.
3. If the file is under 49 MB, it behaves exactly as before.
4. If the file is over 49 MB, it creates an offer:
   ```text
   ⚠️ Portway - Supercharger.flac is 56.1 MB.
   Telegram's bot upload limit is 49 MB.

   I can upload an encrypted copy to croc and send you a download link.
   The link expires in 24 hours.

   [🔐 Send via croc] [Not now]
   ```
5. Tapping **Send via croc** runs `croc store` on the server.
   - A single oversized file is uploaded as-is.
   - Two or more oversized files from the same job are collected into one `.zip` first.
   - The temporary zip is removed after a successful upload.
6. The message is replaced with:
   - a `https://getcroc.com/s/...#v1...` browser link (the file, or one zip containing the batch)
   - a `croc-store-v1...` CLI token
   - the file size and 24-hour/3-download limit

No sender process has to remain alive. The encrypted copy is stored by the croc service.

## Why `croc store` instead of `croc send`

`croc send` streams from the bot process and requires the sender to stay running while the user downloads. The getcroc web receiver can fail on streamed transfers with:

```text
input data is corrupted: invalid stored block lengths
```

`croc store` uploads once, returns a persistent browser link, and avoids that streaming path. It also survives a bot restart.

## Security properties

- Files are encrypted client-side before upload.
- The browser link contains the decryption key in the URL fragment; the fragment is not sent to the relay.
- Links expire after **24 hours**.
- Each stored link permits **3 verified downloads** by default.
- The bot only offers files under `/srv/music/` or `/root/bots/echodubbot/`.
- Offer state is stored under `/root/bots/echodubbot/croc_offers/` with `0600` permissions and expires after 48 hours.
- Anyone with the full link/token can download until the limit is reached. Treat it as a secret.

## Host setup

Install croc v11+:

```bash
curl -fsSL https://github.com/schollz/croc/releases/download/v11.6.6/croc_v11.6.6_Linux-64bit.tar.gz \
  -o /tmp/croc.tgz
tar -xzf /tmp/croc.tgz -C /tmp
sudo install -m 0755 /tmp/croc /usr/local/bin/croc
croc --version
```

Environment:

```text
ECHO_DUB_CROC_BIN=/usr/local/bin/croc
ECHO_DUB_CROC_OFFER_DIR=/root/bots/echodubbot/croc_offers
ECHO_DUB_CROC_LOG_DIR=/srv/music/logs
```

## Testing

Raw store:

```bash
croc --yes --ignore-stdin store --downloads 3 --expiration 1d /path/file.flac
```

The output contains a browser link and a CLI token. Verify the CLI token:

```bash
croc --yes --out /tmp/croc-test '<croc-store-v1... token>'
```

Trigger an offer without waiting for a new download:

```bash
marker=$(mktemp /srv/music/marker.XXXXXX)
sleep 1
touch "/srv/music/orpheus/Portway - Supercharger.flac"
ECHO_DUB_TELEGRAM_CHAT_ID=<chat-id> \
ECHO_DUB_REQUESTER_USER_ID=<user-id> \
/usr/local/bin/music-telegram-post-download \
  orpheus /srv/music "$marker" "Portway — Supercharger"
rm -f "$marker"
```

## Operational notes

- Upload time depends on file size and server upload bandwidth. A 60 MB FLAC usually takes seconds to a minute.
- The offer callback must come from the chat and user that received the file.
- If croc is missing, the bot keeps the file on the server and reports that the transfer helper is unavailable.
- Do not paste stored links into public chats; they are bearer links for the encrypted file.


## Playlist delivery choice

A playlist download no longer starts sending files immediately. When the download finishes, the bot posts:

```text
✅ Downloaded 12 tracks · 640.2 MB

How do you want them delivered?

[📦 Zip + croc] [📱 Telegram]
```

- **Zip + croc** creates one zip (or sends a single track as-is), uploads it with `croc store`, and returns the browser link and CLI token.
- **Telegram** sends the tracks individually with the normal metadata card and buttons. Any file over 49 MB falls back to the existing per-file croc offer.
- Delivery manifests live under `/root/bots/echodubbot/playlist_deliveries/` and expire after 48 hours.


## Dedicated Boxd croc worker and self-hosted `croc-web`

Croc uploads run on a separate Boxd machine named `echodub-croc`, not on the Telegram bot host. The bot posts the file to the worker's private HTTPS endpoint; the worker runs `croc store` and returns the link.

The public getcroc.com store is **not** used for uploads: its stored-upload endpoint closes large uploads after about **5 minutes**, which breaks a 56 MB FLAC on a slow VM. The worker runs its own `croc-web` store with a 30-minute upload window and local loopback upload.

Public store:

```text
https://croc-files.echodub-croc.nyc.boxd.sh
```

Bot settings:

```text
ECHO_DUB_CROC_WORKER_URL=https://echodub-croc.echodub-croc.nyc.boxd.sh
ECHO_DUB_CROC_WORKER_SECRET=<64 hex chars>
ECHO_DUB_CROC_WORKER_TIMEOUT=1800
ECHO_DUB_CROC_WORKER_FALLBACK=1
```

Worker settings in `/etc/echodub-croc-worker.env`:

```text
ECHO_DUB_CROC_WORKER_SECRET=<64 hex chars>
ECHO_DUB_CROC_STORE_URL=http://127.0.0.1:9014
ECHO_DUB_CROC_STORE_PUBLIC_URL=https://croc-files.echodub-croc.nyc.boxd.sh
```

The worker uploads to `127.0.0.1:9014`, then rewrites the browser link and the `croc-store-v1` token origin to the public HTTPS host. This keeps the large upload local and avoids the proxy request timeout.

`croc-web` listens on loopback `9015`; nginx listens on `9014` so it can patch the browser bundle. The patch falls back to croc's in-memory downloader when Telegram's in-app browser blocks the File System Access directory picker, instead of reporting `Transfer refused`.

`croc-web` service (worker):

```bash
sudo install -d -o boxd -g boxd -m 0700 /var/lib/croc-store
/opt/croc-web/croc-web \
  --bind 127.0.0.1:9015 \
  --store-dir /var/lib/croc-store \
  --store-max-transfer 1GiB \
  --store-quota 5GiB \
  --store-min-free 1GiB \
  --store-downloads 3 \
  --store-max-expiration 2w \
  --store-create-rate 60 \
  --store-active-uploads 4 \
  --store-upload-timeout 30m \
  croc-files.echodub-croc.nyc.boxd.sh
```

nginx config: `scripts/vps-music/croc-web-nginx.conf`

Worker files:

- `scripts/vps-music/echodub-croc-worker.py`
- `scripts/vps-music/echodub-croc-worker.service`
- `scripts/vps-music/croc-web.service`
- `scripts/vps-music/croc-web-nginx.conf`
- `croc-web.service`, `nginx`, and `/opt/croc-web/croc-web`
- `/etc/echodub-croc-worker.env` with `ECHO_DUB_CROC_WORKER_SECRET`

The worker endpoint is `POST /store` with `X-Croc-Secret`, `X-Croc-Token`, and the raw file body. It rejects files over 1 GB and removes the temporary copy after a successful upload. If the worker is unavailable, the bot falls back to local `croc store` unless `ECHO_DUB_CROC_WORKER_FALLBACK=0`.

If the bot restarts during an upload, pending offers are marked failed at startup so the user can tap again.

## Audio metadata

Before a file is sent to Telegram or offered through croc, `music-tag-fix` fills missing title, artist, album, track, and date tags from an `Artist - Title` filename. It also looks up missing **label**, **catalog number**, and **genre** on MusicBrainz using the album and artist, with a 7-day local cache; failure is non-fatal. MP3 files get ID3v2.3 plus ID3v1; FLAC and other formats use their native tags. Existing tags are kept and unchanged files are not rewritten.

## Re-downloading an existing track

When the downloader reports success but creates no new file, the bot searches the library for the existing track. Leading track numbers are ignored (`04. Joutro Mundo - Morena.flac` matches `Joutro Mundo - Morena`).

Filenames containing commas are staged under a comma-free temporary path and the Telegram form filename replaces commas with spaces. curl's multipart parser otherwise treats `Robbie Doherty, Foley - Let The Bass.flac` as multiple files and returns `curl: (26) Failed to open/read local data`.

Instead of failing, it now posts:

```text
♻️ Already downloaded
Joutro Mundo - Morena

Want me to send it again?

[📱 Send to chat] [🔐 Upload via croc]
```

The Telegram button is hidden for files over 49 MB; those only get the croc action.
