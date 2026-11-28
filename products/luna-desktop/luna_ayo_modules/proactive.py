"""Opt-in proactive engine. Disabled by default; one suggestion at a time; always explains why."""
from __future__ import annotations
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Optional

from .events import EventBus
from .policy import ContextPolicy


@dataclass
class Suggestion:
    key: str            # stable id for de-duplication
    text: str
    reason: str         # REQUIRED: why this was suggested
    action_type: str = "none"
    payload: Optional[Dict[str, Any]] = None

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("a suggestion must explain why it was generated")


class ProactiveEngine:
    MIN_INTERVAL = 30.0

    def __init__(self, policy: ContextPolicy, bus: Optional[EventBus] = None,
                 clock: Callable[[], float] = time.time, cooldown_s: float = 3600.0,
                 max_per_hour: int = 3):
        self._policy, self._bus, self._clock = policy, bus, clock
        self.enabled = False                 # disabled by default
        self.paused = False
        self.interval = 60.0
        self.cooldown_s, self.max_per_hour = cooldown_s, max_per_hour
        self._sources: List[Callable[[], Optional[Suggestion]]] = []
        self._last_check = 0.0
        self._pending: Optional[Suggestion] = None
        self._seen: Dict[str, float] = {}
        self._shown: Deque[float] = deque()

    def register_source(self, fn: Callable[[], Optional[Suggestion]]) -> None:
        self._sources.append(fn)

    def enable(self, interval_s: float = 60.0) -> None:
        if interval_s < self.MIN_INTERVAL:
            raise ValueError(f"interval must be >= {self.MIN_INTERVAL}s")
        self.interval, self.enabled, self.paused = float(interval_s), True, False
        self._last_check = self._clock()

    def disable(self) -> None:
        self.enabled, self._pending = False, None

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def tick(self) -> Optional[Suggestion]:
        """Call from a timer. Cheap when nothing is due. Returns the suggestion shown, if any."""
        now = self._clock()
        if not self.enabled or self.paused or self._pending is not None:
            return None
        if not self._policy.allow("proactive"):
            return None
        if now - self._last_check < self.interval:
            return None
        self._last_check = now
        while self._shown and now - self._shown[0] > 3600:
            self._shown.popleft()
        if self._seen:  # entries older than the cooldown can never block again
            cutoff = now - self.cooldown_s
            for key in [k for k, t in self._seen.items() if t < cutoff]:
                del self._seen[key]
        if len(self._shown) >= self.max_per_hour:
            return None
        for src in self._sources:
            try:
                s = src()
            except Exception:  # noqa: BLE001  a broken source must not stop the engine
                continue
            if s is None or now - self._seen.get(s.key, -1e18) < self.cooldown_s:
                continue
            self._pending, self._seen[s.key] = s, now
            self._shown.append(now)
            if self._bus:
                self._bus.publish("proactive.suggestion", key=s.key, text=s.text, reason=s.reason,
                                  action_type=s.action_type)
            return s
        return None

    def respond(self, key: str, accepted: bool) -> Optional[Suggestion]:
        s = self._pending
        if s is None or s.key != key:
            return None
        self._pending = None
        if self._bus:
            self._bus.publish("proactive.resolved", key=key, accepted=accepted)
        return s if accepted else None
