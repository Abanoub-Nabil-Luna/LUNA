import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from luna_integrations.browser import validate_url
from luna_integrations.documents import DocumentReader, DocumentReadError
from luna_integrations.permissions import (
    PermissionManager, PermissionLevel, PermissionRequired, builtin_tool_level,
)
from luna_integrations.registry import integration_status
from luna_integrations.mcp_client import MCPServerConfig


class PermissionTests(unittest.TestCase):
    def test_read_only_is_allowed(self):
        self.assertTrue(PermissionManager().check("inspect", PermissionLevel.READ_ONLY))

    def test_external_action_requires_approval(self):
        manager = PermissionManager()
        with self.assertRaises(PermissionRequired):
            manager.check("send_message", PermissionLevel.EXTERNAL_ACTION)
        self.assertTrue(manager.check("send_message", PermissionLevel.EXTERNAL_ACTION, approved=True))

    def test_local_change_is_denied_by_default(self):
        with self.assertRaises(PermissionRequired):
            PermissionManager().check("write_file", PermissionLevel.LOCAL_CHANGE)

    def test_builtin_agent_tools_share_the_same_policy(self):
        manager = PermissionManager()
        self.assertEqual(builtin_tool_level("list_windows"), PermissionLevel.EXTERNAL_ACTION)
        with self.assertRaises(PermissionRequired):
            manager.require("list_windows", builtin_tool_level("list_windows"))
        with self.assertRaises(PermissionRequired):
            manager.require("unregistered_tool", builtin_tool_level("unregistered_tool"))
        self.assertTrue(manager.check(
            "list_windows", builtin_tool_level("list_windows"), approved=True
        ))


class BrowserTests(unittest.TestCase):
    def test_http_and_https_are_accepted(self):
        self.assertEqual(validate_url("https://example.com/path"), "https://example.com/path")
        self.assertEqual(validate_url("http://localhost:3000"), "http://localhost:3000")

    def test_unsafe_urls_are_rejected(self):
        for url in ("file:///C:/secret.txt", "javascript:alert(1)", "https://user:pass@example.com"):
            with self.assertRaises(ValueError):
                validate_url(url)


class DocumentTests(unittest.TestCase):
    def test_unknown_extensions_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "payload.exe"
            path.write_bytes(b"not a document")
            with self.assertRaises(DocumentReadError):
                DocumentReader().read(path)

    def test_missing_file_is_reported(self):
        with self.assertRaises(FileNotFoundError):
            DocumentReader().read("not-a-real-luna-file.pdf")

    def test_file_size_limit_is_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large.pdf"
            path.write_bytes(b"x" * (20 * 1024 * 1024 + 1))
            with self.assertRaises(DocumentReadError):
                DocumentReader().read(path)

    def test_status_registry_is_readable(self):
        statuses = integration_status()
        self.assertIn("Windows UI automation", {item.name for item in statuses})


class MCPConfigurationTests(unittest.TestCase):
    def test_valid_stdio_server_configuration(self):
        config = MCPServerConfig(
            name="Local tools",
            command="python",
            args=("server.py", "--stdio"),
        )
        config.validate()

    def test_empty_name_and_invalid_command_are_rejected(self):
        for config in (
            MCPServerConfig(name=" ", command="python"),
            MCPServerConfig(name="server", command=" "),
            MCPServerConfig(name="server", command="python\x00"),
        ):
            with self.assertRaises(ValueError):
                config.validate()

    def test_invalid_argument_and_environment_entries_are_rejected(self):
        with self.assertRaises(ValueError):
            MCPServerConfig(name="server", command="python", args=("bad\x00arg",)).validate()
        with self.assertRaises(ValueError):
            MCPServerConfig(name="server", command="python", env={"BAD-NAME": "value"}).validate()

    def test_registry_reports_mcp_and_screen_capture_adapters(self):
        names = {item.name for item in integration_status()}
        self.assertIn("MCP SDK", names)
        self.assertIn("Screen capture", names)
        self.assertIn("Encrypted database (SQLCipher)", names)
        self.assertIn("Windows Credential Manager key store", names)


class MCPClientAdapterTests(unittest.TestCase):
    def _fake_sdk(self):
        import sys
        import types
        from types import SimpleNamespace

        module = types.ModuleType("mcp")

        class FakeClient:
            def __init__(self, params):
                self.params = params

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def list_tools(self):
                return SimpleNamespace(tools=[
                    SimpleNamespace(
                        name="read_status",
                        description="Read status",
                        input_schema={"type": "object"},
                    )
                ])

            async def call_tool(self, _name, _arguments):
                return SimpleNamespace(
                    is_error=False,
                    structured_content={"ok": True},
                    content=[SimpleNamespace(type="text", text="done")],
                )

        module.Client = FakeClient
        module.StdioServerParameters = lambda **kwargs: SimpleNamespace(**kwargs)
        return patch.dict(sys.modules, {"mcp": module})

    def test_list_tools_reads_sdk_v2_snake_case_fields(self):
        import asyncio
        from luna_integrations.mcp_client import MCPConnector

        with self._fake_sdk():
            result = asyncio.run(MCPConnector.list_tools(
                MCPServerConfig(name="local", command="python"), approved=True
            ))
        self.assertEqual(result[0]["input_schema"], {"type": "object"})

    def test_call_tool_reads_sdk_v2_snake_case_fields(self):
        import asyncio
        from luna_integrations.mcp_client import MCPConnector

        with self._fake_sdk():
            result = asyncio.run(MCPConnector.call_tool(
                MCPServerConfig(name="local", command="python"),
                "read_status", {}, approved=True,
            ))
        self.assertFalse(result["is_error"])
        self.assertEqual(result["structured_content"], {"ok": True})
        self.assertEqual(result["text"], "done")


if __name__ == "__main__":
    unittest.main()
