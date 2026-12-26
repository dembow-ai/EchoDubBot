import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import music_library as ml
import track_resolver
from test_orpheus_dl_query import load_bot_module


class ResolverCacheTests(unittest.TestCase):
    def setUp(self):
        track_resolver._RESOLVE_CACHE.clear()

    def tearDown(self):
        track_resolver._RESOLVE_CACHE.clear()

    def test_second_call_is_cached(self):
        with mock.patch.object(
            track_resolver, "_resolve_uncached", return_value={"status": "ok"}
        ) as inner:
            first = track_resolver.resolve("Daft Punk - Get Lucky")
            second = track_resolver.resolve("Daft Punk - Get Lucky")
        inner.assert_called_once()
        self.assertEqual(first, second)

    def test_different_query_bypasses_cache(self):
        with mock.patch.object(
            track_resolver, "_resolve_uncached", return_value={"status": "ok"}
        ) as inner:
            track_resolver.resolve("A - B")
            track_resolver.resolve("C - D")
        self.assertEqual(inner.call_count, 2)

    def test_expired_entry_refetches(self):
        track_resolver._RESOLVE_CACHE["a - b"] = (0.0, {"status": "stale"})
        with mock.patch.object(
            track_resolver, "_resolve_uncached", return_value={"status": "ok"}
        ) as inner:
            out = track_resolver.resolve("A - B")
        inner.assert_called_once()
        self.assertEqual(out["status"], "ok")


class PrefsTests(unittest.TestCase):
    def setUp(self):
        self.db = f"/tmp/prefs-{unittest.TestCase.id(self).rsplit('.', 1)[-1]}-{id(self)}.db"
        if os.path.exists(self.db):
            os.remove(self.db)

    def tearDown(self):
        if os.path.exists(self.db):
            os.remove(self.db)

    def test_pref_roundtrip(self):
        self.assertIsNone(ml.get_pref("99", "lossy320", db_path=self.db))
        ml.set_pref("99", "lossy320", "1", db_path=self.db)
        self.assertEqual(ml.get_pref("99", "lossy320", db_path=self.db), "1")
        ml.set_pref("99", "lossy320", "0", db_path=self.db)
        self.assertEqual(ml.get_pref("99", "lossy320", db_path=self.db), "0")

    def test_prefs_are_per_chat(self):
        ml.set_pref("99", "preview", "1", db_path=self.db)
        self.assertIsNone(ml.get_pref("100", "preview", db_path=self.db))


class PerUserSettingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()

    def test_settings_keyboard_reflects_per_chat_pref(self):
        chat_id = f"cfg{id(self)}"
        self.addCallbackCleanup = None
        with mock.patch.object(
            self.bot.music_library, "get_pref", return_value="1"
        ) as get_pref:
            _, kb = self.bot.build_login_card if False else (None, None)
            kb = self.bot.build_settings_keyboard(chat_id)
        # lossy "1" and album_zip default "1" -> ON marks; preview "1" -> ON
        labels = [btn.text for row in kb.inline_keyboard for btn in row]
        self.assertIn("✅ 320 kbps ON", labels)
        get_pref.assert_called()

    async def test_lossy_toggle_writes_per_chat(self):
        q = types.SimpleNamespace(
            data="lossy:on",
            answer=mock.AsyncMock(),
            edit_message_text=mock.AsyncMock(),
        )
        update = types.SimpleNamespace(
            callback_query=q, effective_chat=types.SimpleNamespace(id=77)
        )
        with mock.patch.object(
            self.bot, "write_user_pref"
        ) as write_pref, mock.patch.object(
            self.bot.music_library, "get_pref", return_value=None
        ):
            await self.bot.on_settings_callback(update, None)
        write_pref.assert_called_once_with(77, "lossy320", "1")


class RetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot._RETRY_BY_TOKEN.clear()

    def tearDown(self):
        self.bot._RETRY_BY_TOKEN.clear()

    def test_register_retry_token_roundtrip(self):
        token = self.bot.register_retry_token("https://tidal.com/browse/track/1", "A - B", "99")
        self.assertIn(token, self.bot._RETRY_BY_TOKEN)
        self.assertEqual(self.bot._RETRY_BY_TOKEN[token]["url"], "https://tidal.com/browse/track/1")

    async def test_retry_callback_requeues(self):
        token = self.bot.register_retry_token(
            "https://tidal.com/browse/track/1", "A - B", "99"
        )
        q = types.SimpleNamespace(
            data=f"rty:{token}", answer=mock.AsyncMock()
        )
        update = types.SimpleNamespace(
            callback_query=q,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
            message=None,
        )
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_retry_callback(update, None, token)
        queue.assert_awaited_once()
        self.assertEqual(queue.await_args.kwargs["url"], "https://tidal.com/browse/track/1")

    async def test_retry_callback_rejects_other_chat(self):
        token = self.bot.register_retry_token("https://x/1", "A - B", "99")
        q = types.SimpleNamespace(data=f"rty:{token}", answer=mock.AsyncMock())
        update = types.SimpleNamespace(
            callback_query=q,
            effective_chat=types.SimpleNamespace(id=111),
            effective_user=types.SimpleNamespace(id=7),
            message=None,
        )
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_retry_callback(update, None, token)
        queue.assert_not_awaited()
        q.answer.assert_awaited_once()


class AnyLinkEmptyEntityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()

    async def test_empty_entity_falls_through_to_ai(self):
        note = types.SimpleNamespace(edit_text=mock.AsyncMock())
        message = types.SimpleNamespace(reply_text=mock.AsyncMock(return_value=note))
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        payload = {"services": {"tidal": [{
            "title": "Song", "artist": "Artist", "artists": ["Artist"],
            "url": "https://tidal.com/browse/track/1",
        }], "qobuz": [], "deezer": []}}
        with mock.patch.object(
            self.bot.link_metadata, "extract", return_value={"artist": "", "title": "", "kind": "album"}
        ), mock.patch.object(
            self.bot, "ai_extract_music_entity",
            return_value={"artist": "Artist", "title": "Song", "kind": "track"},
        ) as ai, mock.patch.object(
            self.bot, "run_orpheus_catalog_search", new=mock.AsyncMock(return_value=payload)
        ), mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            rc = await self.bot.queue_any_link_dl(update, None, title="", url="https://open.spotify.com/album/x")
        ai.assert_called_once()
        self.assertEqual(rc, 0)
        self.assertEqual(queue.await_args.kwargs["url"], "https://tidal.com/browse/track/1")


class MatchStylingTests(unittest.TestCase):
    def setUp(self):
        self.bot = load_bot_module()

    def test_artist_punctuation_styling_matches(self):
        # Catalog "J:Kenzo" vs query "JKenzo" (colon deleted, not spaced)
        self.assertTrue(self.bot.artist_exact_match("JKenzo", ["J:Kenzo"], ""))
        self.assertTrue(self.bot.artist_exact_match("J:Kenzo", ["JKenzo"], "JKenzo"))
        # "P!nk" is NOT "Pink" (different letters) — must stay unmatched
        self.assertFalse(self.bot.artist_exact_match("Pink", ["P!nk"], ""))
        self.assertTrue(self.bot.artist_exact_match("LSD", ["L.S.D."], ""))

    def test_artist_exact_still_guards_wrong_artist(self):
        self.assertFalse(self.bot.artist_exact_match("Torcha", ["Zeds Dead"], "Zeds Dead"))
        self.assertFalse(self.bot.artist_exact_match("", ["J:Kenzo"], "J:Kenzo"))

    def test_title_compact_fallback(self):
        self.assertTrue(self.bot.title_exact_match("L.S.D", "LSD"))
        self.assertFalse(self.bot.title_exact_match("Zbantu Shake", "Battlefield"))

    def test_100_percent_match_jkenzo_row(self):
        row = {
            "artist": "J:Kenzo",
            "artists": ["J:Kenzo"],
            "title": "Zbantu Shake (Original Mix)",
        }
        self.assertTrue(
            self.bot.is_100_percent_catalog_match(
                query_artist="JKenzo", query_title="Zbantu Shake (Original Mix)", candidate=row
            )
        )


class VerifyStreamingCandidatesTests(unittest.TestCase):
    def setUp(self):
        self.bot = load_bot_module()

    def test_duration_anchor_accepts_containment_match(self):
        # The Mentira case: catalog title is a superstring, artist a substring.
        payload = {"services": {"tidal": [{
            "artist": "Marcos Valle",
            "title": "Mentira (Chega De Mentira)",
            "duration": 223,
            "url": "https://tidal.com/browse/track/9",
        }], "qobuz": [], "deezer": []}}
        entity = {"artist": "Mariana Matsui, Marcos Valle", "title": "Mentira", "duration": 223}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertIsNotNone(winner)
        self.assertEqual(winner["service"], "tidal")

    def test_duration_mismatch_rejects(self):
        payload = {"services": {"tidal": [{
            "artist": "Marcos Valle", "title": "Mentira (Chega De Mentira)",
            "duration": 180, "url": "https://tidal.com/browse/track/9",
        }]}}
        entity = {"artist": "Marcos Valle", "title": "Mentira", "duration": 223}
        self.assertIsNone(self.bot.verify_streaming_candidates(payload, entity))

    def test_wrong_artist_rejects(self):
        payload = {"services": {"tidal": [{
            "artist": "Someone Else", "title": "Mentira",
            "duration": 223, "url": "https://tidal.com/browse/track/9",
        }]}}
        entity = {"artist": "Marcos Valle", "title": "Mentira", "duration": 223}
        self.assertIsNone(self.bot.verify_streaming_candidates(payload, entity))

    def test_prefers_ready_source_order(self):
        payload = {"services": {
            "tidal": [{"artist": "Marcos Valle", "title": "Mentira", "duration": 223,
                       "url": "https://tidal.com/browse/track/1"}],
            "qobuz": [{"artist": "Marcos Valle", "title": "Mentira", "duration": 223,
                       "url": "https://play.qobuz.com/track/2"}],
        }}
        entity = {"artist": "Marcos Valle", "title": "Mentira", "duration": 223}
        with mock.patch.object(
            self.bot.streamrip_manager,
            "ready_for_url",
            side_effect=lambda u: "qobuz" in u,
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertEqual(winner["service"], "qobuz")

    def test_no_duration_still_verifies_by_containment(self):
        payload = {"services": {"deezer": [{
            "artist": "CCFX", "title": "The One to Wait (Sunday of Existence Mix)",
            "url": "https://www.deezer.com/track/3",
        }]}}
        entity = {"artist": "CCFX", "title": "The One to Wait"}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertEqual(winner["service"], "deezer")

    def test_unready_source_not_chosen(self):
        payload = {"services": {"tidal": [{
            "artist": "Marcos Valle", "title": "Mentira",
            "duration": 223, "url": "https://tidal.com/browse/track/1",
        }]}}
        entity = {"artist": "Marcos Valle", "title": "Mentira", "duration": 223}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=False
        ):
            self.assertIsNone(self.bot.verify_streaming_candidates(payload, entity))


class VerifyUkgDubstepRegressionTests(unittest.TestCase):
    """Cases surfaced by the UKG / 140 dubstep tune sweep."""

    def setUp(self):
        self.bot = load_bot_module()

    def test_single_token_artist_in_longer_name_rejected(self):
        # "Mala - Alicia" must not match "La Mala Senda - Alicia".
        payload = {"services": {"tidal": [{
            "artist": "La Mala Senda", "title": "Alicia",
            "duration": 300, "url": "https://tidal.com/browse/track/5",
        }]}}
        entity = {"artist": "Mala", "title": "Alicia"}
        self.assertIsNone(self.bot.verify_streaming_candidates(payload, entity))

    def test_row_title_shorter_than_query_rejected_without_duration(self):
        # "Stone Cold Crazy" vs "Stone Cold" is not a safe match unanchored.
        payload = {"services": {"tidal": [{
            "artist": "Groove Chronicles (Noodles)", "title": "Stone Cold",
            "url": "https://tidal.com/browse/track/6",
        }]}}
        entity = {"artist": "Groove Chronicles", "title": "Stone Cold Crazy"}
        self.assertIsNone(self.bot.verify_streaming_candidates(payload, entity))

    def test_multi_artist_query_accepts_single_credited_artist(self):
        # "Benga & Coki - Night" -> catalog credits "Benga - Night".
        payload = {"services": {"tidal": [{
            "artist": "Benga", "title": "Night",
            "url": "https://tidal.com/browse/track/7",
        }]}}
        entity = {"artist": "Benga & Coki", "title": "Night"}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertEqual(winner["service"], "tidal")

    def test_superstring_title_accepts_without_duration(self):
        # "Gorgon" -> "Gorgon Sound" (row title contains full query title).
        payload = {"services": {"tidal": [{
            "artist": "Horsepower Productions", "title": "Gorgon Sound",
            "url": "https://tidal.com/browse/track/8",
        }]}}
        entity = {"artist": "Horsepower Productions", "title": "Gorgon"}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertIsNotNone(winner)

    def test_duration_anchor_still_allows_containment_artist(self):
        payload = {"services": {"tidal": [{
            "artist": "Zed Bias", "title": "Neighbourhood (Radio Mix)",
            "duration": 320, "url": "https://tidal.com/browse/track/9",
        }]}}
        entity = {"artist": "Zed Bias", "title": "Neighbourhood", "duration": 321}
        with mock.patch.object(
            self.bot.streamrip_manager, "ready_for_url", return_value=True
        ):
            winner = self.bot.verify_streaming_candidates(payload, entity)
        self.assertIsNotNone(winner)


class ErrorHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot._ERROR_NOTIFY_COOLDOWN.clear()

    def tearDown(self):
        self.bot._ERROR_NOTIFY_COOLDOWN.clear()

    async def test_error_dms_managers_with_cooldown(self):
        context = types.SimpleNamespace(
            error=RuntimeError("boom"),
            bot=types.SimpleNamespace(send_message=mock.AsyncMock()),
        )
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=42))
        with mock.patch.object(self.bot, "USER_MANAGER_IDS", {"555"}, create=True):
            await self.bot.on_bot_error(update, context)
            await self.bot.on_bot_error(update, context)
        self.assertEqual(context.bot.send_message.await_count, 1)
        text = context.bot.send_message.await_args.args[1]
        self.assertIn("RuntimeError", text)
        self.assertIn("chat 42", text)


if __name__ == "__main__":
    unittest.main()
