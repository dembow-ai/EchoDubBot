import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import music_library as ml
from test_orpheus_dl_query import load_bot_module

LIB_SCRIPT = Path(ml.__file__).resolve()


class MusicLibraryErrorTests(unittest.TestCase):
    def setUp(self):
        self.db = f"/tmp/liberr-{id(self)}.db"
        if os.path.exists(self.db):
            os.remove(self.db)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(self.db + suffix):
                os.remove(self.db + suffix)

    def tearDown(self):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(self.db + suffix):
                os.remove(self.db + suffix)

    def test_add_track_rejects_directory(self):
        with self.assertRaises(IsADirectoryError):
            ml.add_track("/tmp", db_path=self.db)

    def test_add_track_rejects_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            ml.add_track("/tmp/does-not-exist-xyz.flac", db_path=self.db)

    def test_find_empty_or_punctuation_query_returns_empty(self):
        path = "/tmp/liberr-song.flac"
        Path(path).write_bytes(b"x")
        try:
            ml.add_track(path, source="qobuz", db_path=self.db)
            self.assertEqual(ml.find_track("", db_path=self.db), "")
            self.assertEqual(ml.find_track("!!! ???", db_path=self.db), "")
        finally:
            os.remove(path)

    def test_find_never_crashes_on_quote_heavy_query(self):
        path = "/tmp/liberr-song.flac"
        Path(path).write_bytes(b"x")
        try:
            ml.add_track(path, source="qobuz", db_path=self.db)
            weird = "O'Brien - \"Don't\" ; DROP TABLE tracks; --"
            self.assertIsInstance(ml.find_track(weird, db_path=self.db), str)
        finally:
            os.remove(path)

    def test_wal_mode_enabled(self):
        conn = ml.connect(self.db)
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(str(mode).lower(), "wal")

    def test_concurrent_writers_all_succeed(self):
        base = "/tmp/liberr-conc"
        Path(base).mkdir(exist_ok=True)
        paths = []
        for i in range(6):
            p = f"{base}/Track {i:02d}.flac"
            Path(p).write_bytes(b"x")
            paths.append(p)
        env = dict(os.environ, ECHO_DUB_LIBRARY_DB=self.db)
        procs = [
            subprocess.Popen(
                [sys.executable, str(LIB_SCRIPT), "add", "--path", p, "--source", "qobuz"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env,
            )
            for p in paths
        ]
        errors = [proc.communicate()[1] for proc in procs]
        codes = [proc.returncode for proc in procs]
        self.assertEqual(codes, [0] * 6, f"stderr: {errors}")
        stats = ml.stats(db_path=self.db)
        self.assertEqual(stats["tracks"], 6)
        for p in paths:
            os.remove(p)
        os.rmdir(base)

    def test_cli_clean_error_for_missing_file(self):
        env = dict(os.environ, ECHO_DUB_LIBRARY_DB=self.db)
        proc = subprocess.run(
            [sys.executable, str(LIB_SCRIPT), "add", "--path", "/tmp/nope-xyz.flac"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("file not found", proc.stderr)

    def test_cli_clean_error_for_directory(self):
        env = dict(os.environ, ECHO_DUB_LIBRARY_DB=self.db)
        proc = subprocess.run(
            [sys.executable, str(LIB_SCRIPT), "add", "--path", "/tmp"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)

    def test_cli_find_no_match_exit_code(self):
        env = dict(os.environ, ECHO_DUB_LIBRARY_DB=self.db)
        proc = subprocess.run(
            [sys.executable, str(LIB_SCRIPT), "find", "Nothing - Here"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.strip(), "")


class BotCallbackErrorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = load_bot_module()
        self.bot._RETRY_BY_TOKEN.clear()
        self.bot._HISTORY_PICK_BY_TOKEN.clear()

    def tearDown(self):
        self.bot._RETRY_BY_TOKEN.clear()
        self.bot._HISTORY_PICK_BY_TOKEN.clear()

    @staticmethod
    def _q(data: str) -> types.SimpleNamespace:
        return types.SimpleNamespace(data=data, answer=mock.AsyncMock())

    @staticmethod
    def _update(chat_id: int) -> types.SimpleNamespace:
        return types.SimpleNamespace(
            callback_query=None,
            effective_chat=types.SimpleNamespace(id=chat_id),
            effective_user=types.SimpleNamespace(id=7),
            message=None,
        )

    async def test_retry_expired_token_answers_alert(self):
        q = self._q("rty:gone")
        update = self._update(99)
        update.callback_query = q
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_retry_callback(update, None, "gone")
        queue.assert_not_awaited()
        self.assertIn("Expired", q.answer.await_args.args[0])

    async def test_retry_empty_url_refused(self):
        self.bot._RETRY_BY_TOKEN["t"] = {"url": "", "title": "", "chat_id": "99", "ts": 1}
        q = self._q("rty:t")
        update = self._update(99)
        update.callback_query = q
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_retry_callback(update, None, "t")
        queue.assert_not_awaited()

    async def test_history_resend_expired_token_answers_alert(self):
        q = self._q("his:gone")
        update = self._update(99)
        update.callback_query = q
        with mock.patch.object(
            self.bot, "queue_lossless_dl", new=mock.AsyncMock(return_value=0)
        ) as queue:
            await self.bot.handle_history_resend_callback(update, None, "gone")
        queue.assert_not_awaited()
        self.assertIn("Expired", q.answer.await_args.args[0])

    async def test_history_cmd_db_failure_degrades(self):
        message = types.SimpleNamespace(reply_text=mock.AsyncMock())
        update = types.SimpleNamespace(
            message=message,
            effective_chat=types.SimpleNamespace(id=99),
            effective_user=types.SimpleNamespace(id=7),
        )
        with mock.patch.object(self.bot, "is_allowed", return_value=True), mock.patch.object(
            self.bot, "maybe_send_id_once", new=mock.AsyncMock()
        ), mock.patch.object(
            self.bot.music_library, "history", side_effect=RuntimeError("db corrupt")
        ):
            await self.bot.history_cmd(update, None)
        reply = message.reply_text.await_args.args[0]
        self.assertIn("History unavailable", reply)

    async def test_on_bot_error_handles_none_error_and_bad_manager_ids(self):
        context = types.SimpleNamespace(
            error=None,
            bot=types.SimpleNamespace(send_message=mock.AsyncMock(side_effect=ValueError("bad id"))),
        )
        with mock.patch.object(self.bot, "USER_MANAGER_IDS", {"not-a-number", "555"}, create=True):
            await self.bot.on_bot_error(None, context)  # must not raise
        # send_message attempted for the numeric id, ValueError swallowed
        self.assertEqual(context.bot.send_message.await_count, 1)
        self.assertEqual(context.bot.send_message.await_args.args[0], 555)

    def test_read_user_spek_corrupt_json_falls_back(self):
        with mock.patch.object(
            self.bot.music_library, "get_pref", return_value="{not json"
        ):
            spek = self.bot.read_user_spek("99")
        self.assertIsNone(spek)

    def test_read_user_pref_db_failure_returns_none(self):
        with mock.patch.object(
            self.bot.music_library, "get_pref", side_effect=RuntimeError("locked")
        ):
            self.assertIsNone(self.bot.read_user_pref(99, "preview"))
        # and the bool helper falls back to the global reader
        with mock.patch.object(
            self.bot.music_library, "get_pref", side_effect=RuntimeError("locked")
        ), mock.patch.object(self.bot, "read_preview_pref", return_value=True):
            self.assertTrue(self.bot.read_pref_bool(99, "preview", self.bot.read_preview_pref))


if __name__ == "__main__":
    unittest.main()
