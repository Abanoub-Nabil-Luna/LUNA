"""Small lazy-component cache with explicit release and optional RAM telemetry."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ResourceSnapshot:
    loaded_components: tuple[str, ...]
    rss_bytes: int | None
    available_bytes: int | None


class ResourceManager:
    """Does not kill processes or unload components while callers are using them."""
    def __init__(self):
        self._lock = threading.RLock()
        self._components = {}

    def get(self, name: str, factory: Callable):
        if not name or not callable(factory):
            raise ValueError("A component name and factory are required.")
        with self._lock:
            if name not in self._components:
                self._components[name] = factory()
            return self._components[name]

    def release(self, name: str, close: bool = True) -> bool:
        with self._lock:
            component = self._components.pop(name, None)
        if component is None:
            return False
        if close:
            for method in ("unload", "close", "shutdown"):
                callback = getattr(component, method, None)
                if callable(callback):
                    try:
                        callback()
                    except Exception:
                        # the component was not closed, so keep it cached and
                        # report the failure instead of silently dropping it
                        with self._lock:
                            self._components[name] = component
                        raise
                    break
        return True

    def release_all(self):
        with self._lock:
            names = list(self._components)
        for name in names:
            self.release(name)

    def snapshot(self) -> ResourceSnapshot:
        rss = available = None
        try:
            import psutil
            process = psutil.Process()
            rss = int(process.memory_info().rss)
            available = int(psutil.virtual_memory().available)
        except (ImportError, OSError, RuntimeError):
            pass
        with self._lock:
            loaded = tuple(sorted(self._components))
        return ResourceSnapshot(loaded, rss, available)
