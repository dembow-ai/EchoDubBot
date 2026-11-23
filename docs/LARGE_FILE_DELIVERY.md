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
