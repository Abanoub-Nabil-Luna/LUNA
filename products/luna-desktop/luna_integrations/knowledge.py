"""Bridge between LUNA Desktop and the luna_ayo_modules Arabic-aware memory core.

The knowledge base is a local facts store, separate from the chat history
database. Writing is blocked while incognito mode is active; reading stays
local and never leaves the machine.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from luna_ayo_modules.memory import MemoryStore
from luna_ayo_modules.policy import ContextPolicy

ALLOWED_KINDS = ("fact", "event", "project", "note")


class KnowledgeBase:
    """Opt-in persistent knowledge memory with incognito-aware writes."""

    def __init__(self, path: Path, incognito: Optional[Callable[[], bool]] = None,
                 policy: Optional[ContextPolicy] = None):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._owns_policy = policy is None
        self._policy = policy if policy is not None else ContextPolicy()
        self._store = MemoryStore(path=str(path), policy=self._policy)
        self._incognito = incognito or (lambda: False)

    def set_incognito(self, incognito: Callable[[], bool]) -> None:
        if not callable(incognito):
            raise TypeError("incognito must be a callable returning bool.")
        if not self._owns_policy:
            raise RuntimeError(
                "this KnowledgeBase shares a policy; sync modes via the policy owner."
            )
        self._incognito = incognito

    def _sync_policy(self) -> None:
        if self._owns_policy:
            self._policy.set_mode("incognito", bool(self._incognito()))

    def remember(self, text: str, kind: str = "fact") -> Optional[int]:
        if kind not in ALLOWED_KINDS:
            raise ValueError("kind must be one of: {}.".format(", ".join(ALLOWED_KINDS)))
        self._sync_policy()
        return self._store.add(text, kind=kind, source="luna-agent")

    def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        self._sync_policy()
        return self._store.search(query, limit=limit)

    def forget(self, memory_id: int) -> bool:
        return self._store.delete(int(memory_id))

    def close(self) -> None:
        self._store.close()
