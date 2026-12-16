"""LUNA-owned runtime joining specialist routing with the persistent task queue."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from .orchestrator import Orchestrator
from .subagents import LunaSubagentManager


class LunaAgentRuntime:
    """One bounded orchestrator; subagent work runs only on an explicit call."""

    def __init__(
        self,
        llm: Callable[[list[dict], str], str],
        tasks_path: str | Path,
        *,
        max_workers: int = 2,
    ):
        self.orchestrator = Orchestrator(llm, max_workers=max_workers)
        self.subagents = LunaSubagentManager(
            tasks_path=tasks_path,
            orchestrator=self.orchestrator,
            max_tasks=60,
            max_attempts=2,
        )
