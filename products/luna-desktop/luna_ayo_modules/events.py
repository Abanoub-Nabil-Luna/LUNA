"""Tiny thread-safe pub/sub used as the UI-facing event channel."""
from __future__ import annotations
import itertools, logging, threading, time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List

log = logging.getLogger("luna.events")
_ids = itertools.count(1)


@dataclass(frozen=True)
class Event:
    name: str
    payload: Dict[str, Any]
    ts: float = field(default_factory=time.time)
    id: int = field(default_factory=lambda: next(_ids))

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "ts": self.ts, "payload": self.payload}


class EventBus:
    def __init__(self, history: int = 500):
        self._subs: Dict[str, List[Callable[[Event], None]]] = {}
        self._lock = threading.RLock()
        self._history: Deque[Event] = deque(maxlen=history)

    def subscribe(self, name: str, handler: Callable[[Event], None]) -> Callable[[], None]:
        """name may be an exact event name, a prefix ending in '.*', or '*'."""
        with self._lock:
            self._subs.setdefault(name, []).append(handler)

        def unsubscribe() -> None:
            with self._lock:
                if handler in self._subs.get(name, []):
                    self._subs[name].remove(handler)
        return unsubscribe

    def publish(self, name: str, **payload: Any) -> Event:
        ev = Event(name, payload)
        with self._lock:
            self._history.append(ev)
            handlers = []
            for key, hs in self._subs.items():
                if key == "*" or key == name or (key.endswith(".*") and name.startswith(key[:-1])):
                    handlers.extend(hs)
        for h in handlers:  # handler errors must never break the publisher
            try:
                h(ev)
            except Exception:  # noqa: BLE001
                log.exception("event handler failed for %s", name)
        return ev

    def history(self, prefix: str = "") -> List[Event]:
        with self._lock:
            return [e for e in self._history if e.name.startswith(prefix)]
