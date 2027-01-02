"""Damaged settings files and databases: nothing is wiped, and AURON recovers."""
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import safe_store, secret_store, settings_store  # noqa: E402
from core.data import database  # noqa: E402
from core.memory import session_search  # noqa: E402
from core.neural_memory.store import MemoryStore  # noqa: E402

GARBAGE = b"\x00garbage" * 600


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        fresh = mock.patch.object(safe_store, "_checked", set())
        fresh.start()
        self.addCleanup(fresh.stop)

    def restart(self):
        """Databases are checked once per run; pretend AURON was started again."""
        safe_store._checked.clear()


class SettingsTests(Folder):
    KEYS = {"gemini_api_key": "K" * 39, "discord_token": "D"}

    def setUp(self):
        super().setUp()
        self.file = self.dir / "api_keys.json"

    def saved(self):
        """What is in the file itself, without recovery from the copy."""
        return secret_store.open_settings(json.loads(self.file.read_text()))[0]

    def test_half_written_settings_are_restored(self):
        safe_store.write_json(self.file, self.KEYS)
        self.file.write_text(self.file.read_text()[:-30])
        self.assertEqual(safe_store.read_json(self.file), self.KEYS)
        self.assertEqual(self.saved(), self.KEYS)
        self.assertTrue((self.dir / "api_keys.json.corrupt").exists())

    def test_saving_one_setting_keeps_the_keys_of_a_damaged_file(self):
        safe_store.write_json(self.file, self.KEYS)
        self.file.write_bytes(b"")
        with mock.patch.object(settings_store, "API_FILE", self.file):
            self.assertEqual(settings_store.save_speech_speed(1.2)["errors"], [])
        self.assertEqual(self.saved(), {**self.KEYS, "speech_speed": 1.2})

    def test_damaged_file_without_a_copy_is_kept_aside(self):
        self.file.write_text('{"gemini_api_key": "KKK')
        safe_store.update_json(self.file, {"a": 1})
        self.assertEqual(json.loads(self.file.read_text()), {"a": 1})
        self.assertIn("KKK", (self.dir / "api_keys.json.corrupt").read_text())

    def test_settings_from_before_this_version_get_a_copy_when_read(self):
        self.file.write_text(json.dumps(self.KEYS))
        safe_store.read_json(self.file)
        self.file.write_text("{")
        self.assertEqual(safe_store.read_json(self.file), self.KEYS)

    def test_byte_order_mark_is_not_damage(self):
        self.file.write_text(json.dumps(self.KEYS), encoding="utf-8-sig")
        self.assertEqual(safe_store.read_json(self.file), self.KEYS)
        self.assertFalse((self.dir / "api_keys.json.corrupt").exists())

    def test_unreadable_file_is_never_overwritten(self):
        safe_store.write_json(self.file, self.KEYS)
        with mock.patch.object(safe_store, "_read_bytes", side_effect=PermissionError("in use")), \
                mock.patch.object(settings_store, "API_FILE", self.file):
            self.assertTrue(settings_store.save_speech_speed(1.2)["errors"])
            self.assertTrue(settings_store.save_providers({"tts_engine": "kokoro"})["errors"])
        self.assertEqual(self.saved(), self.KEYS)

    def test_a_removed_key_does_not_survive_in_the_copy(self):
        safe_store.write_json(self.file, self.KEYS)
        safe_store.update_json(self.file, lambda d: d.pop("discord_token"))
        self.assertNotIn("discord_token", safe_store.backup_path(self.file).read_text())

    def test_simultaneous_saves_all_survive(self):
        threads = [threading.Thread(target=safe_store.update_json, args=(self.file, {f"k{i}": i}))
                   for i in range(12)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(safe_store.read_json(self.file)), 12)


class DatabaseTests(Folder):
    def test_content_database_works_from_worker_threads(self):
        db = database.Database(self.dir / "c.db")
        self.addCleanup(db.close)
        db.init_schema()
        errors = []

        def work():
            try:
                db.add_task(title="from a tool")
            except Exception as e:
                errors.append(e)
            finally:
                db.close()

        threads = [threading.Thread(target=work) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(db.list_tasks()), 4)

    def test_damaged_memory_is_restored_from_the_copy(self):
        path = self.dir / "m.db"
        store = MemoryStore(path)
        store.add("fact", "likes tea", {})
        store.close()
        self.restart()
        MemoryStore(path).close()            # a healthy start makes the copy
        path.write_bytes(GARBAGE)
        self.restart()
        store = MemoryStore(path)
        self.addCleanup(store.close)
        self.assertEqual([m.text for m in store.list()], ["likes tea"])
        self.assertTrue((self.dir / "m.db.corrupt").exists())

    def test_damaged_page_inside_the_file_is_noticed(self):
        path = self.dir / "p.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE t(x)")
            conn.executemany("INSERT INTO t VALUES(?)", [("row" * 200,)] * 200)
            conn.commit()
        data = bytearray(path.read_bytes())
        data[4096 * 3:4096 * 5] = b"\xff" * 8192
        path.write_bytes(data)
        self.assertEqual(safe_store.ensure_healthy_db(path), "reset")

    def test_zero_byte_database_is_restored(self):
        path = self.dir / "z.db"
        MemoryStore(path).close()
        self.restart()
        MemoryStore(path).close()
        path.write_bytes(b"")
        self.restart()
        self.assertEqual(safe_store.ensure_healthy_db(path, keep_copy=True), "restored")

    def test_forgotten_memories_leave_the_copy_too(self):
        path = self.dir / "f.db"
        store = MemoryStore(path)
        ident = store.add("fact", "a secret", {})
        store.close()
        self.restart()
        store = MemoryStore(path)
        self.addCleanup(store.close)
        self.assertTrue(safe_store.backup_path(path).exists())
        store.delete([ident])
        self.assertFalse(safe_store.backup_path(path).exists())

    def test_locked_database_is_not_mistaken_for_a_damaged_one(self):
        path = self.dir / "l.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE t(x)")
            conn.commit()
            conn.execute("BEGIN EXCLUSIVE")
            with closing(sqlite3.connect(path, timeout=0)) as other:
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    other.execute("SELECT * FROM t")
        self.assertFalse(safe_store.is_corruption(caught.exception))

    def test_damaged_search_index_is_rebuilt_from_the_chat_log(self):
        log = self.dir / "chat.jsonl"
        log.write_text('{"ts": "1", "role": "user", "text": "hello world"}\n')
        db = self.dir / "s.db"
        db.write_bytes(GARBAGE)
        with mock.patch.object(session_search, "DB_PATH", db), \
                mock.patch.object(session_search, "CHAT_LOG_PATH", log):
            self.assertEqual(session_search.init_search(), 1)
            self.assertEqual(session_search.search("hello")[0]["text"], "hello world")


if __name__ == "__main__":
    unittest.main()
