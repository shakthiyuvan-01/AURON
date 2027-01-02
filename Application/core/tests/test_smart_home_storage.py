"""Unit tests for the rewritten smart_home/storage.py module."""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    from cryptography.fernet import Fernet  # noqa: F401
    DEPS = True
except Exception:
    DEPS = False


@unittest.skipUnless(DEPS, "cryptography not installed")
class SmartHomeStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        from smart_home.storage import SmartHomeStorage
        self.db_path = root / "nested" / "home.sqlite3"
        self.key_path = root / "keys" / "home.key"
        self.storage = SmartHomeStorage(db_path=self.db_path, key_file=self.key_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_key_file_created_with_private_permissions(self):
        self.assertTrue(self.key_path.exists())
        if os.name == "posix":
            mode = stat.S_IMODE(self.key_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_provider_account_encrypts_and_upserts(self):
        acc_id = self.storage.save_provider_account("kasa", "Home", {"token": "secret-1"})
        same_id = self.storage.save_provider_account("kasa", "Home", {"token": "secret-2"})
        self.assertEqual(acc_id, same_id)
        loaded = self.storage.get_provider_account(acc_id)
        self.assertEqual(loaded["credentials"], {"token": "secret-2"})
        self.assertIsNone(self.storage.get_provider_account("nonexistent"))

    def test_device_crud_search_and_activity(self):
        acc_id = self.storage.save_provider_account("kasa", "Main", {"k": "v"})
        ids = self.storage.save_devices(acc_id, "kasa", [
            {"external_id": "d1", "name": "Desk Lamp", "room": "Office", "manufacturer": "TP-Link", "is_on": False, "traits": {"brightness": 40}},
            {"external_id": "d2", "name": "Porch Light", "room": "Outdoor", "manufacturer": "Tuya", "is_on": True},
        ])
        self.assertEqual(self.storage.count_devices(), 2)
        self.assertEqual(len(self.storage.list_devices(search="Lamp")), 1)
        self.assertEqual(len(self.storage.list_devices(room="Outdoor")), 1)

        self.storage.update_device(ids[0], is_on=True, traits={"color": "warm"})
        dev = self.storage.get_device(ids[0])
        self.assertTrue(dev["is_on"])
        self.assertEqual(dev["traits"], {"brightness": 40, "color": "warm"})

        self.storage.forget_device(ids[1])
        self.assertEqual(self.storage.count_devices(), 1)
        self.assertIsNone(self.storage.get_device(ids[1]))

        self.storage.log_activity("Lamp", "Turned on")
        acts = self.storage.recent_activity(limit=5)
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["title"], "Lamp")

    def test_adding_a_device_again_keeps_its_id(self):
        acc = self.storage.save_provider_account("kasa", "Main", {})
        first = self.storage.save_devices(acc, "kasa", [{"external_id": "d1", "name": "Old"}])
        again = self.storage.save_devices(acc, "kasa", [{"external_id": "d1", "name": "New"}])
        self.assertEqual(first, again)
        self.assertEqual([d["name"] for d in self.storage.list_devices()], ["New"])
        self.assertEqual(self.storage.list_devices()[0]["room"], "Unassigned")

    def test_a_home_saved_by_an_earlier_version_still_opens(self):
        """The database and key exactly as older AURON versions wrote them."""
        import sqlite3
        root = Path(self.tmp.name)
        key = Fernet.generate_key()
        (root / "old.key").write_bytes(key + b"\n")
        db = sqlite3.connect(root / "old.sqlite3")
        db.executescript("""
            CREATE TABLE provider_accounts (id TEXT PRIMARY KEY, provider_key TEXT NOT NULL,
                account_label TEXT NOT NULL, credentials_encrypted TEXT NOT NULL,
                created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
            CREATE TABLE devices (id TEXT PRIMARY KEY, provider_account_id TEXT NOT NULL,
                provider_key TEXT NOT NULL, external_id TEXT NOT NULL, name TEXT NOT NULL,
                manufacturer TEXT NOT NULL, room TEXT NOT NULL, device_type TEXT NOT NULL,
                image_key TEXT NOT NULL, is_on INTEGER NOT NULL DEFAULT 0,
                traits_json TEXT NOT NULL DEFAULT '{}', created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL, UNIQUE(provider_account_id, external_id));
            INSERT INTO devices VALUES ('D', 'A', 'kasa', '10.0.0.5', 'Lamp', 'TP-Link', 'Office',
                'light', 'light', 1, 'not json', 1, 1);""")
        login = Fernet(key).encrypt(b'{"host": "10.0.0.5"}').decode()
        db.execute("INSERT INTO provider_accounts VALUES ('A', 'kasa', 'Home', ?, 1, 1)", (login,))
        db.commit()
        db.close()

        from smart_home.storage import SmartHomeStorage
        old = SmartHomeStorage(root / "old.sqlite3", root / "old.key")
        self.assertEqual(old.get_provider_account("A")["credentials"], {"host": "10.0.0.5"})
        self.assertEqual(old.get_device("D")["traits"], {})
        old.update_device("D", traits={"brightness": 5})
        lamp = old.get_device("D")
        self.assertEqual((lamp["name"], lamp["is_on"], lamp["traits"]), ("Lamp", True, {"brightness": 5}))

        other_key = SmartHomeStorage(root / "old.sqlite3", root / "new.key")
        self.assertEqual(other_key.get_provider_account("A")["credentials"], {})


if __name__ == "__main__":
    unittest.main()
