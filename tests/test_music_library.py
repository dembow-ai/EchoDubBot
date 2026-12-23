import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import music_library as ml
from test_orpheus_dl_query import load_bot_module


def make_audio(path: Path, name: str) -> str:
    path.mkdir(parents=True, exist_ok=True)
    target = path / name
    target.write_bytes(b"fakeaudio")
    return str(target)


class MusicLibraryTests(unittest.TestCase):
    def setUp(self):
        self.db = f"/tmp/libtest-{os.getpid()}-{unittest.TestCase.id(self).rsplit('.', 1)[-1]}.db"
        self.root = Path("/tmp") / f"libmusic-{os.getpid()}-{unittest.TestCase.id(self).rsplit('.', 1)[-1]}"
        if self.root.exists():
            import shutil

            shutil.rmtree(self.root)
        for p in (self.db,):
            if os.path.exists(p):
                os.remove(p)

    def tearDown(self):
        import shutil

        if os.path.exists(self.db):
            os.remove(self.db)
        if self.root.exists():
            shutil.rmtree(self.root)

    def test_add_find_exact_same_source(self):
        path = make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        ml.add_track(path, source="qobuz", url="https://www.qobuz.com/track/9",
                     job_title="Wraz. - Thump", chat_id="42", db_path=self.db)
        self.assertEqual(ml.find_track("Wraz. - Thump", source="qobuz", db_path=self.db), path)

    def test_find_is_strict_same_source(self):
        path = make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        ml.add_track(path, source="qobuz", db_path=self.db)
        self.assertEqual(ml.find_track("Wraz. - Thump", source="tidal", db_path=self.db), "")

    def test_find_token_fallback(self):
        path = make_audio(self.root / "qobuz", "Thump.flac")
        ml.add_track(path, source="qobuz", db_path=self.db)
        self.assertEqual(ml.find_track("Wraz. - Thump", source="qobuz", db_path=self.db), path)

    def test_find_ignores_missing_files(self):
        path = make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        ml.add_track(path, source="qobuz", db_path=self.db)
        os.remove(path)
        self.assertEqual(ml.find_track("Wraz. - Thump", source="qobuz", db_path=self.db), "")

    def test_history_and_delivery_log(self):
        path = make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        ml.add_track(path, source="qobuz", url="https://www.qobuz.com/track/9",
                     chat_id="42", db_path=self.db)
        rows = ml.history("42", db_path=self.db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://www.qobuz.com/track/9")
        self.assertEqual(ml.history("43", db_path=self.db), [])

    def test_scan_indexes_new_files(self):
        make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        make_audio(self.root / "tidal", "Other - Song.flac")
        result = ml.scan_library(root=str(self.root), db_path=self.db)
        self.assertEqual(result["added"], 2)
        # second scan is a no-op
        again = ml.scan_library(root=str(self.root), db_path=self.db)
        self.assertEqual(again["added"], 0)
        stats = ml.stats(db_path=self.db)
        self.assertEqual(stats["by_source"].get("qobuz"), 1)
        self.assertEqual(stats["by_source"].get("tidal"), 1)

    def test_cli_find_and_history(self):
        path = make_audio(self.root / "qobuz", "Wraz. - Thump.flac")
        env = dict(os.environ, ECHO_DUB_LIBRARY_DB=self.db)
        import subprocess

        subprocess.run(
            [sys.executable, str(Path(ml.__file__)), "add", "--path", path,
             "--source", "qobuz", "--url", "u1", "--chat", "7"],
            check=True, capture_output=True, env=env,
        )
        out = subprocess.run(
            [sys.executable, str(Path(ml.__file__)), "find", "Wraz. - Thump", "--source", "qobuz"],
            check=True, capture_output=True, text=True, env=env,
        )
        self.assertEqual(out.stdout.strip(), path)


class HistoryCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot._HISTORY_PICK_BY_TOKEN.clear()

    def tearDown(self):
        self.bot._HISTORY_PICK_BY_TOKEN.clear()

    async def test_history_lists_rows_with_resend_buttons(self):
        rows = [{
            "artist": "Wraz.", "title": "Thump", "source": "qobuz",
            "url": "https://www.qobuz.com/track/9", "path": "/x.flac",
            "size": 42_000_000, "job_title": "Wraz. - Thump", "sent_at": 1,
        }]
        message = types.SimpleNamespace(
            reply_text=mock.AsyncMock(return_value=types.SimpleNamespace(message_id=3))
        )
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        with mock.patch.object(self.bot, "is_allowed", return_value=True), mock.patch.object(
            self.bot, "maybe_send_id_once", new=mock.AsyncMock()
        ), mock.patch.object(
            self.bot.music_library, "history", return_value=rows
        ) as hist:
            await self.bot.history_cmd(update, None)
        hist.assert_called_once_with("99", 10)
        text = message.reply_text.await_args.args[0]
        self.assertIn("Wraz. - Thump", text)
        self.assertIn("Qobuz", text)
        kb = message.reply_text.await_args.kwargs["reply_markup"]
        buttons = [btn for row in kb.inline_keyboard for btn in row]
        self.assertEqual(len(buttons), 1)
        self.assertTrue(buttons[0].callback_data.startswith("his:"))

    async def test_resend_callback_requeues_original_url(self):
        self.bot._HISTORY_PICK_BY_TOKEN["tok123"] = {
            "url": "https://tidal.com/browse/track/1",
            "title": "Artist - Song",
            "chat_id": "99",
            "ts": 1,
        }
        q = types.SimpleNamespace(
            data="his:tok123",
            answer=mock.AsyncMock(),
            edit_message_text=mock.AsyncMock(),
        )
        update = types.SimpleNamespace(
            callback_query=q,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
            message=None,
        )
        context = types.SimpleNamespace()
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_history_resend_callback(update, context, "tok123")
        queue.assert_awaited_once()
        self.assertEqual(queue.await_args.kwargs["url"], "https://tidal.com/browse/track/1")
        self.assertEqual(queue.await_args.kwargs["title"], "Artist - Song")


if __name__ == "__main__":
    unittest.main()
