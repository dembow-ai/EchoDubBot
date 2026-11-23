#!/usr/bin/env python3
"""
Run on the VPS as root (or sudo). Resets EchoDub access so only one Telegram id remains.

- Rewrites ALLOWED_CHAT_IDS in the bot .env to that id only (requires an existing line).
- Rewrites dynamic_allowed_ids.txt to that id only.
- Adds every other previously-effective id to invite_redeem_blocklist.txt (generic /invite).
- Clears active invite tokens (invite_tokens.json → empty invites object).
- Does not restart systemd; print the suggested command at the end.

Usage:
  sudo python3 scripts/vps_reset_allowlist_keep_one.py --keep 8025220532
  sudo python3 scripts/vps_reset_allowlist_keep_one.py --keep 8025220532 --bot-dir /root/bots/echodubbot
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path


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


def read_dynamic(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    out: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        t = normalize_tgid(line)
        if t:
            out.add(t)
    return out


def write_dynamic(path: Path, ids: set[str]) -> None:
    normalized: set[str] = set()
    for x in ids:
        t = normalize_tgid(x)
        if t:
            normalized.add(t)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        "\n".join(sorted(normalized, key=lambda s: (len(s), s))) + ("\n" if normalized else "")
    )
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)


def parse_allowed_chat_ids_from_env(lines: list[str]) -> tuple[int | None, list[str]]:
    """Return (line_index, ordered ids) for ALLOWED_CHAT_IDS= line."""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("ALLOWED_CHAT_IDS") and "=" in stripped:
            _, _, rhs = line.partition("=")
            rhs = rhs.strip().strip('"').strip("'")
            parts: list[str] = []
            for chunk in rhs.split(","):
                t = normalize_tgid(chunk)
                if t:
                    parts.append(t)
            return i, parts
    return None, []


def read_blocklist(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    out: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        t = normalize_tgid(line)
        if t:
            out.add(t)
    return out


def write_blocklist(path: Path, ids: set[str]) -> None:
    normalized: set[str] = set()
    for x in ids:
        t = normalize_tgid(x)
        if t:
            normalized.add(t)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(
            "# User ids blocked from redeeming generic /invite links (after /disapprove).\n"
            "# Managers: /inviteallow <id> or /invite … for <id> to let someone join again.\n"
        )
        f.write("\n".join(sorted(normalized, key=lambda s: (len(s), s))) + ("\n" if normalized else ""))
    os.replace(tmp, path)


def clear_invites(invites_json: Path) -> None:
    if not invites_json.is_file():
        return
    try:
        data = json.loads(invites_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["invites"] = {}
    tmp = invites_json.with_suffix(invites_json.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, invites_json)


def main() -> int:
    ap = argparse.ArgumentParser(description="Reset EchoDub allow-list to a single Telegram user id.")
    ap.add_argument("--keep", required=True, help="Telegram user id to keep (only this id will remain).")
    ap.add_argument(
        "--bot-dir",
        default="/root/bots/echodubbot",
        help="Bot state directory (default: /root/bots/echodubbot)",
    )
    ap.add_argument(
        "--no-restart-hint",
        action="store_true",
        help="Do not print systemctl restart suggestion.",
    )
    args = ap.parse_args()
    keep = normalize_tgid(args.keep)
    if not keep:
        print("error: invalid --keep id", file=sys.stderr)
        return 2

    bot_dir = Path(args.bot_dir).resolve()
    env_path = bot_dir / ".env"
    dyn_path = bot_dir / "dynamic_allowed_ids.txt"
    block_path = bot_dir / "invite_redeem_blocklist.txt"
    invites_path = bot_dir / "invite_tokens.json"

    if not env_path.is_file():
        print(f"error: missing env file {env_path}", file=sys.stderr)
        return 2

    raw_text = env_path.read_text(encoding="utf-8-sig")
    raw_lines = raw_text.splitlines()
    idx, env_ids = parse_allowed_chat_ids_from_env(raw_lines)
    if idx is None:
        print(f"error: no ALLOWED_CHAT_IDS= line in {env_path}", file=sys.stderr)
        return 2

    dynamic_ids = read_dynamic(dyn_path)
    old_effective = set(env_ids) | dynamic_ids
    removed = old_effective - {keep}

    ts = time.strftime("%Y%m%d-%H%M%S")
    for p in (env_path, dyn_path, invites_path, block_path):
        if p.is_file():
            shutil.copy2(p, p.with_suffix(p.suffix + f".bak.{ts}"))

    new_line = f"ALLOWED_CHAT_IDS={keep}"
    out_lines = raw_lines[:idx] + [new_line] + raw_lines[idx + 1 :]
    body = "\n".join(out_lines)
    if not body.endswith("\n"):
        body += "\n"
    env_path.write_text(body, encoding="utf-8")

    write_dynamic(dyn_path, {keep})

    bl = read_blocklist(block_path)
    bl |= removed
    write_blocklist(block_path, bl)

    clear_invites(invites_path)

    print("Done.")
    print(f"  keep id:           {keep}")
    print(f"  .env line:         ALLOWED_CHAT_IDS={keep}")
    print(f"  dynamic file:      {dyn_path} ({keep} only)")
    print(f"  removed from allow:{sorted(removed, key=int) if removed else '(none)'}")
    print(f"  added to blocklist:{sorted(removed, key=int) if removed else '(none)'}")
    print("  invites:           cleared (invite_tokens.json)")
    if not args.no_restart_hint:
        print("\nRestart the bot so it reloads .env:")
        print("  sudo systemctl restart echodubbot")
        print("  sudo systemctl is-active echodubbot")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
