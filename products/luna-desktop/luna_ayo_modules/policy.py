"""One ContextPolicy that every service consults (incognito / gaming / privacy / mic consent)."""
from __future__ import annotations
import threading
from typing import Optional, Set

from .events import EventBus

CAPABILITIES = {"memory_write", "chat_persist", "screen_capture", "timed_screen_capture",
                "proactive", "wake_word", "mic"}
MODES = {"incognito", "gaming", "privacy"}

# capability -> modes that block it
_BLOCKS = {
    "memory_write": {"incognito", "privacy"},
    "chat_persist": {"incognito", "privacy"},
    "screen_capture": {"incognito", "privacy"},
    "timed_screen_capture": {"incognito", "privacy", "gaming"},
    "proactive": {"gaming", "privacy"},
    "wake_word": {"privacy"},
    "mic": {"privacy"},
}


class ContextPolicy:
    """State is in-memory only on purpose: incognito never survives a restart.
    Mic access additionally requires an explicit user grant (default: denied)."""

    def __init__(self, bus: Optional[EventBus] = None):
        self._bus = bus
        self._modes: Set[str] = set()
        self._mic_granted = False
        self._lock = threading.RLock()

    def _emit(self) -> None:
        if self._bus:
            self._bus.publish("policy.changed", modes=sorted(self._modes), mic_granted=self._mic_granted)

    def set_mode(self, mode: str, on: bool) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        with self._lock:
            changed = (mode in self._modes) != on
            (self._modes.add if on else self._modes.discard)(mode)
        if changed:
            self._emit()

    def grant_mic(self, granted: bool) -> None:
        with self._lock:
            changed = self._mic_granted != granted
            self._mic_granted = granted
        if changed:
            self._emit()

    @property
    def modes(self) -> Set[str]:
        with self._lock:
            return set(self._modes)

    def allow(self, capability: str) -> bool:
        if capability not in CAPABILITIES:
            return False  # fail closed
        with self._lock:
            if self._modes & _BLOCKS.get(capability, set()):
                return False
            if capability in ("mic", "wake_word") and not self._mic_granted:
                return False
            return True

    def why_blocked(self, capability: str) -> str:
        if capability not in CAPABILITIES:
            return "unknown capability"
        with self._lock:
            hit = sorted(self._modes & _BLOCKS.get(capability, set()))
            if hit:
                return "blocked by mode: " + ", ".join(hit)
            if capability in ("mic", "wake_word") and not self._mic_granted:
                return "microphone permission not granted"
        return ""
