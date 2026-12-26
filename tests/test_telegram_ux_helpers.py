import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
BOT_PATH = ROOT / "scripts" / "echodubbot_bot.py"
sys.path.insert(0, str(BOT_PATH.parent))


class FakeButton:
    def __init__(self, text, callback_data=None, **kwargs):
        self.text = text
        self.callback_data = callback_data
        self.kwargs = kwargs


class FakeMarkup:
    def __init__(self, inline_keyboard=None, **kwargs):
        self.inline_keyboard = inline_keyboard or []
        self.kwargs = kwargs


class FakeReplyKeyboardMarkup:
    def __init__(self, keyboard=None, **kwargs):
        self.keyboard = keyboard or []
        self.kwargs = kwargs


class FakeReplyKeyboardRemove:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def install_telegram_stubs():
    telegram = types.ModuleType("telegram")
    telegram.BotCommand = lambda name, description: types.SimpleNamespace(
        name=name, description=description
    )
    telegram.BotCommandScopeAllChatAdministrators = type(
        "BotCommandScopeAllChatAdministrators", (), {}
    )
    telegram.BotCommandScopeAllGroupChats = type("BotCommandScopeAllGroupChats", (), {})
    telegram.BotCommandScopeAllPrivateChats = type("BotCommandScopeAllPrivateChats", (), {})
    telegram.BotCommandScopeChat = type(
        "BotCommandScopeChat",
        (),
        {"__init__": lambda self, chat_id: setattr(self, "chat_id", chat_id)},
    )
    telegram.BotCommandScopeDefault = type("BotCommandScopeDefault", (), {})
    telegram.InlineKeyboardButton = FakeButton
    telegram.InlineKeyboardMarkup = FakeMarkup
    telegram.InputFile = object
    telegram.MenuButtonCommands = type("MenuButtonCommands", (), {})
    telegram.ReplyKeyboardMarkup = FakeReplyKeyboardMarkup
    telegram.ReplyKeyboardRemove = FakeReplyKeyboardRemove
    telegram.Update = object

    ext = types.ModuleType("telegram.ext")
    ext.Application = object
    ext.CallbackQueryHandler = object
    ext.CommandHandler = object
    ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
    ext.MessageHandler = object
    ext.filters = types.SimpleNamespace(COMMAND=object(), TEXT=object())

    error = types.ModuleType("telegram.error")
    error.BadRequest = Exception

    sys.modules["telegram"] = telegram
    sys.modules["telegram.ext"] = ext
    sys.modules["telegram.error"] = error


def load_bot_module():
    install_telegram_stubs()
    # Reload so command-list constants pick up file edits during local iteration.
    sys.modules.pop("echodubbot_bot", None)
    spec = importlib.util.spec_from_file_location("echodubbot_bot", BOT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def keyboard_labels(markup):
    return [
        [button.text for button in row]
        for row in markup.inline_keyboard
    ]


def keyboard_callbacks(markup):
    return [
        [button.callback_data for button in row]
        for row in markup.inline_keyboard
    ]


class TelegramUxHelperTests(unittest.TestCase):
    def test_public_start_screen_points_to_access_request_and_invites(self):
        bot = load_bot_module()

        text = bot.build_public_start_text()
        labels = keyboard_labels(bot.build_public_start_keyboard())
        callbacks = keyboard_callbacks(bot.build_public_start_keyboard())

        self.assertIn("invite only", text)
        self.assertIn("Request access", text)
        self.assertEqual(
            labels,
            [
                ["I have an invite", "Request access"],
                ["How it works", "Show my ID"],
            ],
        )
        self.assertEqual(
            callbacks,
            [
                ["home:invite", "home:request_access"],
                ["home:help_public", "home:show_id"],
            ],
        )

    def test_member_home_screen_has_core_actions_and_manager_entry(self):
        bot = load_bot_module()

        text = bot.build_member_home_text(can_manage=True)
        labels = keyboard_labels(bot.build_member_home_keyboard(can_manage=True))
        callbacks = keyboard_callbacks(bot.build_member_home_keyboard(can_manage=True))

        self.assertIn("/dl", text)
        self.assertIn("Admin", text)
        self.assertNotIn("paste a music link", text.lower())
        self.assertEqual(
            labels,
            [
                ["📥 How to DL", "📦 Queue"],
                ["⚙️ Settings", "👤 Status"],
                ["🛠 Admin", "❓ Help"],
            ],
        )
        self.assertEqual(
            callbacks,
            [
                ["home:dl_help", "home:queue"],
                ["home:settings", "home:status"],
                ["home:admin", "home:help_member"],
            ],
        )

    def test_admin_panel_copy_and_keyboard_are_operator_focused(self):
        bot = load_bot_module()

        text = bot.build_admin_panel_text()
        labels = keyboard_labels(bot.build_admin_panel_keyboard())
        callbacks = keyboard_callbacks(bot.build_admin_panel_keyboard())

        self.assertIn("Admin", text)
        self.assertIn("invite", text.lower())
        self.assertEqual(
            labels,
            [
                ["➕ Create invite", "📋 Active invites"],
                ["🚫 Remove access", "📖 Access model"],
                ["🧪 Health check", "🧾 Audit"],
                ["🧹 Clear queue", "🛑 Stop workers"],
                ["🏠 Home"],
            ],
        )
        self.assertEqual(
            callbacks,
            [
                ["admin:create_invite", "admin:list_invites"],
                ["admin:remove_access", "admin:access_model"],
                ["admin:selftest", "admin:audit_summary"],
                ["admin:clearqueue", "admin:stop"],
                ["home:home"],
            ],
        )

    def test_request_access_copy_stays_inside_echodub(self):
        bot = load_bot_module()
        update = types.SimpleNamespace(
            effective_chat=types.SimpleNamespace(id=111),
            effective_user=types.SimpleNamespace(id=222),
        )

        text = bot.build_request_access_text(update)

        self.assertIn("Send your admin", text)
        self.assertIn("chat_id=111", text)
        self.assertIn("user_id=222", text)
        self.assertNotIn("@EchoHandler", text)
        self.assertNotIn("@ModularBot", text)

    def test_help_reply_stays_command_reference_not_home_screen(self):
        bot = load_bot_module()

        text = bot.build_help_reply_text(can_manage=False)

        self.assertIn("/dl", text)
        self.assertIn("/queue", text)
        self.assertIn("/refreshui", text)
        self.assertNotIn("/cleanup", text)
        self.assertNotIn("/search", text)
        self.assertNotIn("paste a music link", text.lower())
        self.assertNotIn("EchoDubBot Home", text)

    def test_dl_howto_prefers_orpheus_dl(self):
        bot = load_bot_module()
        text = bot.build_dl_howto_text()
        self.assertIn("/dl", text)
        self.assertIn("Artist - Title", text)
        self.assertIn("/refreshui", text)
        self.assertNotIn("/search", text)

    def test_manager_help_mentions_admin_and_invite(self):
        bot = load_bot_module()
        text = bot.build_help_reply_text(can_manage=True)
        self.assertIn("/admin", text)
        self.assertIn("/invite", text)

    def test_default_command_menu_is_compact(self):
        bot = load_bot_module()
        names = [c.name for c in bot.build_bot_command_list(manager=False, devtools=False)]
        self.assertEqual(
            names,
            [
            "start", "dl", "login", "history", "queue",
            "settings", "status", "id", "help",
        ],
        )
        self.assertNotIn("search", names)
        self.assertNotIn("cleanup", names)
        self.assertNotIn("invite", names)

    def test_manager_command_menu_adds_invite_tools(self):
        bot = load_bot_module()
        names = [c.name for c in bot.build_bot_command_list(manager=True, devtools=False)]
        self.assertIn("admin", names)
        self.assertIn("invite", names)
        self.assertIn("selftest", names)
        self.assertNotIn("cleanup", names)
        self.assertNotIn("search", names)

    def test_devtools_command_menu_includes_operator_tools(self):
        bot = load_bot_module()
        names = [c.name for c in bot.build_bot_command_list(manager=True, devtools=True)]
        self.assertIn("cleanup", names)
        self.assertIn("purge", names)
        self.assertIn("clearqueue", names)
        self.assertIn("search", names)
        self.assertIn("refreshui", names)

    def test_devtools_does_not_dump_manager_cmds_on_members(self):
        bot = load_bot_module()
        names = [c.name for c in bot.build_bot_command_list(manager=False, devtools=True)]
        self.assertIn("cleanup", names)
        self.assertNotIn("invite", names)
        self.assertNotIn("admin", names)
        self.assertNotIn("disapprove", names)

    def test_member_settings_hides_aiff_until_devtools(self):
        bot = load_bot_module()
        with mock.patch.object(bot, "read_devtools_pref", return_value=False), mock.patch.object(
            bot, "read_preview_pref", return_value=True
        ), mock.patch.object(bot, "read_convert_pref", return_value=True), mock.patch.object(
            bot, "read_delete_flac_pref", return_value=False
        ), mock.patch.object(
            bot,
            "read_spek_prefs",
            return_value={
                "enabled": True,
                "palette": "audacity",
                "log": True,
                "rolloff": True,
                "size": "hi",
            },
        ):
            text = bot.settings_body_text()
            labels = keyboard_labels(bot.build_settings_keyboard())
            callbacks = keyboard_callbacks(bot.build_settings_keyboard())

        self.assertIn("Preview", text)
        self.assertIn("DevTools: OFF", text)
        self.assertIn("Spek: ON · audacity", text)
        self.assertNotIn("Legacy AIFF", text)
        self.assertEqual(
            labels,
            [
                ["✅ Preview ON", "○ Preview OFF"],
                ["○ 320 kbps ON", "✅ 320 kbps OFF"],
                ["✅ Album zip ON", "○ Album zip OFF"],
                ["🎚 Spek…"],
                ["○ DevTools ON", "✅ DevTools OFF"],
                ["🏠 Home"],
            ],
        )
        self.assertEqual(
            callbacks,
            [
                ["prev:on", "prev:off"],
                ["lossy:on", "lossy:off"],
                ["azip:on", "azip:off"],
                ["spek:open"],
                ["devtools:on", "devtools:off"],
                ["home:home"],
            ],
        )

    def test_devtools_settings_shows_legacy_aiff_controls(self):
        bot = load_bot_module()
        with mock.patch.object(bot, "read_devtools_pref", return_value=True), mock.patch.object(
            bot, "read_preview_pref", return_value=True
        ), mock.patch.object(bot, "read_convert_pref", return_value=True), mock.patch.object(
            bot, "read_delete_flac_pref", return_value=False
        ), mock.patch.object(
            bot,
            "read_spek_prefs",
            return_value={
                "enabled": True,
                "palette": "magma",
                "log": False,
                "rolloff": False,
                "size": "tg",
            },
        ):
            text = bot.settings_body_text()
            labels = keyboard_labels(bot.build_settings_keyboard())

        self.assertIn("Legacy AIFF: ON", text)
        self.assertIn("Del FLAC: OFF", text)
        self.assertIn("Spek: ON · magma · lin · no-roll · tg", text)
        self.assertEqual(labels[1], ["○ 320 kbps ON", "✅ 320 kbps OFF"])
        self.assertIn("Album zip", labels[2][0])
        self.assertIn("Spek", labels[3][0])
        self.assertIn("AIFF ON", labels[4][0])
        self.assertIn("Del FLAC", labels[5][0])
        self.assertIn("DevTools", labels[6][0])
        self.assertEqual(labels[-1], ["🏠 Home"])

    def test_spek_settings_panel_and_env_export(self):
        bot = load_bot_module()
        prefs = {
            "enabled": True,
            "palette": "viridis",
            "log": False,
            "rolloff": True,
            "size": "tg",
        }
        with mock.patch.object(bot, "read_spek_prefs", return_value=prefs):
            text = bot.spek_settings_body_text()
            labels = keyboard_labels(bot.build_spek_settings_keyboard())
            callbacks = keyboard_callbacks(bot.build_spek_settings_keyboard())
            env: dict = {}
            bot.apply_spek_prefs_to_env(env)

        self.assertIn("viridis", text)
        self.assertIn("linear", text)
        self.assertIn("Telegram (1200×600)", text)
        self.assertIn("✅ viridis", labels[1])
        self.assertEqual(callbacks[0], ["spek:on", "spek:off"])
        self.assertEqual(callbacks[-1], ["spek:back"])
        self.assertEqual(env["ECHO_DUB_SPEK"], "1")
        self.assertEqual(env["ECHO_DUB_SPEK_PALETTE"], "viridis")
        self.assertEqual(env["ECHO_DUB_SPEK_LOG"], "0")
        self.assertEqual(env["ECHO_DUB_SPEK_ROLLOFF"], "1")
        self.assertEqual(env["ECHO_DUB_SPEK_WIDTH"], "1200")
        self.assertEqual(env["ECHO_DUB_SPEK_HEIGHT"], "600")

    def test_clear_reply_keyboard_removes_sticky_buttons(self):
        bot = load_bot_module()
        cleared = bot.clear_reply_keyboard()
        self.assertIsInstance(cleared, FakeReplyKeyboardRemove)
        self.assertEqual(
            bot.detect_quick_action("📥 How to DL"),
            "searchhelp",
        )
        self.assertEqual(bot.detect_quick_action("📦 Queue"), "queue")
        self.assertEqual(
            bot.detect_quick_action("🧹 Clear Queue"),
            "clearqueue",
        )

    def test_queue_keyboard_hides_clear_stop_for_members(self):
        bot = load_bot_module()
        member_cbs = keyboard_callbacks(bot.build_queue_keyboard("all", can_manage=False))
        manager_cbs = keyboard_callbacks(bot.build_queue_keyboard("all", can_manage=True))
        flat_member = [c for row in member_cbs for c in row]
        flat_manager = [c for row in manager_cbs for c in row]
        self.assertNotIn("qc:clearqueue", flat_member)
        self.assertIn("qc:clearqueue", flat_manager)

    def test_worker_pgrep_includes_orpheus_and_legacy(self):
        bot = load_bot_module()
        pat = bot.WORKER_PGREP_PATTERN
        self.assertIn("music-job-wrapper", pat)
        self.assertIn("music-run-download", pat)
        self.assertIn("orpheus-dl start", pat)
        self.assertIn("/tmp/music-orpheus-marker", pat)

    def test_log_paths_from_orpheus_and_legacy_cmdlines(self):
        bot = load_bot_module()
        legacy = (
            "345 bash /usr/local/bin/music-run-download tidal  "
            "https://tidal.com/browse/track/1 "
            "/srv/music/logs/20260714-legacy.log"
        )
        orpheus = (
            "346 /bin/bash -c 'echo orpheus-dl start; MARKER=$(mktemp "
            "/tmp/music-orpheus-marker.XXXXXX); ./orpheus.sh' "
            "_ orpheus  https://example/ "
            "/srv/music/logs/20260714-orpheus-job.log /root/apps/orpheusdl"
        )
        logs = bot.log_paths_from_worker_cmdlines(legacy + "\n" + orpheus)
        self.assertEqual(
            logs,
            {
                "/srv/music/logs/20260714-legacy.log",
                "/srv/music/logs/20260714-orpheus-job.log",
            },
        )

    def test_render_queue_text_shows_orpheus_active(self):
        bot = load_bot_module()
        active = [
            {
                "provider": "orpheus",
                "title": "Vardae - Terminus",
                "log": "/srv/music/logs/20260714-orpheus-job.log",
            }
        ]
        text = bot.render_queue_text(active, [], "all")
        self.assertIn("Active (1)", text)
        self.assertIn("Vardae - Terminus", text)
        self.assertIn("[orpheus]", text)


class CrocOfferTests(unittest.TestCase):
    def test_parses_stored_browser_link_and_cli_token(self):
        bot = load_bot_module()
        text = (
            "Browser link:\n"
            "    https://getcroc.com/s/AbCdEf123#v1.xyzTOKEN\n\n"
            "CLI recipient:\n"
            "    croc-store-v1.aHR0cHM6Ly9nZXRjcm9jLmNvbQ.AbCdEf123.xyzTOKEN\n"
        )
        browser, token = bot._croc_store_links(text)
        self.assertEqual(browser, "https://getcroc.com/s/AbCdEf123#v1.xyzTOKEN")
        self.assertTrue(token.startswith("croc-store-v1."))

    def test_parses_self_hosted_browser_link(self):
        bot = load_bot_module()
        browser, token = bot._croc_store_links(
            "Browser link: https://croc-files.example.boxd.sh/s/AbCd#v1.key\n"
            "CLI recipient: croc-store-v1.abc.def\n"
        )
        self.assertEqual(browser, "https://croc-files.example.boxd.sh/s/AbCd#v1.key")
        self.assertEqual(token, "croc-store-v1.abc.def")

    def test_oversize_offer_uses_send_and_dismiss_buttons(self):
        # The shell helper builds this callback shape; ensure the bot regex accepts it.
        bot = load_bot_module()
        self.assertIsNotNone(bot.CROC_CALLBACK_RE.match("croc:s:abcdef123456"))
        self.assertIsNotNone(bot.CROC_CALLBACK_RE.match("croc:n:abcdef123456"))


class DeletePathTests(unittest.TestCase):
    def test_rejects_root_and_traversal(self):
        bot = load_bot_module()
        self.assertEqual(bot.safe_music_delete_path("/srv/music"), "")
        self.assertEqual(bot.safe_music_delete_path("/srv/music/../etc"), "")
        self.assertEqual(bot.safe_music_delete_path("/srv/music/../../root"), "")

    def test_accepts_child_path(self):
        bot = load_bot_module()
        self.assertEqual(
            bot.safe_music_delete_path("/srv/music/orpheus/Track.flac"),
            "/srv/music/orpheus/Track.flac",
        )


class PlaylistReviewTests(unittest.TestCase):
    def test_uncertain_track_gets_four_song_title_buttons(self):
        import playlist_converter as pc

        bot = load_bot_module()
        artists = ["Artist"] * 4
        candidates = [
            {
                "service": "tidal",
                "id": str(i),
                "url": f"https://tidal.com/browse/track/{i}",
                "title": f"Song {i}",
                "artist": artists[i],
                "score": 0.8,
            }
            for i in range(4)
        ]
        track = pc.Track(
            position=1,
            title="Song",
            artist="Artist",
            match_status="uncertain",
            candidates=candidates,
        )
        playlist = pc.Playlist(
            source="spotify", kind="playlist", title="Mix", url="u", tracks=[track]
        )
        text, keyboard, chosen = bot.build_playlist_review("a" * 12, playlist)
        self.assertIn("Source: Artist - Song", text)
        self.assertEqual(chosen, track)
        buttons = keyboard.inline_keyboard
        self.assertEqual(len(buttons), 4)
        self.assertEqual([row[0].text for row in buttons], [f"Song {i}" for i in range(4)])
        self.assertEqual(buttons[0][0].callback_data, f"plc:{'a'*12}:1:0")

    def test_keyboard_hides_qobuz_action_when_only_tidal_matches(self):
        import playlist_converter as pc

        bot = load_bot_module()
        track = pc.Track(
            position=1,
            title="Song",
            artist="Artist",
            match_status="matched",
            target_service="tidal",
            target_id="1",
            target_url="https://tidal.com/browse/track/1",
        )
        playlist = pc.Playlist(
            source="spotify", kind="playlist", title="Mix", url="u", tracks=[track]
        )
        keyboard = bot.build_playlist_keyboard("b" * 12, playlist)
        labels = [button.text for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(labels, ["⬇️ Download all"])
        summary = bot.build_playlist_summary(playlist)
        self.assertIn("Tidal 1", summary)
        self.assertIn("Qobuz 0", summary)


class DeliveryOrderTests(unittest.TestCase):
    def test_unavailable_reply_contains_purchase_links(self):
        bot = load_bot_module()
        text = bot.build_unavailable_reply(
            "Portway — Iridium",
            [
                {
                    "provider": "Apple Music",
                    "url": "https://music.apple.com/us/album/iridium/1810085279?i=1810085281",
                }
            ],
        )
        self.assertIn("Not available on Qobuz", text)
        self.assertIn("Apple Music", text)
        self.assertIn("music.apple.com", text)

    def test_final_message_has_audio_art_and_two_buttons(self):
        script = (ROOT / "scripts/vps-music/music-telegram-post-download").read_text()
        send_fn = script.split("send_for_chat() {", 1)[1].split(
            'IFS="," read -r -a id_arr', 1
        )[0]
        self.assertNotIn("sendPhoto", send_fn)
        self.assertLessEqual(send_fn.count("tg_post_retry -X POST"), 2)
        self.assertIn('thumbnail=@${thumb}', send_fn)
        self.assertIn('"View Metadata"', send_fn)
        self.assertIn('"View Spectrogram"', send_fn)
        self.assertEqual(send_fn.count('"text":"'), 2)
        self.assertNotIn("sendPhoto", send_fn)

    def test_status_message_is_closed_after_delivery(self):
        script = (ROOT / "scripts/vps-music/music-orpheus-dl").read_text()
        self.assertIn("music-telegram-status delete", script)
        self.assertIn("music-telegram-status edit", script)

    def test_duplicate_download_reuses_existing_track(self):
        script = (ROOT / "scripts/vps-music/music-telegram-post-download").read_text()
        self.assertIn("find_existing_audio", script)
        self.assertIn("reusing existing", script)

    def test_streamrip_provider_uses_shared_audio_output(self):
        script = (ROOT / "scripts/vps-music/music-telegram-post-download").read_text()
        self.assertIn('streamrip) ROOT="$MUSIC_HOME/orpheus"', script)


if __name__ == "__main__":
    unittest.main()


class BackgroundTaskTests(unittest.IsolatedAsyncioTestCase):
    async def test_spawn_background_keeps_task_reference(self):
        bot = load_bot_module()
        release = asyncio.Event()

        async def work():
            await release.wait()

        task = bot.spawn_background(work())
        self.assertIn(task, bot.BACKGROUND_TASKS)
        release.set()
        await task
        await asyncio.sleep(0)
        self.assertNotIn(task, bot.BACKGROUND_TASKS)


class PlaylistSizeSplitTests(unittest.TestCase):
    def test_split_playlist_sizes_uses_telegram_limit(self):
        bot = load_bot_module()
        limit = bot.TELEGRAM_MAX_DOC_BYTES
        sizes = {"small.flac": limit, "over.flac": limit + 1}
        with mock.patch.object(bot.os.path, "getsize", side_effect=lambda path: sizes[path]):
            small, over = bot.split_playlist_sizes(list(sizes))
        self.assertEqual(small, ["small.flac"])
        self.assertEqual(over, ["over.flac"])
