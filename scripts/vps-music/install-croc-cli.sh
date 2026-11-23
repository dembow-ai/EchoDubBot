#!/usr/bin/env bash
# Install the croc CLI used for oversized-file delivery.
set -euo pipefail

VERSION="${CROC_VERSION:-v11.6.6}"
if [[ -x /usr/local/bin/croc ]] && /usr/local/bin/croc --version 2>/dev/null | grep -q '11\.'; then
  /usr/local/bin/croc --version
  exit 0
fi

case "$(uname -m)" in
  x86_64|amd64) ARCH="Linux-64bit" ;;
  aarch64|arm64) ARCH="Linux-ARM64" ;;
  armv7l) ARCH="Linux-ARM" ;;
  *) echo "unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL "https://github.com/schollz/croc/releases/download/${VERSION}/croc_${VERSION}_${ARCH}.tar.gz" \
  -o "$TMP/croc.tgz"
tar -xzf "$TMP/croc.tgz" -C "$TMP"
install -m 0755 "$TMP/croc" /usr/local/bin/croc
/usr/local/bin/croc --version
