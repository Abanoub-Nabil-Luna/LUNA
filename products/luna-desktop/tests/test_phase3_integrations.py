import unittest

from luna_integrations.mcp_client import MCPServerConfig, MCPConnector
from luna_integrations.permissions import PermissionRequired
from luna_integrations.selenium_browser import SeleniumBrowser
from luna_integrations.speech import VoskSTT


class MCPConfigTests(unittest.TestCase):
    def test_mcp_config_requires_explicit_approval(self):
        config = MCPServerConfig(name="local", command="python", args=("server.py",))
        with self.assertRaises(PermissionRequired):
            import asyncio
            asyncio.run(MCPConnector.list_tools(config))

    def test_mcp_config_rejects_null_bytes(self):
        config = MCPServerConfig(name="local", command="python", args=("bad" + chr(0) + "arg",))
        with self.assertRaises(ValueError):
            config.validate()

    def test_mcp_environment_key_is_validated(self):
        config = MCPServerConfig(name="local", command="python", env={"BAD-KEY": "value"})
        with self.assertRaises(ValueError):
            config.validate()


class LightweightSpeechTests(unittest.TestCase):
    def test_vosk_refuses_missing_model_before_import(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "missing"
            audio = Path(tmp) / "sample.wav"
            audio.write_bytes(b"placeholder")
            with self.assertRaises(FileNotFoundError):
                VoskSTT(model).transcribe(audio)


class BrowserAdapterTests(unittest.TestCase):
    def test_browser_adapter_is_lazy(self):
        self.assertIsInstance(SeleniumBrowser.available(), bool)


if __name__ == "__main__":
    unittest.main()
