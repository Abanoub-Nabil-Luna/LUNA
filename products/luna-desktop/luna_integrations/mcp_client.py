"""Explicitly configured MCP stdio client; never auto-starts configured servers."""
from __future__ import annotations

import asyncio
import re
import os
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from .permissions import PermissionLevel, PermissionManager


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    command: str
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("MCP server name is required.")
        if not self.command.strip() or "\x00" in self.command:
            raise ValueError("MCP command is invalid.")
        if any(not isinstance(arg, str) or "\x00" in arg for arg in self.args):
            raise ValueError("MCP arguments must be plain strings.")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or not isinstance(value, str) or "\x00" in value
               for key, value in self.env.items()):
            raise ValueError("MCP environment entries are invalid.")


class MCPConnector:
    """One-shot MCP connection. Each connect/call requires explicit approval."""

    @staticmethod
    def _child_environment(config: MCPServerConfig) -> dict[str, str] | None:
        # Do not leak unrelated API keys or the full parent process environment to MCP servers.
        safe_names = (
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME",
            "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LANG", "LC_ALL",
        )
        environment = {key: os.environ[key] for key in safe_names if key in os.environ}
        environment.update(config.env)
        return environment or None

    @staticmethod
    async def list_tools(config: MCPServerConfig, approved: bool = False) -> list[dict]:
        PermissionManager().require(
            "start_mcp_server_and_list_tools", PermissionLevel.EXTERNAL_ACTION, approved
        )
        config.validate()
        try:
            from mcp import Client, StdioServerParameters
        except ImportError as exc:
            raise RuntimeError("Install the optional MCP SDK from requirements-mcp.txt.") from exc

        params = StdioServerParameters(
            command=config.command, args=list(config.args), env=MCPConnector._child_environment(config)
        )
        async with Client(params) as client:
            result = await client.list_tools()
            return [
                {"name": item.name, "description": item.description or "", "input_schema": getattr(item, "input_schema", getattr(item, "inputSchema", {}))}
                for item in result.tools
            ]

    @staticmethod
    async def call_tool(
        config: MCPServerConfig, tool_name: str, arguments: dict, approved: bool = False
    ) -> dict:
        PermissionManager().require(
            "invoke_mcp_tool:" + str(tool_name), PermissionLevel.HIGH_IMPACT, approved
        )
        config.validate()
        if not tool_name or not isinstance(arguments, dict):
            raise ValueError("A tool name and object arguments are required.")
        try:
            from mcp import Client, StdioServerParameters
        except ImportError as exc:
            raise RuntimeError("Install the optional MCP SDK from requirements-mcp.txt.") from exc

        params = StdioServerParameters(
            command=config.command, args=list(config.args), env=MCPConnector._child_environment(config)
        )
        async with Client(params) as client:
            result = await client.call_tool(tool_name, arguments)
            return {
                "is_error": bool(getattr(result, "is_error", getattr(result, "isError", False))),
                "structured_content": getattr(result, "structured_content", getattr(result, "structuredContent", None)),
                "text": "\n".join(
                    block.text for block in result.content if getattr(block, "type", None) == "text"
                ),
            }
