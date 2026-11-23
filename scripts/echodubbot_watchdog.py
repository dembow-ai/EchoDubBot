#!/usr/bin/env python3
"""
EchoDub watchdog bot — monitors echodubbot.service on the same host via systemd.

Create a second bot in @BotFather, set TELEGRAM_WATCHDOG_BOT_TOKEN and WATCHDOG_ALLOWED_CHAT_IDS,
run as systemd on the VPS (see README). Does not expose music/download features.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import time

from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, ContextTypes

TOKEN = os.getenv("TELEGRAM_WATCHDOG_BOT_TOKEN", "").strip()
ALLOW_RAW = os.getenv("WATCHDOG_ALLOWED_CHAT_IDS", "").strip()
ALLOWED = {x.strip() for x in ALLOW_RAW.split(",") if x.strip()}
ECHODUB_DYNAMIC_ALLOWED_FILE = "/root/bots/echodubbot/dynamic_allowed_ids.txt"

_PRIMARY_RAW = os.getenv("WATCHDOG_PRIMARY_SERVICE", "echodubbot.service").strip()
if not re.fullmatch(r"[A-Za-z0-9_.@-]+\.service", _PRIMARY_RAW):
    raise RuntimeError(
        "WATCHDOG_PRIMARY_SERVICE must be a single systemd unit name ending in .service"
    )
PRIMARY_UNIT = _PRIMARY_RAW
POLL_SECONDS = max(60, int(os.getenv("WATCHDOG_POLL_SECONDS", "180")))
STATE_DIR = "/root/bots/echodubbot-watchdog"
LAST_ALERT_FILE = os.path.join(STATE_DIR, "last_down_alert_epoch.txt")

HELP = (
    "EchoDub **watchdog** (admin only).\n\n"
    "/status — `systemctl` state for EchoDub bot\n"
    "/restart_main — restart the main EchoDub bot service (schedules via systemd-run)\n"
    "/logs — last lines of EchoDub bot journal\n"
    "/poll — toggle background down-alerts for this chat (on/off)\n"
    "/help — this text\n\n"
    f"Passive check every `{POLL_SECONDS}s` while running; alerts when `{PRIMARY_UNIT}` is not active.\n\n"
    "Access is `WATCHDOG_ALLOWED_CHAT_IDS` **plus** ids listed in the main bot’s "
    "`dynamic_allowed_ids.txt` (same file EchoDub invite links write to), so newly invited "
    "users can use this watchdog without a separate env entry.\n\n"
)


def _read_echodub_dynamic_allowed_ids() -> set[str]:
    if not os.path.isfile(ECHODUB_DYNAMIC_ALLOWED_FILE):
        return set()
    out: set[str] = set()
    try:
        with open(ECHODUB_DYNAMIC_ALLOWED_FILE, "r", encoding="utf-8") as f:
            for line in f:
                s = line.split("#", 1)[0].strip()
                if not s:
                    continue
                if not re.fullmatch(r"-?[0-9]+", s):
                    continue
                try:
                    v = int(s)
                except ValueError:
                    continue
                if v == 0:
                    continue
                out.add(str(v))
    except OSError:
        return set()
    return out


def effective_watchdog_ids() -> set[str]:
    """Watchdog env allow-list merged with main EchoDub bot-managed ids."""
    return set(ALLOWED) | _read_echodub_dynamic_allowed_ids()


def _is_allowed(update: Update) -> bool:
    eff = effective_watchdog_ids()
    if not eff:
        return False
    chat_id = str(update.effective_chat.id) if update.effective_chat else ""
    user_id = str(update.effective_user.id) if update.effective_user else ""
    return chat_id in eff or user_id in eff


def _systemctl_safe(args: list[str], timeout: int = 25) -> tuple[int, str]:
    """Run systemctl/journalctl; never shell-interpolate."""
    try:
        proc = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout or "") + ((proc.stderr or "") if proc.returncode != 0 else "")
        return proc.returncode, out.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return 124, "Command timed out"
    except OSError as e:
        return 1, str(e)


async def cmd_start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    chat = str(update.effective_chat.id or "")
    user = str(update.effective_user.id or "")
    hint = ""
    if not effective_watchdog_ids():
        hint = (
            "\n\n**Not configured**: set `WATCHDOG_ALLOWED_CHAT_IDS` and/or get an **invite link** "
            "from the main EchoDub bot (`/invite`) so your id appears in `dynamic_allowed_ids.txt`.\n"
            f"Your ids for setup: `chat_id={chat}` `user_id={user}`."
        )
    elif not _is_allowed(update):
        hint = (
            "\n\n**Unauthorized** for this bot. Ask the admin to add your id to "
            "`WATCHDOG_ALLOWED_CHAT_IDS` or send you an EchoDub `/invite` link."
        )
    await update.message.reply_text(
        HELP + hint if hint else HELP,
        parse_mode="Markdown",
    )


async def cmd_status(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _is_allowed(update):
        if update.message:
            await update.message.reply_text("Not authorized.")
        return
    rc_act, active = _systemctl_safe(
        ["/usr/bin/systemctl", "is-active", PRIMARY_UNIT]
    )
    rc_sub, show = _systemctl_safe(
        [
            "/usr/bin/systemctl",
            "show",
            PRIMARY_UNIT,
            "-p",
            "ActiveState,SubState,LoadState",
            "--no-pager",
        ]
    )
    txt = (
        f"**{PRIMARY_UNIT}**\n"
        f"`systemctl is-active`: `{active}` (exit {rc_act})\n"
        f"```\n{show[:3500]}\n```"
    )
    await update.message.reply_text(txt, parse_mode="Markdown")


async def cmd_logs(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _is_allowed(update):
        if update.message:
            await update.message.reply_text("Not authorized.")
        return
    _, log = _systemctl_safe(
        [
            "/usr/bin/journalctl",
            "-u",
            PRIMARY_UNIT,
            "-n",
            "35",
            "--no-pager",
        ],
        timeout=35,
    )
    block = log[-3900:] if len(log) > 3900 else log
    await update.message.reply_text(f"```\n{block}\n```", parse_mode="Markdown")


def _schedule_main_restart() -> bool:
    """
    Restart primary via transient unit so watchdog does not orphan a half-dead ssh session.
    """
    cmd = (
        f"/bin/systemctl restart {PRIMARY_UNIT}; sleep 3; "
        f"/bin/systemctl is-active {PRIMARY_UNIT} || exit 1"
    )
    unit = f"{PRIMARY_UNIT}-wd-restart-{int(time.time())}"
    try:
        subprocess.run(
            [
                "/bin/systemd-run",
                "--unit",
                unit,
                "--property=Type=oneshot",
                "/bin/bash",
                "-lc",
                cmd,
            ],
            check=True,
            timeout=15,
            capture_output=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


async def cmd_restart_main(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _is_allowed(update):
        if update.message:
            await update.message.reply_text("Not authorized.")
        return
    await update.message.reply_text(
        f"Scheduling `systemctl restart {PRIMARY_UNIT}` on this host…"
    )
    ok = await asyncio.to_thread(_schedule_main_restart)
    if ok:
        await update.message.reply_text(
            "Restart job scheduled. Check /status in ~10s."
        )
    else:
        await update.message.reply_text(
            f"Failed to schedule restart. On the VPS run: `sudo systemctl restart {PRIMARY_UNIT}`",
            parse_mode="Markdown",
        )


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Help + setup"),
            BotCommand("status", "Main bot systemd status"),
            BotCommand("restart_main", "Restart main bot service"),
            BotCommand("logs", "Recent main bot journal"),
            BotCommand("poll", "Toggle down-alerts for this chat"),
        ]
    )


async def cmd_poll(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Optional: store per-chat alert preference in bot_data (default on for all ALLOWED)."""
    if not update.message or not _is_allowed(update):
        if update.message:
            await update.message.reply_text("Not authorized.")
        return
    args = context.args or []
    chat_id = str(update.effective_chat.id or "")
    if not args:
        ac_inner = context.application.bot_data.get("alert_chats")
        if not isinstance(ac_inner, set):
            ac_inner = effective_watchdog_ids()
        st = "on" if chat_id in ac_inner else "off"
        await update.message.reply_text(
            f"This chat down-alerts: **{st}**.\n"
            "Use `/poll off` / `/poll on` to toggle.",
            parse_mode="Markdown",
        )
        return
    sub = args[0].lower()
    if sub not in ("on", "off"):
        await update.message.reply_text("Usage: /poll  or  /poll on  or  /poll off")
        return
    ac = context.application.bot_data.get("alert_chats")
    if not isinstance(ac, set):
        ac = set(effective_watchdog_ids())
        context.application.bot_data["alert_chats"] = ac
    if sub == "off":
        ac.discard(chat_id)
        await update.message.reply_text("Down-alerts **off** for this chat.", parse_mode="Markdown")
    else:
        ac.add(chat_id)
        await update.message.reply_text("Down-alerts **on** for this chat.", parse_mode="Markdown")


async def _maybe_alert_down_respect_chat(app: Application) -> None:
    rc, active = await asyncio.to_thread(
        lambda: _systemctl_safe(["/usr/bin/systemctl", "is-active", PRIMARY_UNIT])
    )
    if rc == 0 and active.strip() == "active":
        return
    now = int(time.time())
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    last = 0
    if os.path.isfile(LAST_ALERT_FILE):
        try:
            with open(LAST_ALERT_FILE, encoding="utf-8") as f:
                last = int(f.read().strip() or "0")
        except (OSError, ValueError):
            last = 0
    if now - last < 900:
        return
    try:
        with open(LAST_ALERT_FILE, "w", encoding="utf-8") as f:
            f.write(str(now))
    except OSError:
        pass
    text = (
        f"Watchdog: **{PRIMARY_UNIT}** is not active.\n"
        f"`systemctl is-active` → `{active}`\n"
        "Use /restart_main or fix the service on the VPS."
    )
    allowed_chats = app.bot_data.get("alert_chats")
    if isinstance(allowed_chats, set):
        targets = allowed_chats
    else:
        targets = set(effective_watchdog_ids())
    if not targets:
        return
    for raw in targets:
        try:
            cid = int(raw.strip())
        except ValueError:
            continue
        try:
            await app.bot.send_message(chat_id=cid, text=text, parse_mode="Markdown")
        except Exception:  # noqa: BLE001
            continue


async def poll_loop(app: Application) -> None:
    await asyncio.sleep(30)
    while True:
        await _maybe_alert_down_respect_chat(app)
        await asyncio.sleep(POLL_SECONDS)


async def main() -> None:
    if not TOKEN:
        raise RuntimeError("Missing TELEGRAM_WATCHDOG_BOT_TOKEN")
    if not effective_watchdog_ids():
        raise RuntimeError(
            "No watchdog allow-list: set WATCHDOG_ALLOWED_CHAT_IDS and/or add ids via "
            "the main EchoDub bot /invite (file /root/bots/echodubbot/dynamic_allowed_ids.txt)."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .build()
    )
    app.bot_data["alert_chats"] = set(effective_watchdog_ids())

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("logs", cmd_logs))
    app.add_handler(CommandHandler("restart_main", cmd_restart_main))
    app.add_handler(CommandHandler("poll", cmd_poll))

    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    task = asyncio.create_task(poll_loop(app))
    try:
        await asyncio.Event().wait()
    finally:
        task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
