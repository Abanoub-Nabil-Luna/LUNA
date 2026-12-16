"""Advanced gaze policy for LUNA: task elements, cursor, semantic glances.

This is the decision layer only. The display layer
(``LunaAvatarDisplay.look_at_screen_point`` / ``set_attention_target``) stays
the single place that converts a decision into renderer calls, so the policy
can be driven from the behavior engine, the agent, or tests without Qt.

Priority (highest wins while its hold time is alive):

1. ``task_point``  — explicit look after/while performing a computer task.
2. ``element``     — a concrete UI element rectangle (from UIA or the web view).
3. ``semantic``    — character glances: up while thinking, down while hesitant.
4. ``cursor``      — following the user's pointer while idle-attentive.
5. ``neutral``     — natural forward rest; returned to after any hold expires.

Blink timing is owned by the behavior engine; this policy never schedules
eyelid channels, so the two systems cannot fight over the same morphs.
"""
from __future__ import annotations

from dataclasses import dataclass

GAZE_SOURCES = ("task_point", "element", "semantic", "cursor", "neutral")
SEMANTIC_DIRECTIONS = ("up_thinking", "down_hesitant", "level")

# Normalized vertical offsets used when the renderer has no screen geometry
# (Qt fallback): negative is up, positive is down.
_SEMANTIC_OFFSETS: dict[str, tuple[float, float]] = {
    "up_thinking": (0.0, -0.55),
    "down_hesitant": (0.0, 0.45),
    "level": (0.0, 0.0),
}


@dataclass(frozen=True)
class GazeDecision:
    """One resolved gaze state for the current tick."""

    source: str
    target: tuple[float, float] | None  # global screen pixels when screen-based
    semantic: str | None                # populated for semantic glances
    hold_remaining_ms: int


def element_center(rect: tuple[float, float, float, float]) -> tuple[float, float]:
    """Center of a global ``(left, top, right, bottom)`` element rectangle."""
    if not isinstance(rect, tuple) or len(rect) != 4:
        raise ValueError("Element rect must be (left, top, right, bottom).")
    left, top, right, bottom = (float(v) for v in rect)
    if right <= left or bottom <= top:
        raise ValueError("Element rect must have right>left and bottom>top.")
    return ((left + right) / 2.0, (top + bottom) / 2.0)


def semantic_offset(direction: str) -> tuple[float, float]:
    """Normalized (x, y) offset for a semantic glance direction."""
    try:
        return _SEMANTIC_OFFSETS[direction]
    except KeyError as error:
        raise ValueError(
            f"Unknown semantic direction: {direction!r}. Expected one of {SEMANTIC_DIRECTIONS}."
        ) from error


class GazePolicy:
    """Expiring, priority-resolved gaze targets.

    All times are supplied by the caller (``now_ms``) so the policy is fully
    deterministic in tests and free of timer ownership.
    """

    def __init__(
        self,
        *,
        cursor_hold_ms: int = 1200,
        task_hold_ms: int = 2600,
        element_hold_ms: int = 2200,
        semantic_hold_ms: int = 1500,
        return_settle_ms: int = 900,
    ) -> None:
        self._holds = {
            "task_point": max(250, int(task_hold_ms)),
            "element": max(250, int(element_hold_ms)),
            "semantic": max(250, int(semantic_hold_ms)),
            "cursor": max(250, int(cursor_hold_ms)),
        }
        self.return_settle_ms = max(250, int(return_settle_ms))
        self._targets: dict[str, dict[str, object]] = {}

    # ── requests ─────────────────────────────────────────────────────────
    def _store_target(self, kind: str, target: object, *, now_ms: int, hold_ms: int | None) -> None:
        duration = self._holds[kind] if hold_ms is None else max(250, int(hold_ms))
        self._targets[kind] = {
            "target": target,
            "at": int(now_ms),
            "hold_ms": duration,
        }

    def set_task_point(
        self, x: float, y: float, *, now_ms: int, hold_ms: int | None = None
    ) -> None:
        self._store_target("task_point", (float(x), float(y)), now_ms=now_ms, hold_ms=hold_ms)

    def set_element(
        self,
        rect: tuple[float, float, float, float],
        *,
        now_ms: int,
        hold_ms: int | None = None,
    ) -> None:
        self._store_target("element", element_center(rect), now_ms=now_ms, hold_ms=hold_ms)

    def set_semantic(
        self, direction: str, *, now_ms: int, hold_ms: int | None = None
    ) -> None:
        if direction not in SEMANTIC_DIRECTIONS:
            raise ValueError(f"Unknown semantic direction: {direction!r}.")
        self._store_target("semantic", direction, now_ms=now_ms, hold_ms=hold_ms)

    def set_cursor(
        self, x: float, y: float, *, now_ms: int, hold_ms: int | None = None
    ) -> None:
        self._store_target("cursor", (float(x), float(y)), now_ms=now_ms, hold_ms=hold_ms)

    def clear(self, kind: str, *, now_ms: int | None = None) -> bool:
        """Drop one request source; unknown kinds are rejected."""
        if kind not in GAZE_SOURCES or kind == "neutral":
            raise ValueError(f"Cannot clear gaze source: {kind!r}.")
        return self._targets.pop(kind, None) is not None

    def clear_all(self) -> None:
        self._targets.clear()

    # ── resolution ───────────────────────────────────────────────────────
    def resolve(self, *, now_ms: int) -> GazeDecision:
        now = int(now_ms)
        for kind in ("task_point", "element", "semantic", "cursor"):
            entry = self._targets.get(kind)
            if entry is None:
                continue
            remaining = int(entry.get("hold_ms", self._holds[kind])) - (now - int(entry["at"]))
            if remaining <= 0:
                # Expired holds are dropped so a stale pointer/task never wins.
                del self._targets[kind]
                continue
            target = entry["target"]
            if kind == "semantic":
                return GazeDecision("semantic", None, str(target), remaining)
            return GazeDecision(kind, target, None, remaining)  # type: ignore[arg-type]
        return GazeDecision("neutral", None, None, self.return_settle_ms)


__all__ = [
    "GAZE_SOURCES",
    "GazeDecision",
    "GazePolicy",
    "SEMANTIC_DIRECTIONS",
    "element_center",
    "semantic_offset",
]
