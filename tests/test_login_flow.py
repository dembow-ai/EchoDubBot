import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orpheus_dl_query import load_bot_module  # reuse the loader


def make_update(text: str):
    message = types.SimpleNamespace(
        text=text,
        message_id=42,
        reply_text=mock.AsyncMock(return_value=types.SimpleNamespace(message_id=7)),
    )
    return types.SimpleNamespace(
        message=message,
        effective_chat=types.SimpleNamespace(id=99),
        effective_user=types.SimpleNamespace(id=7),
        callback_query=None,
    )


class LoginFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot.LOGIN_SESSIONS.clear()

    def tearDown(self):
        self.bot.LOGIN_SESSIONS.clear()

    def test_login_card_marks_ready_sources(self):
        text, kb = self.bot.build_login_card({"qobuz", "tidal"})
        self.assertIn("✅ 🎵 Qobuz — ready", text)
        self.assertIn("✅ 🌊 Tidal — ready", text)
        self.assertIn("❌ 🎧 Deezer — not logged in", text)
        callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("login:qobuz", callbacks)
        self.assertIn("login:tidal", callbacks)
        self.assertIn("login:deezer", callbacks)
        self.assertIn("login:refresh", callbacks)

    def test_login_session_expires(self):
        self.bot.start_login_session(1, "qobuz", "email")
        self.bot.prune_login_sessions(now=int(__import__("time").time()) + 10_000)
        self.assertNotIn(1, self.bot.LOGIN_SESSIONS)

    async def test_qobuz_email_then_password_runs_login(self):
        self.bot.start_login_session(99, "qobuz", "email")
        session = self.bot.LOGIN_SESSIONS[99]
        self.assertEqual(session["step"], "email")
        update = make_update("me@example.com")
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(
                send_message=mock.AsyncMock(
                    return_value=types.SimpleNamespace(message_id=9)
                )
            )
        )
        with mock.patch.object(
            self.bot, "delete_user_message", new=mock.AsyncMock()
        ) as delete:
            handled = await self.bot.handle_login_text(update, context, "me@example.com")
        self.assertTrue(handled)
        delete.assert_awaited_once()
        session = self.bot.LOGIN_SESSIONS[99]
        self.assertEqual(session["step"], "password")
        self.assertEqual(session["data"]["email"], "me@example.com")

        update2 = make_update("hunter2")
        with mock.patch.object(
            self.bot,
            "run_music_login",
            new=mock.AsyncMock(return_value=(0, ["RESULT ready", "READY qobuz,tidal"])),
        ) as run, mock.patch.object(
            self.bot, "delete_user_message", new=mock.AsyncMock()
        ) as delete:
            handled = await self.bot.handle_login_text(update2, context, "hunter2")
        self.assertTrue(handled)
        delete.assert_awaited_once()
        run.assert_awaited_once()
        self.assertEqual(
            run.await_args.kwargs["env_extra"],
            {"QOBUZ_EMAIL": "me@example.com", "QOBUZ_PASSWORD": "hunter2"},
        )
        self.assertNotIn(99, self.bot.LOGIN_SESSIONS)

    async def test_qobuz_token_paste_skips_password(self):
        self.bot.start_login_session(99, "qobuz", "email")
        token = "M" * 48
        update = make_update(token)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(
                send_message=mock.AsyncMock(
                    return_value=types.SimpleNamespace(message_id=9)
                )
            )
        )
        with mock.patch.object(
            self.bot,
            "run_music_login",
            new=mock.AsyncMock(return_value=(0, ["RESULT ready", "READY qobuz"])),
        ) as run, mock.patch.object(
            self.bot, "delete_user_message", new=mock.AsyncMock()
        ):
            handled = await self.bot.handle_login_text(update, context, token)
        self.assertTrue(handled)
        self.assertNotIn(99, self.bot.LOGIN_SESSIONS)
        run.assert_awaited_once()
        self.assertEqual(run.await_args.args[0], ["qobuz-token"])
        self.assertEqual(run.await_args.kwargs["env_extra"], {"QOBUZ_TOKEN": token})

    async def test_cancel_clears_session(self):
        self.bot.start_login_session(99, "deezer", "arl")
        update = make_update("cancel")
        handled = await self.bot.handle_login_text(update, None, "cancel")
        self.assertTrue(handled)
        self.assertNotIn(99, self.bot.LOGIN_SESSIONS)

    async def test_deezer_arl_passed_via_env(self):
        self.bot.start_login_session(99, "deezer", "arl")
        update = make_update("0" * 32)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(
                send_message=mock.AsyncMock(
                    return_value=types.SimpleNamespace(message_id=9)
                )
            )
        )
        with mock.patch.object(
            self.bot,
            "run_music_login",
            new=mock.AsyncMock(return_value=(0, ["RESULT ready", "READY deezer"])),
        ) as run, mock.patch.object(
            self.bot, "delete_user_message", new=mock.AsyncMock()
        ):
            handled = await self.bot.handle_login_text(update, context, "0" * 32)
        self.assertTrue(handled)
        self.assertEqual(
            run.await_args.kwargs["env_extra"], {"DEEZER_ARL": "0" * 32}
        )

    def test_login_line_extractor(self):
        lines = ["STEP saving", "LOGIN_URL https://x", "RESULT ready", "READY qobuz"]
        self.assertEqual(self.bot.login_line(lines, "LOGIN_URL "), "https://x")
        self.assertEqual(self.bot.login_line(lines, "RESULT "), "ready")
        self.assertEqual(self.bot.login_line(lines, "READY "), "qobuz")
        self.assertEqual(self.bot.login_line(lines, "MISSING "), "")


if __name__ == "__main__":
    unittest.main()
