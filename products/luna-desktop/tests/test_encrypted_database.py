import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from luna_integrations.encrypted_database import (
    _database_fingerprint,
    connect_encrypted,
    create_encrypted_backup,
    generate_database_key,
    migrate_plaintext_to_encrypted,
)


SQLCIPHER_AVAILABLE = importlib.util.find_spec("sqlcipher3") is not None


class DatabaseFingerprintTests(unittest.TestCase):
    def test_fingerprint_detects_changed_content_with_same_row_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first.db"
            second = Path(tmp) / "second.db"
            for path, value in ((first, "original"), (second, "modified")):
                conn = sqlite3.connect(path)
                try:
                    conn.execute(
                        "CREATE TABLE memories (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
                    )
                    conn.execute("INSERT INTO memories(value) VALUES (?)", (value,))
                    conn.commit()
                finally:
                    conn.close()

            connections = [sqlite3.connect(path) for path in (first, second)]
            try:
                first_fingerprint = _database_fingerprint(connections[0])
                second_fingerprint = _database_fingerprint(connections[1])
            finally:
                for conn in connections:
                    conn.close()

            self.assertEqual(first_fingerprint["table_counts"], second_fingerprint["table_counts"])
            self.assertNotEqual(
                first_fingerprint["table_content_sha256"],
                second_fingerprint["table_content_sha256"],
            )

    def test_fingerprint_preserves_scalar_types_and_blob_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "values.db"
            conn = sqlite3.connect(path)
            try:
                conn.execute(
                    "CREATE TABLE values_table ("
                    "id INTEGER PRIMARY KEY, nullable TEXT, number REAL, payload BLOB)"
                )
                conn.execute(
                    "INSERT INTO values_table(nullable,number,payload) VALUES (?,?,?)",
                    (None, 1.5, b"\x00\x01"),
                )
                conn.commit()
                fingerprint = _database_fingerprint(conn)
            finally:
                conn.close()
            self.assertEqual(fingerprint["table_counts"]["values_table"], 1)
            self.assertEqual(len(fingerprint["table_content_sha256"]["values_table"]), 64)


@unittest.skipUnless(SQLCIPHER_AVAILABLE, "Install requirements-encryption.txt for SQLCipher tests.")
class SQLCipherDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.key = generate_database_key()

    def tearDown(self):
        self.temp.cleanup()

    def _create_encrypted_database(self, path):
        conn = connect_encrypted(path, self.key)
        try:
            conn.execute(
                "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO notes(body) VALUES (?)", ("private note",))
            conn.commit()
        finally:
            conn.close()

    def _create_plaintext_database(self, path):
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(
                """
                CREATE TABLE projects (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE
                );
                CREATE TABLE memories (
                    id INTEGER PRIMARY KEY,
                    project_id INTEGER NOT NULL,
                    value TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id)
                );
                CREATE INDEX idx_memories_project ON memories(project_id);
                CREATE TABLE audit (id INTEGER PRIMARY KEY, event TEXT NOT NULL);
                CREATE TRIGGER trg_memory_audit
                AFTER INSERT ON memories
                BEGIN
                    INSERT INTO audit(event) VALUES ('memory inserted');
                END;
                PRAGMA user_version=17;
                PRAGMA application_id=1279348814;
                """
            )
            conn.execute("INSERT INTO projects(name) VALUES (?)", ("LUNA",))
            conn.execute(
                "INSERT INTO memories(project_id,value) VALUES (?,?)", (1, "remember me")
            )
            conn.commit()
        finally:
            conn.close()

    def test_new_database_is_encrypted_and_rejects_wrong_key(self):
        path = self.root / "encrypted.db"
        self._create_encrypted_database(path)

        import sqlcipher3.dbapi2 as sqlcipher
        conn = connect_encrypted(path, self.key)
        try:
            version = conn.execute("PRAGMA cipher_version").fetchone()[0]
            self.assertTrue(version)
            self.assertEqual(
                conn.execute("SELECT body FROM notes").fetchone()[0],
                "private note",
            )
        finally:
            conn.close()

        wrong_key = generate_database_key()
        with self.assertRaises(sqlcipher.DatabaseError):
            connect_encrypted(path, wrong_key)

    def test_standard_sqlite_cannot_read_encrypted_database(self):
        path = self.root / "encrypted.db"
        self._create_encrypted_database(path)

        plain = sqlite3.connect(path)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                plain.execute("SELECT name FROM sqlite_master").fetchall()
        finally:
            plain.close()

    def test_plaintext_export_preserves_schema_rows_and_sqlite_metadata(self):
        source = self.root / "legacy.db"
        encrypted = self.root / "legacy-encrypted.db"
        self._create_plaintext_database(source)

        result = migrate_plaintext_to_encrypted(source, encrypted, self.key)
        self.assertEqual(result, encrypted.resolve())
        self.assertTrue(source.exists(), "Migration must retain the original source.")
        self.assertTrue(encrypted.exists())

        conn = connect_encrypted(encrypted, self.key)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 17)
            self.assertEqual(conn.execute("PRAGMA application_id").fetchone()[0], 1279348814)
            self.assertEqual(
                conn.execute(
                    "SELECT memories.value, projects.name "
                    "FROM memories JOIN projects ON projects.id=memories.project_id"
                ).fetchone(),
                ("remember me", "LUNA"),
            )
            conn.execute("INSERT INTO memories(project_id,value) VALUES (?,?)", (1, "second"))
            conn.commit()
            self.assertEqual(conn.execute("SELECT count(*) FROM audit").fetchone()[0], 2)
        finally:
            conn.close()

        plain = sqlite3.connect(source)
        try:
            self.assertEqual(
                plain.execute("SELECT value FROM memories").fetchone()[0],
                "remember me",
            )
        finally:
            plain.close()

    def test_migration_refuses_overwrite_and_same_path(self):
        source = self.root / "legacy.db"
        self._create_plaintext_database(source)
        with self.assertRaises(ValueError):
            migrate_plaintext_to_encrypted(source, source, self.key)

        existing = self.root / "existing.db"
        existing.write_bytes(b"do not overwrite")
        with self.assertRaises(FileExistsError):
            migrate_plaintext_to_encrypted(source, existing, self.key)
        self.assertEqual(existing.read_bytes(), b"do not overwrite")
        self.assertTrue(source.exists())

    def test_encrypted_backup_is_reopenable_and_remains_encrypted(self):
        source = self.root / "source.db"
        backup = self.root / "backup.db"
        self._create_encrypted_database(source)

        create_encrypted_backup(source, backup, self.key)
        conn = connect_encrypted(backup, self.key)
        try:
            self.assertEqual(
                conn.execute("SELECT body FROM notes").fetchone()[0],
                "private note",
            )
        finally:
            conn.close()

        plain = sqlite3.connect(backup)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                plain.execute("SELECT name FROM sqlite_master").fetchall()
        finally:
            plain.close()

    def test_backup_is_removed_when_final_verification_cannot_reopen(self):
        source = self.root / "source.db"
        destination = self.root / "unverified-backup.db"
        self._create_encrypted_database(source)

        import luna_integrations.encrypted_database as encrypted_module
        real_connect = encrypted_module.connect_encrypted
        calls = {"count": 0}

        def fail_final_open(path, key, timeout=10.0):
            calls["count"] += 1
            if calls["count"] == 3:
                raise sqlite3.DatabaseError("simulated final verification failure")
            return real_connect(path, key, timeout=timeout)

        with patch.object(
            encrypted_module, "connect_encrypted", side_effect=fail_final_open
        ):
            with self.assertRaises(sqlite3.DatabaseError):
                create_encrypted_backup(source, destination, self.key)

        self.assertFalse(destination.exists())
        self.assertFalse(Path(str(destination) + "-wal").exists())
        self.assertTrue(source.exists())

    def test_invalid_key_is_rejected_before_database_creation(self):
        path = self.root / "never-created.db"
        for invalid in ("", "x" * 64, "a" * 63, "a" * 65):
            with self.assertRaises(ValueError):
                connect_encrypted(path, invalid)
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
