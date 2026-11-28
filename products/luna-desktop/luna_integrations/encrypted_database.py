"""Optional SQLCipher-backed database primitives.

This module is deliberately opt-in. It never locates, opens, or migrates the
user's LUNA database implicitly. Callers must supply an explicit path and key.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any


_KEY_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class EncryptionUnavailable(RuntimeError):
    """Raised when the optional SQLCipher binding is not installed."""


class EncryptedDatabaseError(RuntimeError):
    """Raised for invalid encrypted-database operations."""


def generate_database_key() -> str:
    """Return a fresh 256-bit key as 64 hexadecimal characters."""
    return secrets.token_hex(32)


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise ValueError("The database key must contain exactly 64 hexadecimal characters.")
    return key.lower()


def _cipher_module():
    try:
        from sqlcipher3 import dbapi2
    except ImportError as exc:
        raise EncryptionUnavailable(
            "SQLCipher is optional. Install requirements-encryption.txt to enable it."
        ) from exc
    return dbapi2


def _apply_key(conn: Any, key: str) -> None:
    key = _validate_key(key)
    # The strict hexadecimal validation makes this interpolated PRAGMA safe.
    conn.execute('PRAGMA key = "x\'{}\'"'.format(key))
    version = conn.execute("PRAGMA cipher_version").fetchone()
    if not version or not version[0]:
        raise EncryptionUnavailable("The loaded SQLite binding does not expose SQLCipher.")


def connect_encrypted(path: Path, key: str, timeout: float = 10.0):
    """Open an SQLCipher database, applying the key before any schema query."""
    key = _validate_key(key)
    db = _cipher_module()
    database_path = Path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(str(database_path), timeout=timeout)
    try:
        _apply_key(conn, key)
        # Force authentication now. A wrong key raises here, not on a later call.
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA cipher_memory_security=ON")
        return conn
    except Exception:
        conn.close()
        raise


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _fingerprint_value(value: Any) -> list:
    """Encode SQLite scalar values with stable, type-preserving representations."""
    if value is None:
        return ["null", None]
    if isinstance(value, bytes):
        return ["blob", value.hex()]
    if isinstance(value, bool):
        return ["integer", int(value)]
    if isinstance(value, int):
        return ["integer", value]
    if isinstance(value, float):
        return ["real", value.hex()]
    if isinstance(value, str):
        return ["text", value]
    return [type(value).__name__, str(value)]


def _database_fingerprint(conn: Any) -> dict:
    """Fingerprint schema and all table contents without materializing whole tables."""
    objects = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    schema = [
        (str(row[0]), str(row[1]), str(row[2]), str(row[3] or ""))
        for row in objects
    ]
    counts = {}
    content_hashes = {}
    for object_type, name, _table, _definition in schema:
        if object_type != "table":
            continue
        quoted = _quote_identifier(name)
        cursor = conn.execute("SELECT * FROM {}".format(quoted))
        digest = hashlib.sha256()
        count = 0
        for row in cursor:
            encoded = json.dumps(
                [_fingerprint_value(value) for value in row],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
            count += 1
        counts[name] = count
        content_hashes[name] = digest.hexdigest()
    return {
        "schema_objects": schema,
        "table_counts": counts,
        "table_content_sha256": content_hashes,
    }


def _check_integrity(conn: Any) -> None:
    result = conn.execute("PRAGMA integrity_check").fetchone()
    if not result or str(result[0]).lower() != "ok":
        raise EncryptedDatabaseError("Database integrity check failed.")
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise EncryptedDatabaseError("Database foreign-key check failed.")


def migrate_plaintext_to_encrypted(
    source_path: Path, destination_path: Path, key: str
) -> Path:
    """Export a plaintext SQLite database to a new encrypted file.

    The source is opened read-only and is never deleted or modified. The
    destination must not exist. A failed or invalid output is removed, while
    the original remains available for rollback.
    """
    key = _validate_key(key)
    source = Path(source_path).resolve()
    destination = Path(destination_path).resolve()
    if source == destination:
        raise ValueError("Source and destination paths must be different.")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists():
        raise FileExistsError(destination)

    plain = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    try:
        _check_integrity(plain)
        source_fingerprint = _database_fingerprint(plain)
        source_user_version = int(plain.execute("PRAGMA user_version").fetchone()[0])
        source_application_id = int(plain.execute("PRAGMA application_id").fetchone()[0])
    finally:
        plain.close()

    encrypted = None
    try:
        encrypted = connect_encrypted(destination, key)
        encrypted.execute(
            "ATTACH DATABASE ? AS plaintext KEY ''", (str(source),)
        )
        encrypted.execute("SELECT sqlcipher_export('main', 'plaintext')").fetchone()
        encrypted.execute("DETACH DATABASE plaintext")
        encrypted.execute("PRAGMA user_version = {}".format(source_user_version))
        encrypted.execute("PRAGMA application_id = {}".format(source_application_id))
        encrypted.commit()
        encrypted.close()
        encrypted = None

        verified = connect_encrypted(destination, key)
        try:
            _check_integrity(verified)
            destination_fingerprint = _database_fingerprint(verified)
        finally:
            verified.close()
        if source_fingerprint != destination_fingerprint:
            raise EncryptedDatabaseError(
                "Encrypted export verification did not match the source database."
            )
        return destination
    except Exception:
        if encrypted is not None:
            try:
                encrypted.close()
            except Exception:
                pass
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(str(destination) + suffix)
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def create_encrypted_backup(
    source_path: Path, destination_path: Path, key: str
) -> Path:
    """Create and verify an encrypted SQLCipher backup without plaintext output."""
    key = _validate_key(key)
    source = Path(source_path).resolve()
    destination = Path(destination_path).resolve()
    if source == destination:
        raise ValueError("Source and destination paths must be different.")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists():
        raise FileExistsError(destination)

    source_conn = connect_encrypted(source, key)
    target_conn = None
    try:
        _check_integrity(source_conn)
        source_fingerprint = _database_fingerprint(source_conn)
        target_conn = connect_encrypted(destination, key)
        source_conn.backup(target_conn)
        target_conn.commit()
        target_conn.close()
        target_conn = None
    except Exception:
        if target_conn is not None:
            target_conn.close()
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                Path(str(destination) + suffix).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        source_conn.close()

    verified = None
    try:
        verified = connect_encrypted(destination, key)
        _check_integrity(verified)
        if source_fingerprint != _database_fingerprint(verified):
            raise EncryptedDatabaseError(
                "Encrypted backup verification did not match the source database."
            )
    except Exception:
        if verified is not None:
            try:
                verified.close()
            except Exception:
                pass
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                Path(str(destination) + suffix).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    else:
        verified.close()
    return destination
