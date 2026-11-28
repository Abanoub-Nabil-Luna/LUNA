"""Persistent, opt-in MCP server registry.

Only executable names, arguments and environment-variable *names* are stored.
Secret values are resolved from the current process environment at launch time.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable

from .mcp_client import MCPServerConfig


class MCPServerRegistry:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path.home() / ".luna_ai" / "mcp_servers.json"
        self._servers: dict[str, dict] = {}
        self.load()

    def load(self):
        if not self.path.exists():
            self._servers = {}
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("servers"), list):
            raise ValueError("Unsupported or invalid MCP registry file.")
        servers = {}
        for item in data["servers"]:
            if not isinstance(item, dict):
                raise ValueError("Invalid MCP server entry.")
            name = str(item.get("name", "")).strip()
            config = MCPServerConfig(
                name=name,
                command=str(item.get("command", "")),
                args=tuple(item.get("args", ())),
                env={},
            )
            config.validate()
            env_map = item.get("env_from", {})
            if not isinstance(env_map, dict) or any(
                not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k))
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(v))
                for k, v in env_map.items()
            ):
                raise ValueError("MCP env_from must map valid environment names to valid variable names.")
            if name in servers:
                raise ValueError("Duplicate MCP server name.")
            servers[name] = {"name": name, "command": config.command, "args": list(config.args),
                             "env_from": dict(env_map), "enabled": bool(item.get("enabled", True))}
        self._servers = servers

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "servers": list(self._servers.values())},
                             ensure_ascii=False, indent=2)
        fd, temporary = tempfile.mkstemp(prefix="mcp-", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def list_servers(self) -> list[dict]:
        return [{**item, "args": list(item["args"]), "env_from": dict(item["env_from"])}
                for item in self._servers.values()]

    def add_or_update(self, name: str, command: str, args: Iterable[str] = (),
                      env_from: dict | None = None, enabled: bool = True):
        key = str(name).strip()
        env_from = dict(env_from or {})
        MCPServerConfig(key, command, tuple(args), {}).validate()
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k))
               or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(v)) for k, v in env_from.items()):
            raise ValueError("Invalid environment variable mapping.")
        self._servers[key] = {"name": key, "command": command, "args": list(args),
                              "env_from": env_from, "enabled": bool(enabled)}
        self._save()

    def remove(self, name: str) -> bool:
        removed = self._servers.pop(name, None) is not None
        if removed:
            self._save()
        return removed

    def set_enabled(self, name: str, enabled: bool):
        if name not in self._servers:
            raise KeyError(name)
        self._servers[name]["enabled"] = bool(enabled)
        self._save()

    def resolve(self, name: str) -> MCPServerConfig:
        item = self._servers.get(name)
        if not item:
            raise KeyError(name)
        if not item["enabled"]:
            raise PermissionError("This MCP server is disabled.")
        env = {}
        for target, source in item["env_from"].items():
            value = os.environ.get(source)
            if value is None:
                raise EnvironmentError(f"Required environment variable {source} is not set.")
            env[target] = value
        config = MCPServerConfig(item["name"], item["command"], tuple(item["args"]), env)
        config.validate()
        return config
