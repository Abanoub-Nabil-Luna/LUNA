"""LUNA Violet Glass: design tokens, motion tokens and pure helpers.

This module has no Qt import on purpose, so it can be unit-tested anywhere.
Every colour, radius and duration used by the desktop UI comes from here.
"""

from __future__ import annotations

THEME_NAME = "LUNA Violet Glass"

# Flat colour set consumed by build_stylesheet() and by luna_app.THEMES.
VIOLET_THEME = {
    "bg": "#120E24",
    "card": "#1E1840",
    "text": "#F1EDFF",
    "accent": "#8B6CFF",
    "border": "#3A3170",
    "input": "#171235",
}

VIOLET_TOKENS = {
    "color": {
        # Backdrop (painted once and cached, see luna_ui/backdrop.py)
        "bg_top_left": "#1A1336",
        "bg_mid": "#140F2B",
        "bg_deep": "#0C0A1A",
        "glow_violet": "#7C5CFF",
        "glow_indigo": "#4B3FD0",
        # Text
        "text_primary": "#F1EDFF",
        "text_secondary": "#B6AEDB",
        "text_tertiary": "#8F86BC",
        "text_link": "#B7A6FF",
        # Accent
        "accent": "#8B6CFF",
        "accent_top": "#7352F0",
        "accent_bottom": "#5B3DE0",
        "accent_soft": "#2E2560",
        # Surfaces
        "surface_deep": "#100C22",
        "surface_raised": "#261F50",
        "bubble_assistant": "#2A2352",
        "bubble_system": "#221B47",
        "node_fill": "#C9BCFF",
        "code_bg": "#171235",
        # Lines. border is decorative; border_strong carries 3:1 on inputs.
        "border": "#3A3170",
        "border_strong": "#6757B8",
        "border_active": "#8B6CFF",
        "focus_ring": "#B7A6FF",
        # Status
        "status_ok": "#3DDBB0",
        "status_warn": "#F2B84B",
        "status_danger": "#FF5C7A",
    },
    "spacing": {"xs": 4, "sm": 8, "md": 16, "lg": 24, "xl": 32, "xxl": 48},
    "radius": {"sm": 8, "md": 14, "lg": 20, "xl": 28, "panel": 36, "pill": 999},
}

# Durations in ms. One value per purpose; nothing is repeated under two names.
# Exit is always faster than enter. Keyboard-initiated actions never animate.
MOTION = {
    "press": 100,
    "fast": 150,
    "base": 200,
    "slow": 260,
    "page_in": 160,
    "page_out": 120,
    "dialog_in": 170,
    "keyboard": 0,
}

# Non-uniform stagger offsets (ms) for a group entrance. Longer lists continue
# with a fixed 50 ms step.
STAGGER_MS = (0, 60, 110, 170, 220, 290, 340)

# Orb profiles. period_ms is one full breath; breath is the scale amplitude;
# ring modulates the static rings; ripple scales the expanding rings.
ORB_PROFILES = {
    "idle": {"period_ms": 6400, "breath": 0.025, "ring": 0.15, "ripple": 0.0},
    "thinking": {"period_ms": 3200, "breath": 0.060, "ring": 0.35, "ripple": 0.0},
    "listening": {"period_ms": 1800, "breath": 0.035, "ring": 0.20, "ripple": 1.0},
    "executing": {"period_ms": 1000, "breath": 0.050, "ring": 0.50, "ripple": 0.0},
}

REDUCED_MOTION_CAP_MS = 120


def motion_duration(name: str, reduced: bool = False) -> int:
    """Duration for a named motion token. Reduced motion keeps short fades only."""
    value = MOTION[name]
    if reduced:
        return min(value, REDUCED_MOTION_CAP_MS)
    return value


def stagger_delays(count: int, reduced: bool = False) -> list[int]:
    """Entrance delays for count items. Reduced motion shows them together."""
    if count < 0:
        raise ValueError("count must not be negative")
    if reduced:
        return [0] * count
    delays = list(STAGGER_MS[:count])
    while len(delays) < count:
        delays.append(delays[-1] + 50)
    return delays


def state_from_status(text: str) -> str:
    """Map the Arabic status line shown in the header to an orb state."""
    value = (text or "").replace("…", "").replace("...", "").strip()
    if value == "يفكر":
        return "thinking"
    if value == "يستمع":
        return "listening"
    if value == "ينفذ":
        return "executing"
    return "idle"
