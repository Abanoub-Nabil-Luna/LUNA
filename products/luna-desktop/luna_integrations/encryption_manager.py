"""Coordinates SQLCipher database operations with an explicit key store."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from .encrypted_database import (
    connect_encrypted,
    create_encrypted_backup,
    generate_database_key,
    migrate_plaintext_to_encrypted,
)
from .windows_key_store import CredentialStoreUnavailable, WindowsCredentialStore


class EncryptedDatabaseManager:
    """Opt-in database manager; it never discovers or migrates a DB implicitly."""

    def __init__(self, credential_store: Any = None):
        if credential_store is None:
            credential_store = WindowsCredentialStore()
        for method in ("load_key", "store_key", "delete_key"):
            if not callable(getattr(credential_store, method, None)):
                raise TypeError("credential_store must implement load_key/store_key/delete_key.")
        self.credential_store = credential_store

    @staticmethod
    def key_alias_for_path(path: Path) -> str:
        """Create a non-secret, stable alias for a database path."""
        normalized = os.path.normcase(str(Path(path).resolve())).encode("utf-8")
        digest = hashlib.sha256(normalized).hexdigest()[:32]
        return "db-" + digest

    def _load_required_key(self, path: Path) -> str:
        alias = self.key_alias_for_path(path)
        key = self.credential_store.load_key(alias)
        if key is None:
            raise CredentialStoreUnavailable(
                "No encryption key is stored for this database in Windows Credential Manager."
            )
        return key

    def migrate_plaintext_database(self, source: Path, destination: Path) -> Path:
        """Store a new key, migrate into a new file, and remove the key on failure."""
        alias = self.key_alias_for_path(destination)
        if self.credential_store.load_key(alias) is not None:
            raise FileExistsError(
                "An encryption key already exists for this destination; refusing to overwrite it."
            )
        key = generate_database_key()
        self.credential_store.store_key(alias, key)
        try:
            return migrate_plaintext_to_encrypted(source, destination, key)
        except Exception:
            try:
                self.credential_store.delete_key(alias)
            except Exception as cleanup_error:
                raise CredentialStoreUnavailable(
                    "Database migration failed and the unused key could not be removed from Credential Manager."
                ) from cleanup_error
            raise

    def connect(self, path: Path):
        """Open a managed encrypted database using its OS-stored key."""
        return connect_encrypted(path, self._load_required_key(path))

    def create_backup(self, source: Path, destination: Path) -> Path:
        """Create an encrypted backup and register its path-specific key alias."""
        key = self._load_required_key(source)
        alias = self.key_alias_for_path(destination)
        if self.credential_store.load_key(alias) is not None:
            raise FileExistsError(
                "An encryption key already exists for this backup destination."
            )
        self.credential_store.store_key(alias, key)
        try:
            return create_encrypted_backup(source, destination, key)
        except Exception:
            try:
                self.credential_store.delete_key(alias)
            except Exception as cleanup_error:
                raise CredentialStoreUnavailable(
                    "Backup creation failed and the unused backup key could not be removed."
                ) from cleanup_error
            raise
