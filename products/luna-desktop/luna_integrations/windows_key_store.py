"""Strict Windows Credential Manager storage for LUNA database keys."""
from __future__ import annotations

import re
import sys
from typing import Any, Optional


_SERVICE_NAME = "LUNA.DatabaseEncryption"
_ALIAS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_KEY_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class CredentialStoreUnavailable(RuntimeError):
    """Raised when Windows Credential Manager is unavailable or unsafe."""


def _validate_alias(alias: str) -> str:
    if not isinstance(alias, str) or not _ALIAS_RE.fullmatch(alias):
        raise ValueError("Credential alias must contain 1-64 safe characters.")
    return alias


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise ValueError("Database key must contain exactly 64 hexadecimal characters.")
    return key.lower()


class WindowsCredentialStore:
    """Use WinVaultKeyring directly; never fall back to a file or JSON backend.

    An explicit backend argument exists for isolated unit tests only. Production
    construction always instantiates keyring's native WinVaultKeyring class.
    """

    def __init__(self, backend: Optional[Any] = None):
        if backend is None:
            if sys.platform != "win32":
                raise CredentialStoreUnavailable(
                    "Encrypted database keys can only be stored in Windows Credential Manager."
                )
            try:
                from keyring.backends.Windows import WinVaultKeyring
                backend = WinVaultKeyring()
            except Exception as exc:
                raise CredentialStoreUnavailable(
                    "Windows Credential Manager is unavailable; key storage was not changed."
                ) from exc

        try:
            priority = float(backend.priority)
        except Exception as exc:
            raise CredentialStoreUnavailable(
                "The selected credential backend is unavailable."
            ) from exc
        if priority <= 0:
            raise CredentialStoreUnavailable(
                "Credential backend is not considered secure; refusing to store database keys."
            )
        for method in ("get_password", "set_password", "delete_password"):
            if not callable(getattr(backend, method, None)):
                raise CredentialStoreUnavailable("Credential backend is incomplete.")
        self._backend = backend

    def store_key(self, alias: str, key: str) -> None:
        alias = _validate_alias(alias)
        key = _validate_key(key)
        try:
            self._backend.set_password(_SERVICE_NAME, alias, key)
            verified = self._backend.get_password(_SERVICE_NAME, alias)
        except Exception as exc:
            try:
                self._backend.delete_password(_SERVICE_NAME, alias)
            except Exception:
                pass
            raise CredentialStoreUnavailable(
                "Windows Credential Manager could not store the database key."
            ) from exc
        if verified != key:
            try:
                self._backend.delete_password(_SERVICE_NAME, alias)
            except Exception:
                pass
            raise CredentialStoreUnavailable(
                "Database key read-back verification failed; the key was not accepted."
            )

    def load_key(self, alias: str) -> Optional[str]:
        alias = _validate_alias(alias)
        try:
            key = self._backend.get_password(_SERVICE_NAME, alias)
        except Exception as exc:
            raise CredentialStoreUnavailable(
                "Windows Credential Manager could not read the database key."
            ) from exc
        if key is None:
            return None
        try:
            return _validate_key(key)
        except ValueError as exc:
            raise CredentialStoreUnavailable(
                "Stored database key has an invalid format."
            ) from exc

    def delete_key(self, alias: str) -> None:
        alias = _validate_alias(alias)
        try:
            self._backend.delete_password(_SERVICE_NAME, alias)
        except Exception as exc:
            raise CredentialStoreUnavailable(
                "Windows Credential Manager could not delete the database key."
            ) from exc
