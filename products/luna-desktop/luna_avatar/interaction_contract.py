"""Renderer-aware contract for manually triggerable LUNA avatar gestures."""
from __future__ import annotations

TALKINGHEAD_GESTURES = (
    "wave", "celebrate", "shrug", "open_palms", "hand_raise", "point",
    "wait", "think", "facepalm", "hand_on_heart", "explain", "present",
    "soft_emphasis", "look_around", "perk_up", "nod", "shake", "tilt",
)

# VRM's local viewer consumes the behavior reaction frame rather than the full
# gesture channel. Each alias below maps to a real existing animation/reaction.
VRM_GESTURE_REACTIONS = {
    "wave": "greeting",
    "nod": "acknowledge",
    "think": "thinking",
    "tilt": "curious",
}


def gestures_for_renderer(renderer: str, qt_gestures=()) -> tuple[str, ...]:
    """Return only manual gestures the selected renderer can actually play."""
    key = str(renderer or "").strip().lower()
    if key == "talkinghead":
        return TALKINGHEAD_GESTURES
    if key == "vrm":
        return tuple(VRM_GESTURE_REACTIONS)
    if key == "qt":
        return tuple(str(name) for name in qt_gestures if isinstance(name, str))
    # Loading and unknown renderers fail closed instead of promising a clip.
    return ()
