"""Single shared context policy for LUNA Desktop services.

Every desktop service that consults a ContextPolicy must use this one
instance, so mode decisions (incognito, gaming) stay consistent across
the whole app instead of each service keeping its own copy. The policy
state is in-memory only and is re-synced from the saved config on
startup and on every toggle.
"""
from __future__ import annotations

from typing import Optional

from luna_ayo_modules.policy import ContextPolicy


class SessionPolicy:
    """Thin facade over one shared ContextPolicy, synced from app config."""

    def __init__(self, policy: Optional[ContextPolicy] = None):
        self._policy = policy if policy is not None else ContextPolicy()

    @property
    def raw(self) -> ContextPolicy:
        return self._policy

    def sync_config(self, incognito: bool, gaming: bool) -> None:
        self._policy.set_mode("incognito", bool(incognito))
        self._policy.set_mode("gaming", bool(gaming))

    def allow(self, capability: str) -> bool:
        return self._policy.allow(capability)

    def why_blocked(self, capability: str) -> str:
        return self._policy.why_blocked(capability)
