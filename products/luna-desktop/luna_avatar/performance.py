"""Performance profiles for the LUNA avatar stack: Low / Balanced / High.

The profiles are *budgets*, not a second animation engine: every value here is
a knob an existing consumer (renderer page, behavior engine, control room)
applies through its own settings. Nothing in this module touches Qt or the
renderers directly, so it is safe to resolve a profile offscreen or in tests.

The default device target is the 8 GB integrated-Graphics Windows machine;
``resolve_profile`` can auto-suggest a mode from total RAM when the host does
not pin one explicitly.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

PROFILE_NAMES = ("low", "balanced", "high")

# Effects levels: 0 = off, 1 = normal, 2 = full (glow, particles, shadows).
EFFECTS_LEVELS = (0, 1, 2)
# Idle motion levels: how much ambient life the behavior engine schedules.
IDLE_MOTION_LEVELS = ("off", "reduced", "full")


@dataclass(frozen=True)
class AvatarPerformanceProfile:
    """Immutable budget bundle for one performance mode."""

    name: str
    renderer_fps_cap: int
    behavior_tick_ms: int
    max_concurrent_gestures: int
    effects_level: int
    idle_motion: str
    viseme_smoothing_ms: int
    source: str = "explicit"

    def as_overrides(self) -> dict[str, object]:
        """Flat dict consumers may apply; keys are stable public contract."""
        data = asdict(self)
        data.pop("name", None)
        return data


_PROFILES: dict[str, AvatarPerformanceProfile] = {
    # Weakest daily-driver mode: fewer concurrent layers, capped FPS, no glow.
    "low": AvatarPerformanceProfile(
        name="low",
        renderer_fps_cap=30,
        behavior_tick_ms=90,
        max_concurrent_gestures=1,
        effects_level=0,
        idle_motion="reduced",
        viseme_smoothing_ms=70,
    ),
    "balanced": AvatarPerformanceProfile(
        name="balanced",
        renderer_fps_cap=45,
        behavior_tick_ms=60,
        max_concurrent_gestures=2,
        effects_level=1,
        idle_motion="full",
        viseme_smoothing_ms=45,
    ),
    "high": AvatarPerformanceProfile(
        name="high",
        renderer_fps_cap=60,
        behavior_tick_ms=40,
        max_concurrent_gestures=3,
        effects_level=2,
        idle_motion="full",
        viseme_smoothing_ms=30,
    ),
}


def build_profile(name: str) -> AvatarPerformanceProfile:
    """Return an immutable copy of the named profile."""
    key = str(name or "").strip().lower()
    if key not in _PROFILES:
        raise KeyError(f"Unknown performance mode: {name!r}. Expected one of {PROFILE_NAMES}.")
    return replace(_PROFILES[key])


def suggest_profile(total_ram_gb: float | None = None) -> AvatarPerformanceProfile:
    """Auto-suggest a mode from total RAM (conservative without measurements).

    ``None`` (unknown hardware) resolves to ``balanced``; the documented target
    device (8 GB, integrated graphics) resolves to ``balanced`` as well, while
    smaller machines drop to ``low`` and roomy ones unlock ``high``.
    """
    if total_ram_gb is None:
        return build_profile("balanced")
    try:
        ram = float(total_ram_gb)
    except (TypeError, ValueError):
        return build_profile("balanced")
    if ram <= 0:
        return build_profile("balanced")
    if ram < 6.0:
        return build_profile("low")
    if ram < 12.0:
        return build_profile("balanced")
    return build_profile("high")


def resolve_profile(
    mode: str | None = None,
    *,
    total_ram_gb: float | None = None,
) -> AvatarPerformanceProfile:
    """Resolve the active profile: explicit mode wins, otherwise RAM suggestion."""
    if mode is not None and str(mode).strip():
        profile = build_profile(mode)
        return replace(profile, source="explicit")
    profile = suggest_profile(total_ram_gb)
    return replace(profile, source="auto")


__all__ = [
    "AvatarPerformanceProfile",
    "EFFECTS_LEVELS",
    "IDLE_MOTION_LEVELS",
    "PROFILE_NAMES",
    "build_profile",
    "resolve_profile",
    "suggest_profile",
]
