import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
BOT_PATH = ROOT / "scripts" / "echodubbot_bot.py"
sys.path.insert(0, str(BOT_PATH.parent))

import streamrip_manager  # noqa: E402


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
    sys.modules.pop("echodubbot_bot", None)
    spec = importlib.util.spec_from_file_location("echodubbot_bot", BOT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class OrpheusDlQueryTests(unittest.TestCase):
    def setUp(self):
        self.bot.DEEZER_LOSSLESS_READY = False

    @classmethod
    def setUpClass(cls):
        cls.bot = load_bot_module()

    def test_parse_track_query_quoted(self):
        kind, artist, title = self.bot.parse_dl_text_query('"Daft Punk - Get Lucky"')
        self.assertEqual(kind, "track")
        self.assertEqual(artist, "Daft Punk")
        self.assertEqual(title, "Get Lucky")

    def test_parse_album_from_ep_suffix(self):
        kind, artist, title = self.bot.parse_dl_text_query("Artist - Cool Songs EP")
        self.assertEqual(kind, "album")
        self.assertEqual(artist, "Artist")
        self.assertEqual(title, "Cool Songs")

    def test_parse_album_flag(self):
        kind, artist, title = self.bot.parse_dl_text_query(
            'album "Radiohead - OK Computer"'
        )
        self.assertEqual(kind, "album")
        self.assertEqual(artist, "Radiohead")
        self.assertEqual(title, "OK Computer")

    def test_normalize_strips_feat_noise(self):
        self.assertEqual(
            self.bot.normalize_match_text(
                "Get Lucky (feat. Pharrell Williams and Nile Rodgers)"
            ),
            "get lucky",
        )
        self.assertEqual(
            self.bot.normalize_match_text("Hit Me With Your Best Shot"),
            "hit me with your best shot",
        )

    def test_100_percent_match_accepts_feat_variant(self):
        cand = {
            "title": "Get Lucky (feat. Pharrell Williams and Nile Rodgers)",
            "artist": "Daft Punk",
            "artists": ["Daft Punk", "Pharrell Williams", "Nile Rodgers"],
        }
        self.assertTrue(
            self.bot.is_100_percent_catalog_match(
                query_artist="Daft Punk",
                query_title="Get Lucky",
                candidate=cand,
            )
        )

    def test_100_percent_match_rejects_radio_edit(self):
        cand = {
            "title": "Get Lucky (Radio Edit - feat. Pharrell Williams)",
            "artist": "Daft Punk",
            "artists": ["Daft Punk"],
        }
        self.assertFalse(
            self.bot.is_100_percent_catalog_match(
                query_artist="Daft Punk",
                query_title="Get Lucky",
                candidate=cand,
            )
        )

    def test_prefer_tidal_on_dual_exact(self):
        payload = {
            "services": {
                "tidal": [
                    {
                        "service": "tidal",
                        "title": "Get Lucky",
                        "artist": "Daft Punk",
                        "artists": ["Daft Punk"],
                        "url": "https://tidal.com/browse/track/1",
                    }
                ],
                "deezer": [
                    {
                        "service": "deezer",
                        "title": "Get Lucky",
                        "artist": "Daft Punk",
                        "artists": ["Daft Punk"],
                        "url": "https://www.deezer.com/track/2",
                    }
                ],
            }
        }
        winner, *_ = self.bot.pick_orpheus_dl_match(
            payload, query_artist="Daft Punk", query_title="Get Lucky"
        )
        self.assertIsNotNone(winner)
        self.assertEqual(winner["service"], "tidal")

    def test_flatten_caps_and_skips_empty_urls(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        tidal = [
            {"service": "tidal", "artist": "A", "title": "T1", "url": "https://tidal.com/browse/track/1"},
            {"service": "tidal", "artist": "A", "title": "T2", "url": ""},
            {"service": "tidal", "artist": "A", "title": "T3", "url": "https://tidal.com/browse/track/3"},
        ]
        deezer = [
            {
                "service": "deezer",
                "artist": "B",
                "title": "D1",
                "url": "https://www.deezer.com/track/9",
            }
        ]
        flat = self.bot.flatten_orpheus_candidates(
            tidal, deezer, max_total=8, max_per_service=4
        )
        self.assertEqual(len(flat), 3)
        self.assertEqual(flat[0]["title"], "T1")
        self.assertEqual(flat[1]["title"], "T3")
        self.assertEqual(flat[2]["service"], "deezer")

    def test_deezer_is_skipped_until_premium_is_ready(self):
        self.bot.DEEZER_LOSSLESS_READY = False
        payload = {
            "services": {
                "tidal": [],
                "deezer": [
                    {
                        "service": "deezer",
                        "title": "Get Lucky",
                        "artist": "Daft Punk",
                        "artists": ["Daft Punk"],
                        "url": "https://www.deezer.com/track/2",
                    }
                ],
            }
        }
        winner, tidal_rows, qobuz_rows, deezer_rows = self.bot.pick_orpheus_dl_match(
            payload, query_artist="Daft Punk", query_title="Get Lucky"
        )
        self.assertIsNone(winner)
        self.assertEqual(tidal_rows, [])
        self.assertEqual(deezer_rows, [])
        flat = self.bot.flatten_orpheus_candidates([], payload["services"]["deezer"])
        self.assertEqual(flat, [])

    def test_candidate_keyboard_uses_opaque_short_callbacks(self):
        rows = [
            {
                "service": "tidal",
                "artist": "Very Long Artist Name That Goes On",
                "artists": ["Very Long Artist Name That Goes On"],
                "title": "Also A Quite Long Track Title Here",
                "url": "https://tidal.com/browse/track/12345678901234567890",
            },
            {
                "service": "deezer",
                "artist": "Short",
                "title": "Hit",
                "url": "https://www.deezer.com/track/42",
            },
        ]
        token_rows = self.bot.register_orpheus_candidate_picks("99", rows)
        self.assertEqual(len(token_rows), 2)
        kb = self.bot.build_orpheus_candidates_keyboard(token_rows)
        self.assertIsNotNone(kb)
        callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertEqual(len(callbacks), 2)
        for cb in callbacks:
            self.assertTrue(cb.startswith("od:pick:"))
            self.assertLessEqual(len(cb.encode("utf-8")), 64)
            self.assertNotIn("http", cb)
            self.assertNotIn("tidal.com", cb)
        labels = [btn.text for row in kb.inline_keyboard for btn in row]
        self.assertTrue(labels[0].endswith("· tidal") or "· tidal" in labels[0])
        self.assertIn("· deezer", labels[1])
        for label in labels:
            self.assertLessEqual(len(label), 64)
        # Token resolves to original URL
        token = callbacks[0].split(":", 2)[-1]
        payload = self.bot._ORPHEUS_PICK_BY_TOKEN[token]
        self.assertEqual(payload["url"], rows[0]["url"])
        self.assertEqual(payload["chat_id"], "99")

    def test_candidates_reply_with_buttons_omits_urls(self):
        text = self.bot.format_orpheus_candidates_reply(
            kind="track",
            artist="Artist",
            title="Song",
            tidal_rows=[
                {
                    "artist": "Artist",
                    "title": "Song (Remix)",
                    "url": "https://tidal.com/browse/track/1",
                }
            ],
            deezer_rows=[],
            with_buttons=True,
        )
        self.assertIn("tap a result", text.lower())
        self.assertNotIn("https://tidal.com", text)

    def test_compact_help_mentions_text_query(self):
        text = self.bot.build_compact_help_text(can_manage=False)
        self.assertIn("Artist - Title", text)
        self.assertIn("/dl", text)

    def test_verified_resolver_query_requires_complete_ok_result(self):
        self.assertEqual(
            self.bot.verified_resolver_query(
                {"status": "ok", "artist": "Daft Punk", "title": "Get Lucky"},
                "daft punk",
                "Get Lucky (Radio Edit)",
            ),
            ("Daft Punk", "Get Lucky"),
        )
        self.assertEqual(
            self.bot.verified_resolver_query(
                {"status": "low_confidence", "artist": "Wrong", "title": "Wrong"},
                "Daft Punk",
                "Get Lucky",
            ),
            ("Daft Punk", "Get Lucky"),
        )
        self.assertEqual(
            self.bot.verified_resolver_query(
                {"status": "ok", "artist": "", "title": "Get Lucky"},
                "Daft Punk",
                "Get Lucky",
            ),
            ("Daft Punk", "Get Lucky"),
        )


class DlResolverIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = load_bot_module()
        self.bot.DEEZER_LOSSLESS_READY = False

    async def test_dl_uses_verified_track_before_queueing_orpheus(self):
        payload = {
            "services": {
                "tidal": [
                    {
                        "service": "tidal",
                        "title": "Get Lucky",
                        "artist": "Daft Punk",
                        "artists": ["Daft Punk"],
                        "url": "https://tidal.com/browse/track/1",
                    }
                ],
                "deezer": [],
            }
        }
        message = types.SimpleNamespace(
            text="/dl Daft Punk - Get Lucky Radio Edit",
            reply_text=mock.AsyncMock(),
        )
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        context = types.SimpleNamespace(
            args=["Daft", "Punk", "-", "Get", "Lucky", "Radio", "Edit"]
        )
        with mock.patch.object(self.bot, "is_allowed", return_value=True), mock.patch.object(
            self.bot, "maybe_send_id_once", new=mock.AsyncMock()
        ), mock.patch.object(
            self.bot, "run_orpheus_catalog_search", new=mock.AsyncMock(return_value=payload)
        ) as catalog_search, mock.patch.object(
            self.bot.track_resolver,
            "resolve",
            return_value={"status": "ok", "artist": "Daft Punk", "title": "Get Lucky"},
        ) as resolve, mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock()
        ) as queue:
            await self.bot.dl_cmd(update, context)

        resolve.assert_called_once_with("Daft Punk - Get Lucky Radio Edit")
        catalog_search.assert_awaited_once_with(
            "Daft Punk Get Lucky Radio Edit", kind="track", limit=8
        )
        queue.assert_awaited_once()
        self.assertEqual(
            queue.await_args.kwargs["url"], "https://tidal.com/browse/track/1"
        )
        self.assertIn("Get Lucky", queue.await_args.kwargs["title"])

    async def test_streamrip_is_primary_only_for_verified_sources(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ), mock.patch.object(
            self.bot, "_queue_download_job", new=mock.AsyncMock(return_value=0)
        ) as queue_job:
            await self.bot.queue_lossless_dl(None, None, "Track", "https://deezer.com/track/1")
        queue_job.assert_awaited_once_with(
            None,
            None,
            "Track",
            "https://deezer.com/track/1",
            "music-streamrip-dl",
            status_message=None,
        )

    def test_exact_match_prefers_streamrip_ready_deezer_over_tidal(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        payload = {
            "services": {
                "tidal": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://tidal.com/browse/track/1",
                }],
                "deezer": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://deezer.com/track/2",
                }],
            }
        }
        with mock.patch.object(
            self.bot.streamrip_manager,
            "ready_for_url",
            side_effect=lambda url: "deezer.com" in url,
        ):
            winner, _, _, _ = self.bot.pick_orpheus_dl_match(
                payload, query_artist="Artist", query_title="Song"
            )
        self.assertEqual(winner["url"], "https://deezer.com/track/2")

    def test_pick_checks_all_three_and_prefers_tidal_qobuz_deezer(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        row = lambda svc, i: {  # noqa: E731
            "title": "Song", "artist": "Artist", "artists": ["Artist"],
            "url": f"https://{svc}.com/track/{i}",
            "service": svc,
        }
        payload = {
            "services": {
                "tidal": [row("tidal", 1)],
                "qobuz": [row("qobuz", 2)],
                "deezer": [row("deezer", 3)],
            }
        }
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner, tidal_rows, qobuz_rows, deezer_rows = self.bot.pick_orpheus_dl_match(
                payload, query_artist="Artist", query_title="Song"
            )
        # All three services were checked...
        self.assertEqual(len(tidal_rows), 1)
        self.assertEqual(len(qobuz_rows), 1)
        self.assertEqual(len(deezer_rows), 1)
        # ...and preference is Tidal, then Qobuz, then Deezer.
        self.assertEqual(winner["service"], "tidal")

    def test_pick_prefers_qobuz_when_tidal_absent(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        payload = {
            "services": {
                "tidal": [],
                "qobuz": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://play.qobuz.com/track/2", "service": "qobuz",
                }],
                "deezer": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://deezer.com/track/3", "service": "deezer",
                }],
            }
        }
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner, *_ = self.bot.pick_orpheus_dl_match(
                payload, query_artist="Artist", query_title="Song"
            )
        self.assertEqual(winner["service"], "qobuz")

    def test_pick_uses_single_source_hit(self):
        self.bot.DEEZER_LOSSLESS_READY = True
        payload = {
            "services": {
                "tidal": [],
                "qobuz": [],
                "deezer": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://deezer.com/track/3", "service": "deezer",
                }],
            }
        }
        winner, *_ = self.bot.pick_orpheus_dl_match(
            payload, query_artist="Artist", query_title="Song"
        )
        self.assertEqual(winner["url"], "https://deezer.com/track/3")

    def test_download_url_order_is_tidal_qobuz_deezer(self):
        result = {"store_ids": {"tidal": "1", "qobuz": "2", "deezer": "3"}}
        with mock.patch.object(
            streamrip_manager, "ready_sources", return_value={"tidal", "qobuz", "deezer"}
        ):
            source, url = streamrip_manager.download_url_for_result(result)
        self.assertEqual(source, "tidal")
        self.assertEqual(url, "https://tidal.com/browse/track/1")
        with mock.patch.object(
            streamrip_manager, "ready_sources", return_value={"qobuz", "deezer"}
        ):
            source, url = streamrip_manager.download_url_for_result(result)
        self.assertEqual(source, "qobuz")

    async def test_any_link_resolves_and_queues_lossless(self):
        note = mock.MagicMock()
        note.edit_text = mock.AsyncMock()
        note.message_id = 5
        message = types.SimpleNamespace(reply_text=mock.AsyncMock(return_value=note))
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        payload = {
            "services": {
                "tidal": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://tidal.com/browse/track/1",
                }],
                "deezer": [],
            }
        }
        with mock.patch.object(
            self.bot.link_metadata,
            "extract",
            return_value={"artist": "Artist", "title": "Song", "kind": "track"},
        ) as extract, mock.patch.object(
            self.bot,
            "run_orpheus_catalog_search",
            new=mock.AsyncMock(return_value=payload),
        ), mock.patch.object(
            self.bot,
            "queue_lossless_dl",
            new=mock.AsyncMock(return_value=0),
        ) as queue:
            rc = await self.bot.queue_any_link_dl(
                update, None, title="", url="https://artist.bandcamp.com/track/song"
            )
        extract.assert_called_once_with("https://artist.bandcamp.com/track/song")
        self.assertEqual(rc, 0)
        queue.assert_awaited_once()
        self.assertEqual(queue.await_args.kwargs["url"], "https://tidal.com/browse/track/1")
        self.assertEqual(queue.await_args.kwargs["title"], "Artist - Song")

    async def test_any_link_ai_fallback_when_keyless_fails(self):
        note = mock.MagicMock()
        note.edit_text = mock.AsyncMock()
        note.message_id = 5
        message = types.SimpleNamespace(reply_text=mock.AsyncMock(return_value=note))
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        payload = {
            "services": {
                "tidal": [{
                    "title": "Song", "artist": "Artist", "artists": ["Artist"],
                    "url": "https://tidal.com/browse/track/1",
                }],
                "deezer": [],
            }
        }
        with mock.patch.object(
            self.bot.link_metadata, "extract", return_value=None
        ), mock.patch.object(
            self.bot,
            "ai_extract_music_entity",
            return_value={"artist": "Artist", "title": "Song", "kind": "track"},
        ) as ai_extract, mock.patch.object(
            self.bot,
            "run_orpheus_catalog_search",
            new=mock.AsyncMock(return_value=payload),
        ), mock.patch.object(
            self.bot,
            "queue_lossless_dl",
            new=mock.AsyncMock(return_value=0),
        ):
            rc = await self.bot.queue_any_link_dl(
                update, None, title="", url="https://example.com/obscure"
            )
        ai_extract.assert_called_once()
        self.assertEqual(rc, 0)

    async def test_any_link_not_found_shows_purchase_links(self):
        note = mock.MagicMock()
        note.edit_text = mock.AsyncMock()
        note.message_id = 5
        message = types.SimpleNamespace(reply_text=mock.AsyncMock(return_value=note))
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        with mock.patch.object(
            self.bot.link_metadata,
            "extract",
            return_value={"artist": "Artist", "title": "Song", "kind": "track"},
        ), mock.patch.object(
            self.bot,
            "run_orpheus_catalog_search",
            new=mock.AsyncMock(return_value={"services": {"tidal": [], "deezer": []}}),
        ), mock.patch.object(
            self.bot.track_resolver,
            "purchase_links",
            return_value=[{"provider": "Bandcamp", "url": "https://x.bandcamp.com/track/song"}],
        ) as links, mock.patch.object(
            self.bot,
            "queue_lossless_dl",
            new=mock.AsyncMock(return_value=0),
        ) as queue:
            rc = await self.bot.queue_any_link_dl(
                update, None, title="", url="https://example.com/unknown"
            )
        links.assert_called_once()
        self.assertEqual(rc, 1)
        queue.assert_not_awaited()
        self.assertIn("Bandcamp", note.edit_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
