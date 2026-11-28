"""Small local permission gate shared by optional LUNA tools.

This module deliberately does not execute actions. Callers must obtain an
explicit approval for actions classified as external or high impact.
"""
from enum import Enum
from typing import Any


class PermissionLevel(str, Enum):
    READ_ONLY = "read_only"
    LOCAL_CHANGE = "local_change"
    EXTERNAL_ACTION = "external_action"
    HIGH_IMPACT = "high_impact"


class PermissionRequired(PermissionError):
    def __init__(self, action: str, level: PermissionLevel):
        self.action = action
        self.level = level
        super().__init__(f"Explicit approval required for {action} ({level.value}).")


BUILTIN_TOOL_LEVELS = {
    # Purely informational; window titles are later sent to the configured model.
    "open_app": PermissionLevel.LOCAL_CHANGE,
    "search_web": PermissionLevel.EXTERNAL_ACTION,
    "list_windows": PermissionLevel.EXTERNAL_ACTION,
    "focus_window": PermissionLevel.LOCAL_CHANGE,
    "browser_navigate": PermissionLevel.EXTERNAL_ACTION,
    "browser_read_page": PermissionLevel.EXTERNAL_ACTION,
    "browser_close": PermissionLevel.LOCAL_CHANGE,
    "organize_downloads": PermissionLevel.LOCAL_CHANGE,
    "create_document": PermissionLevel.LOCAL_CHANGE,
    "type_text": PermissionLevel.LOCAL_CHANGE,
    "remember_fact": PermissionLevel.LOCAL_CHANGE,
    "search_memory": PermissionLevel.READ_ONLY,
}


def builtin_tool_level(action: str) -> PermissionLevel:
    """Return the shared permission level; unknown tools default to high impact."""
    if not isinstance(action, str) or not action:
        raise ValueError("An action name is required.")
    return BUILTIN_TOOL_LEVELS.get(action, PermissionLevel.HIGH_IMPACT)


class PermissionManager:
    """Deterministic allow/deny policy; no implicit approvals or persistence."""

    def __init__(self, allow_local_changes: bool = False):
        self.allow_local_changes = bool(allow_local_changes)

    def check(self, action: str, level: PermissionLevel, approved: bool = False) -> bool:
        if not action or not isinstance(action, str):
            raise ValueError("An action name is required.")
        level = PermissionLevel(level)
        if level is PermissionLevel.READ_ONLY:
            return True
        if level is PermissionLevel.LOCAL_CHANGE and self.allow_local_changes:
            return True
        if approved is True:
            return True
        raise PermissionRequired(action, level)

    def require(self, action: str, level: PermissionLevel, approved: bool = False) -> None:
        self.check(action, level, approved=approved)
