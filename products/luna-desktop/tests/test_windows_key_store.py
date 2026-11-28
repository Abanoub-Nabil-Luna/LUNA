import unittest

from luna_integrations.windows_key_store import (
    CredentialStoreUnavailable,
    WindowsCredentialStore,
)


class FakeCredentialBackend:
    priority = 5

    def __init__(self, readback_override=None):
        self.values = {}
        self.readback_override = readback_override
        self.set_calls = 0

    def set_password(self, service, username, password):
        self.set_calls += 1
        self.values[(service, username)] = password

    def get_password(self, service, username):
        if self.readback_override is not None:
            return self.readback_override
        return self.values.get((service, username))

    def delete_password(self, service, username):
        self.values.pop((service, username), None)


class WindowsCredentialStoreTests(unittest.TestCase):
    def test_store_load_and_delete_key(self):
        backend = FakeCredentialBackend()
        store = WindowsCredentialStore(backend=backend)
        key = "a" * 64

        store.store_key("memory-v1", key)
        self.assertEqual(store.load_key("memory-v1"), key)
        store.delete_key("memory-v1")
        self.assertIsNone(store.load_key("memory-v1"))

    def test_unavailable_backend_is_rejected(self):
        backend = FakeCredentialBackend()
        backend.priority = 0
        with self.assertRaises(CredentialStoreUnavailable):
            WindowsCredentialStore(backend=backend)

    def test_invalid_key_is_rejected_before_backend_write(self):
        backend = FakeCredentialBackend()
        store = WindowsCredentialStore(backend=backend)
        with self.assertRaises(ValueError):
            store.store_key("memory-v1", "not-a-key")
        self.assertEqual(backend.set_calls, 0)

    def test_invalid_alias_is_rejected(self):
        backend = FakeCredentialBackend()
        store = WindowsCredentialStore(backend=backend)
        with self.assertRaises(ValueError):
            store.store_key("../unsafe", "b" * 64)
        self.assertEqual(backend.set_calls, 0)

    def test_readback_mismatch_fails_closed_and_deletes_credential(self):
        backend = FakeCredentialBackend(readback_override="c" * 64)
        store = WindowsCredentialStore(backend=backend)
        with self.assertRaises(CredentialStoreUnavailable):
            store.store_key("memory-v1", "d" * 64)
        self.assertNotIn(
            ("LUNA.DatabaseEncryption", "memory-v1"),
            backend.values,
        )

    def test_corrupt_stored_key_is_not_returned(self):
        backend = FakeCredentialBackend()
        backend.values[("LUNA.DatabaseEncryption", "memory-v1")] = "weak"
        store = WindowsCredentialStore(backend=backend)
        with self.assertRaises(CredentialStoreUnavailable):
            store.load_key("memory-v1")


if __name__ == "__main__":
    unittest.main()
