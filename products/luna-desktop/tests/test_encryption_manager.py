import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

from luna_integrations.encrypted_database import generate_database_key
from luna_integrations.encryption_manager import EncryptedDatabaseManager
from luna_integrations.windows_key_store import CredentialStoreUnavailable


SQLCIPHER_AVAILABLE = importlib.util.find_spec("sqlcipher3") is not None


class FakeCredentialStore:
    def __init__(self):
        self.values = {}

    def load_key(self, alias):
        return self.values.get(alias)

    def store_key(self, alias, key):
        if alias in self.values:
            raise FileExistsError(alias)
        self.values[alias] = key

    def delete_key(self, alias):
        self.values.pop(alias, None)


@unittest.skipUnless(SQLCIPHER_AVAILABLE, "Install requirements-encryption.txt for SQLCipher tests.")
class EncryptedDatabaseManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = FakeCredentialStore()
        self.manager = EncryptedDatabaseManager(self.store)

    def tearDown(self):
        self.temp.cleanup()

    def _make_plaintext_db(self, path):
        conn = sqlite3.connect(path)
        try:
            conn.execute("CREATE TABLE memory (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute("INSERT INTO memory(value) VALUES (?)", ("stored memory",))
            conn.commit()
        finally:
            conn.close()

    def test_alias_is_stable_and_does_not_contain_path(self):
        path = self.root / "memory.db"
        alias = self.manager.key_alias_for_path(path)
        self.assertEqual(alias, self.manager.key_alias_for_path(path))
        self.assertTrue(alias.startswith("db-"))
        self.assertNotIn("memory", alias)
        self.assertEqual(len(alias), 35)

    def test_managed_migration_open_and_encrypted_backup(self):
        source = self.root / "legacy.db"
        encrypted = self.root / "memory.encrypted.db"
        backup = self.root / "memory.backup.db"
        self._make_plaintext_db(source)

        self.manager.migrate_plaintext_database(source, encrypted)
        alias = self.manager.key_alias_for_path(encrypted)
        self.assertIsNotNone(self.store.load_key(alias))
        self.assertTrue(source.exists())

        conn = self.manager.connect(encrypted)
        try:
            self.assertEqual(
                conn.execute("SELECT value FROM memory").fetchone()[0],
                "stored memory",
            )
        finally:
            conn.close()

        self.manager.create_backup(encrypted, backup)
        backup_conn = self.manager.connect(backup)
        try:
            self.assertEqual(
                backup_conn.execute("SELECT value FROM memory").fetchone()[0],
                "stored memory",
            )
        finally:
            backup_conn.close()

    def test_failed_migration_removes_newly_stored_key(self):
        source = self.root / "missing.db"
        destination = self.root / "encrypted.db"
        alias = self.manager.key_alias_for_path(destination)
        with self.assertRaises(FileNotFoundError):
            self.manager.migrate_plaintext_database(source, destination)
        self.assertIsNone(self.store.load_key(alias))
        self.assertFalse(destination.exists())

    def test_existing_key_alias_is_not_overwritten(self):
        destination = self.root / "encrypted.db"
        alias = self.manager.key_alias_for_path(destination)
        existing_key = generate_database_key()
        self.store.store_key(alias, existing_key)
        with self.assertRaises(FileExistsError):
            self.manager.migrate_plaintext_database(
                self.root / "legacy.db", destination
            )
        self.assertEqual(self.store.load_key(alias), existing_key)

    def test_open_without_os_stored_key_fails_closed(self):
        path = self.root / "encrypted.db"
        with self.assertRaises(CredentialStoreUnavailable):
            self.manager.connect(path)
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
