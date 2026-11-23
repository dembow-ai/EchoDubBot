#!/usr/bin/env bash
# Build and install SwagRGB/spek-cli on the VPS (tested: Ubuntu 22.04 aarch64).
# No GTK. Decode via symphonia; PNG via --save. Optional terminal preview via viuer.
#
# Usage (as root on the VPS):
#   bash scripts/vps-music/install-spek-cli.sh
#
# Result: /usr/local/bin/spek-cli  and source tree under /root/apps/spek-cli
set -euo pipefail

SPEK_SRC="${SPEK_SRC:-/root/apps/spek-cli}"
SPEK_REPO="${SPEK_REPO:-https://github.com/SwagRGB/spek-cli.git}"

if ! command -v cargo >/dev/null 2>&1; then
  echo "Installing rustup (stable)…"
  curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain stable
  # shellcheck source=/dev/null
  source "$HOME/.cargo/env"
fi
# shellcheck source=/dev/null
[[ -f "$HOME/.cargo/env" ]] && source "$HOME/.cargo/env"

mkdir -p "$(dirname "$SPEK_SRC")"
if [[ ! -d "$SPEK_SRC/.git" ]]; then
  git clone --depth 1 "$SPEK_REPO" "$SPEK_SRC"
else
  git -C "$SPEK_SRC" pull --ff-only || true
fi

cd "$SPEK_SRC"
cargo build --release
install -m 0755 target/release/spek-cli /usr/local/bin/spek-cli
spek-cli --version || spek-cli --help | head -5
echo "Installed: $(command -v spek-cli)"
echo "Smoke: spek-cli -q -w 800 -H 400 -s /tmp/spek-test.png /path/to/audio.flac"
