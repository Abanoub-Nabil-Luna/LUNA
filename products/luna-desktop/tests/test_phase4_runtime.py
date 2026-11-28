import json
import os
import tempfile
import unittest
import wave
from pathlib import Path

from luna_integrations.mcp_manager import MCPServerRegistry
from luna_integrations.browser_engine import BrowserEngine
from luna_integrations.browser import BrowserIntegrationError
from luna_integrations.voice_engine import VoiceEngine
from luna_integrations.resource_manager import ResourceManager
from luna_integrations.mcp_client import MCPConnector, MCPServerConfig
from luna_integrations.mcp_agent import MCPAgentBridge
from types import SimpleNamespace
from unittest.mock import patch
import asyncio


class MCPRegistryTests(unittest.TestCase):
    def test_secrets_are_referenced_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "servers.json"
            registry = MCPServerRegistry(path)
            registry.add_or_update("local", "python", ["server.py"], {"TOKEN": "LUNA_TOKEN"})
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("super-secret", raw)
            self.assertIn("LUNA_TOKEN", raw)
            os.environ["LUNA_TOKEN"] = "super-secret"
            try:
                self.assertEqual(registry.resolve("local").env["TOKEN"], "super-secret")
            finally:
                os.environ.pop("LUNA_TOKEN", None)

    def test_disabled_server_cannot_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = MCPServerRegistry(Path(tmp) / "servers.json")
            registry.add_or_update("local", "python", enabled=False)
            with self.assertRaises(PermissionError):
                registry.resolve("local")

    def test_invalid_env_mapping_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = MCPServerRegistry(Path(tmp) / "servers.json")
            with self.assertRaises(ValueError):
                registry.add_or_update("bad", "python", env_from={"BAD-KEY": "TOKEN"})


class MCPConnectorTests(unittest.TestCase):
    def test_v2_snake_case_sdk_results_are_normalized(self):
        class FakeClient:
            def __init__(self, params):
                self.params = params

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def list_tools(self):
                return SimpleNamespace(tools=[
                    SimpleNamespace(name="lookup", description="Find data",
                                    input_schema={"type": "object", "properties": {}})
                ])

            async def call_tool(self, name, arguments):
                return SimpleNamespace(
                    is_error=False,
                    structured_content={"ok": True},
                    content=[SimpleNamespace(type="text", text="completed")],
                )

        fake_sdk = SimpleNamespace(
            Client=FakeClient,
            StdioServerParameters=lambda **kwargs: SimpleNamespace(**kwargs),
        )
        config = MCPServerConfig("test", "python", ("server.py",), {})
        with patch.dict("sys.modules", {"mcp": fake_sdk}):
            listed = asyncio.run(MCPConnector.list_tools(config, approved=True))
            called = asyncio.run(MCPConnector.call_tool(config, "lookup", {"id": 1}, approved=True))
        self.assertEqual(listed[0]["input_schema"]["type"], "object")
        self.assertFalse(called["is_error"])
        self.assertEqual(called["structured_content"], {"ok": True})
        self.assertEqual(called["text"], "completed")

    def test_mcp_operations_require_explicit_approval(self):
        config = MCPServerConfig("test", "python")
        with self.assertRaises(PermissionError):
            asyncio.run(MCPConnector.list_tools(config))

    def test_mcp_child_environment_does_not_inherit_unrelated_secrets(self):
        config = MCPServerConfig("test", "python", env={"SERVER_TOKEN": "allowed-value"})
        with patch.dict(os.environ, {"PATH": "safe-path", "OPENAI_API_KEY": "do-not-leak"}, clear=True):
            child_env = MCPConnector._child_environment(config)
        self.assertEqual(child_env["PATH"], "safe-path")
        self.assertEqual(child_env["SERVER_TOKEN"], "allowed-value")
        self.assertNotIn("OPENAI_API_KEY", child_env)


class MCPAgentBridgeTests(unittest.TestCase):
    class FakeRegistry:
        def list_servers(self):
            return [{"name": "sample", "command": "python", "args": ["server.py"], "env_from": {"TOKEN": "LUNA_TOKEN"}, "enabled": True}]

        def resolve(self, name):
            return MCPServerConfig(name, "python", ("server.py",), {})

    def test_discovery_and_invocation_each_require_approval(self):
        approvals = []
        summaries = []
        def approve(action, arguments, summary):
            approvals.append(action)
            summaries.append(summary)
            return True

        async def list_tools(config, approved=False):
            self.assertTrue(approved)
            return [{
                "name": "lookup",
                "description": "Find a record",
                "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}},
            }]

        async def call_tool(config, name, arguments, approved=False):
            self.assertTrue(approved)
            return {"is_error": False, "text": "found"}

        with patch("luna_integrations.mcp_agent.MCPConnector.list_tools", new=list_tools), patch("luna_integrations.mcp_agent.MCPConnector.call_tool", new=call_tool):
            bridge = MCPAgentBridge(self.FakeRegistry(), approve)
            tools = bridge.discover_tools()
            self.assertEqual(len(tools), 1)
            exposed = tools[0]["function"]["name"]
            self.assertEqual(tools[0]["function"]["parameters"]["type"], "object")
            result = bridge.invoke(exposed, {"id": "42"})

        self.assertIn("mcp_discover:sample", approvals)
        self.assertIn(exposed, approvals)
        self.assertIn("python", summaries[0])
        self.assertIn("LUNA_TOKEN", summaries[0])
        self.assertNotIn("secret-value", summaries[0])
        self.assertIn("found", result)

    def test_unapproved_discovery_exposes_no_tools(self):
        async def should_not_run(config, approved=False):
            raise AssertionError("MCP server must not start without approval")

        with patch("luna_integrations.mcp_agent.MCPConnector.list_tools", new=should_not_run):
            bridge = MCPAgentBridge(self.FakeRegistry(), lambda *args: False)
            self.assertEqual(bridge.discover_tools(), [])

    def test_unavailable_server_does_not_block_other_mcp_servers(self):
        class MixedRegistry:
            def list_servers(self):
                return [{"name": "broken", "enabled": True}, {"name": "working", "enabled": True}]
            def resolve(self, name):
                if name == "broken":
                    raise RuntimeError("server is unavailable")
                return MCPServerConfig(name, "python")

        async def list_tools(config, approved=False):
            return [{"name": "lookup", "input_schema": {"type": "object"}}]

        with patch("luna_integrations.mcp_agent.MCPConnector.list_tools", new=list_tools):
            bridge = MCPAgentBridge(MixedRegistry(), lambda *args: True)
            tools = bridge.discover_tools()
        self.assertEqual(len(tools), 1)
        self.assertEqual(bridge.discovery_errors[0][0], "broken")

    def test_unknown_or_unapproved_tool_cannot_run(self):
        bridge = MCPAgentBridge(self.FakeRegistry(), lambda *args: False)
        with self.assertRaises(ValueError):
            bridge.invoke("mcp__unknown__tool", {})

    def test_discovered_function_names_respect_provider_limit(self):
        class LongNameRegistry:
            def list_servers(self):
                return [{"name": "server-" + ("x" * 50), "enabled": True}]
            def resolve(self, name):
                return MCPServerConfig(name, "python")

        async def list_tools(config, approved=False):
            return [{"name": "tool-" + ("y" * 80), "input_schema": {"type": "object"}}]

        with patch("luna_integrations.mcp_agent.MCPConnector.list_tools", new=list_tools):
            bridge = MCPAgentBridge(LongNameRegistry(), lambda *args: True)
            tools = bridge.discover_tools()
        self.assertEqual(len(tools), 1)
        self.assertLessEqual(len(tools[0]["function"]["name"]), 64)

    def test_denied_mcp_invocation_never_calls_server(self):
        approvals = []
        async def list_tools(config, approved=False):
            return [{"name": "write", "input_schema": {"type": "object"}}]
        async def forbidden_call(*args, **kwargs):
            raise AssertionError("Tool call must not run after denial")

        def approve(action, arguments, summary):
            approvals.append(action)
            return action.startswith("mcp_discover:")

        with patch("luna_integrations.mcp_agent.MCPConnector.list_tools", new=list_tools), patch("luna_integrations.mcp_agent.MCPConnector.call_tool", new=forbidden_call):
            bridge = MCPAgentBridge(self.FakeRegistry(), approve)
            exposed = bridge.discover_tools()[0]["function"]["name"]
            result = bridge.invoke(exposed, {})
        self.assertIn("رفض", result)
        self.assertIn(exposed, approvals)


class BrowserEngineTests(unittest.TestCase):
    def test_page_read_requires_automation_session(self):
        with self.assertRaises(BrowserIntegrationError):
            BrowserEngine().read_page()


class VoiceEngineTests(unittest.TestCase):
    def test_no_model_does_not_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.wav"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b"\x00\x00" * 160)
            with self.assertRaises(Exception):
                VoiceEngine().transcribe(path)

    def test_rejects_stereo_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stereo.wav"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(2)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b"\x00\x00\x00\x00" * 160)
            with self.assertRaises(ValueError):
                VoiceEngine().transcribe(path)


class ResourceManagerTests(unittest.TestCase):
    def test_failed_close_keeps_component_cached(self):
        manager = ResourceManager()
        attempts = []
        class BrokenComponent:
            def close(self):
                attempts.append("close")
                raise RuntimeError("device busy")
        component = manager.get("speech", BrokenComponent)
        with self.assertRaises(RuntimeError):
            manager.release("speech")
        self.assertEqual(attempts, ["close"])
        self.assertIs(manager.get("speech", BrokenComponent), component)  # still cached, not lost

    def test_lazy_load_and_release(self):
        manager = ResourceManager()
        calls = []
        class Component:
            def unload(self):
                calls.append("unloaded")
        first = manager.get("speech", Component)
        self.assertIs(first, manager.get("speech", Component))
        self.assertEqual(len(calls), 0)
        self.assertTrue(manager.release("speech"))
        self.assertEqual(calls, ["unloaded"])
        self.assertFalse(manager.release("speech"))


if __name__ == "__main__":
    unittest.main()
