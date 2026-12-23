import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orpheus_dl_query import load_bot_module


def make_update(text: str, chat_id: int = 555, user_id: int = 555, chat_type: str = "private"):
    message = types.SimpleNamespace(
        text=text,
        message_id=11,
        reply_text=mock.AsyncMock(return_value=types.SimpleNamespace(message_id=12)),
    )
    return types.SimpleNamespace(
        message=message,
        effective_chat=types.SimpleNamespace(id=chat_id, type=chat_type),
        effective_user=types.SimpleNamespace(id=user_id),
        callback_query=None,
    )


def make_context():
    return types.SimpleNamespace(
        bot=types.SimpleNamespace(
            send_message=mock.AsyncMock(return_value=types.SimpleNamespace(message_id=9)),
            delete_message=mock.AsyncMock(),
        ),
        application=types.SimpleNamespace(),
        args=[],
    )


class PasswordGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot.PENDING_PASSWORD_AUTH.clear()
        self.bot.PENDING_PASSWORD_INVITE.clear()
        self.bot.PASSWORD_ATTEMPTS.clear()

    def tearDown(self):
        self.bot.PENDING_PASSWORD_AUTH.clear()
        self.bot.PENDING_PASSWORD_INVITE.clear()
        self.bot.PASSWORD_ATTEMPTS.clear()

    async def test_unauthorized_start_prompts_password_and_stashes_invite(self):
        update = make_update("/start")
        context = make_context()
        context.args = ["a" * 32]
        with mock.patch.object(self.bot, "is_allowed", return_value=False), mock.patch.object(
            self.bot, "redeem_invite_token", new=mock.MagicMock()
        ) as redeem:
            await self.bot.start(update, context)
        redeem.assert_not_called()
        self.assertIn(555, self.bot.PENDING_PASSWORD_AUTH)
        self.assertEqual(self.bot.PENDING_PASSWORD_INVITE[555], "a" * 32)
        prompt = update.message.reply_text.await_args.args[0]
        self.assertIn("access password", prompt)

    async def test_correct_password_grants_access_and_redeems_invite(self):
        self.bot.register_password_pending(555, "b" * 32)
        update = make_update("bonkdj")
        context = make_context()
        with mock.patch.object(
            self.bot, "read_dynamic_allowed_ids", return_value=set()
        ) as read_dyn, mock.patch.object(
            self.bot, "write_dynamic_allowed_ids"
        ) as write_dyn, mock.patch.object(
            self.bot, "read_invite_redeem_blocklist", return_value=set()
        ), mock.patch.object(
            self.bot, "redeem_invite_token", return_value="Access granted via invite."
        ) as redeem, mock.patch.object(
            self.bot, "log_admin_action"
        ), mock.patch.object(
            self.bot, "sync_commands_for_private_chat", new=mock.AsyncMock()
        ):
            handled = await self.bot.handle_password_auth(update, context, "bonkdj")
        self.assertTrue(handled)
        granted_ids = write_dyn.call_args.args[0]
        self.assertIn("555", granted_ids)
        redeem.assert_called_once()
        self.assertEqual(redeem.call_args.args[1], "b" * 32)
        self.assertNotIn(555, self.bot.PENDING_PASSWORD_AUTH)
        texts = [call.args[0] for call in update.message.reply_text.await_args_list]
        self.assertTrue(any("Access granted" in t for t in texts))
        self.assertTrue(any("Home menu" in t for t in texts))

    async def test_wrong_password_counts_attempts_then_locks(self):
        self.bot.register_password_pending(555)
        update = make_update("wrong")
        context = make_context()
        with mock.patch.object(self.bot, "log_admin_action"):
            for i in range(self.bot.PASSWORD_AUTH_MAX_ATTEMPTS - 1):
                handled = await self.bot.handle_password_auth(update, context, "wrong")
                self.assertTrue(handled)
            last = await self.bot.handle_password_auth(update, context, "wrong")
        self.assertTrue(last)
        reply = update.message.reply_text.await_args.args[0]
        self.assertIn("Too many wrong attempts", reply)
        info = self.bot.PASSWORD_ATTEMPTS[555]
        self.assertGreater(info["locked_until"], 0)
        self.assertIn(555, self.bot.PENDING_PASSWORD_AUTH)

    async def test_revoked_user_cannot_join_with_password(self):
        self.bot.register_password_pending(555)
        update = make_update("bonkdj")
        context = make_context()
        with mock.patch.object(
            self.bot, "read_invite_redeem_blocklist", return_value={"555"}
        ), mock.patch.object(self.bot, "log_admin_action"):
            handled = await self.bot.handle_password_auth(update, context, "bonkdj")
        self.assertTrue(handled)
        texts = [call.args[0] for call in update.message.reply_text.await_args_list]
        self.assertTrue(any("revoked" in t for t in texts))
        self.assertFalse(any("Home menu" in t for t in texts))

    async def test_on_message_unauthorized_gets_password_prompt(self):
        update = make_update("hello")
        context = make_context()
        with mock.patch.object(self.bot, "is_allowed", return_value=False), mock.patch.object(
            self.bot, "maybe_send_id_once", new=mock.AsyncMock()
        ):
            await self.bot.on_message(update, context)
        self.assertIn(555, self.bot.PENDING_PASSWORD_AUTH)
        prompt = update.message.reply_text.await_args.args[0]
        self.assertIn("access password", prompt)

    async def test_on_message_intercepts_pending_password_before_gate(self):
        self.bot.register_password_pending(555)
        update = make_update("bonkdj")
        context = make_context()
        with mock.patch.object(self.bot, "is_allowed", return_value=False), mock.patch.object(
            self.bot, "read_dynamic_allowed_ids", return_value={"555"}
        ), mock.patch.object(
            self.bot, "write_dynamic_allowed_ids"
        ), mock.patch.object(
            self.bot, "read_invite_redeem_blocklist", return_value=set()
        ), mock.patch.object(
            self.bot, "log_admin_action"
        ), mock.patch.object(
            self.bot, "sync_commands_for_private_chat", new=mock.AsyncMock()
        ), mock.patch.object(
            self.bot, "maybe_send_id_once", new=mock.AsyncMock()
        ) as maybe_id:
            await self.bot.on_message(update, context)
        maybe_id.assert_not_awaited()
        self.assertNotIn(555, self.bot.PENDING_PASSWORD_AUTH)


if __name__ == "__main__":
    unittest.main()
