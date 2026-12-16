"""Structured, safe presentation cues for the LUNA digital-human avatar.

Presentation metadata controls only local avatar styling and animation. It never
grants tool permissions, changes agent execution state, or authorizes screen access.
Task completion/approval states are accepted only from a verified runtime caller.
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

ACTION_NAMES = frozenset({
    "wave", "angry", "surprised", "dance", "thinking", "lookaround",
    "blush", "relax", "sad", "sleepy", "goodbye", "clapping", "jump",
})
EXPRESSION_NAMES = frozenset({"happy", "angry", "sad", "surprised", "relaxed", "blinkright"})
EMOTION_NAMES = frozenset({
    "neutral", "relaxed", "happy", "shy", "sad", "anxious", "angry",
    "tired", "surprised", "thinking", "focused", "comforting", "curious",
    "concerned", "tender", "pensive", "sleepy", "excited", "embarrassed",
    "skeptical_smile", "uncertain", "amused", "proud",
})
RELATIONSHIP_STAGES = frozenset({"cautious", "familiarizing", "trusted", "close"})
TASK_STATES = frozenset({
    "idle", "working", "planned", "needs_approval", "uncertain",
    "completed", "failed", "blocked", "expired",
})
APPROVAL_STATES = frozenset({"none", "required", "optional", "approved", "denied", "expired"})
GESTURE_INTENTS = frozenset({
    "none", "greeting", "farewell", "listening", "thinking", "working",
    "approval", "success", "celebrate", "shy", "comfort", "apologize",
    "surprised", "angry", "dance",
})
SOCIAL_TONES = frozenset({"soft", "bright", "calm", "serious", "playful", "quiet"})
GAZE_TARGETS = frozenset({"user", "side", "down", "screen", "away", "none"})
DURATION_HINTS = frozenset({"short", "medium", "long", "hold"})

CONTROL_KEYS = {
    "action": "action",
    "expression": "expression",
    "emotion": "emotion",
    "gestureintent": "gesture_intent",
    "socialtone": "social_tone",
    "taskstate": "task_state",
    "gazetarget": "gaze_target",
    "durationhint": "duration_hint",
    "approvalstate": "approval_state",
    "relationshipstage": "relationship_stage",
    "speechenergy": "speech_energy",
}
_TAG_RE = re.compile(
    r"(?P<open>\[|【)\s*(?P<key>action|expression|emotion|gesture[_ -]?intent|"
    r"social[_ -]?tone|task[_ -]?state|gaze[_ -]?target|duration[_ -]?hint|"
    r"approval[_ -]?state|relationship[_ -]?stage|speech[_ -]?energy)"
    r"\s*[:=：＝]\s*(?P<value>[^\]】\r\n]{0,80})(?P<close>\]|】)",
    re.IGNORECASE,
)
_TICK = chr(96)
_PROTECTED_CODE_RE = re.compile(
    "(" + re.escape(_TICK) * 3 + r"[\s\S]*?" + re.escape(_TICK) * 3
    + "|" + re.escape(_TICK) + "[^" + re.escape(_TICK) + r"\n]*"
    + re.escape(_TICK) + ")"
)
_TOKEN_RE = re.compile(r"[^a-z0-9_ -]+", re.IGNORECASE)

_INTENSITY_BY_TONE = {
    "soft": 0.48, "bright": 0.72, "calm": 0.54,
    "serious": 0.43, "playful": 0.76, "quiet": 0.34,
}
_RELATIONSHIP_SCALE = {
    "cautious": 0.66, "familiarizing": 0.82, "trusted": 0.94, "close": 1.0,
}
_DURATION_SECONDS = {"short": 1.35, "medium": 2.8, "long": 5.0, "hold": 8.0}
_ACTION_EFFECTS = {
    "wave": {"emotion": "happy", "gesture": "wave", "reaction": "greeting"},
    "angry": {"emotion": "angry"},
    "surprised": {"emotion": "surprised", "reaction": "surprised"},
    "thinking": {"emotion": "focused", "gesture": "think", "reaction": "thinking"},
    "lookaround": {"emotion": "curious", "gesture": "look_around"},
    "blush": {"emotion": "embarrassed"},
    "relax": {"emotion": "relaxed"},
    "sad": {"emotion": "sad"},
    "sleepy": {"emotion": "sleepy"},
    "goodbye": {"emotion": "happy", "gesture": "wave"},
    "clapping": {"emotion": "excited", "gesture": "celebrate"},
    # dance/jump are recognized for forward compatibility, but not triggered
    # until the active renderer advertises a safe, calibrated clip.
    "dance": {},
    "jump": {},
}
_GESTURE_EFFECTS = {
    "greeting": {"emotion": "happy", "gesture": "wave", "reaction": "greeting"},
    "farewell": {"emotion": "happy", "gesture": "wave"},
    "listening": {"emotion": "relaxed", "reaction": "listen"},
    "thinking": {"emotion": "focused", "gesture": "think", "reaction": "thinking"},
    "working": {"gesture": "explain"},
    "approval": {"gesture": "nod"},
    "success": {"emotion": "happy", "gesture": "celebrate", "reaction": "encourage"},
    "celebrate": {"emotion": "happy", "gesture": "celebrate", "reaction": "encourage"},
    "shy": {"emotion": "embarrassed"},
    "comfort": {"emotion": "tender", "gesture": "hand_on_heart", "reaction": "encourage"},
    "apologize": {"emotion": "tender", "reaction": "apologetic"},
    "surprised": {"reaction": "surprised"},
    "angry": {"emotion": "angry"},
    "dance": {},
}
GESTURE_CHANNELS = {
    "wave": "hands", "celebrate": "hands", "shrug": "hands",
    "open_palms": "hands", "hand_raise": "hands", "point": "hands",
    "wait": "hands", "think": "hands", "facepalm": "hands",
    "hand_on_heart": "hands", "explain": "hands", "present": "hands",
    "soft_emphasis": "hands", "nod": "head", "shake": "head",
    "tilt": "head", "look_around": "head", "perk_up": "head",
}

def _token(value: Any) -> str:
    text = str(value or "").strip().casefold().replace("-", "_").replace(" ", "_")
    return _TOKEN_RE.sub("", text).strip("_")

def _normalise_value(key: str, value: Any, *, trusted_runtime: bool) -> Any:
    token = _token(value)
    choices = {
        "action": ACTION_NAMES,
        "expression": EXPRESSION_NAMES,
        "emotion": EMOTION_NAMES,
        "gesture_intent": GESTURE_INTENTS,
        "social_tone": SOCIAL_TONES,
        "relationship_stage": RELATIONSHIP_STAGES,
        "gaze_target": GAZE_TARGETS,
        "duration_hint": DURATION_HINTS,
    }
    if key in {"task_state", "approval_state"} and not trusted_runtime:
        return None
    if key in choices:
        return token if token in choices[key] else None
    if key == "task_state":
        return token if token in TASK_STATES else None
    if key == "approval_state":
        return token if token in APPROVAL_STATES else None
    if key == "speech_energy":
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return max(0.0, min(1.0, number)) if math.isfinite(number) else None
    return None

def normalize_avatar_presentation(
    raw: Mapping[str, Any] | None,
    *,
    trusted_runtime: bool = False,
) -> dict[str, Any]:
    """Return only known, bounded presentation fields.

    Untrusted model text cannot set task completion or approval status. Those
    fields require a trusted application/runtime caller.
    """
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, Any] = {}
    for source_key, value in raw.items():
        compact = re.sub(r"[^a-z]", "", str(source_key).casefold())
        key = CONTROL_KEYS.get(compact)
        if key is None:
            continue
        normalized = _normalise_value(key, value, trusted_runtime=trusted_runtime)
        if normalized is not None:
            result[key] = normalized
    return result

def _clean_unprotected_segment(segment: str, cue: dict[str, Any], *, trusted_runtime: bool) -> str:
    def replace(match: re.Match[str]) -> str:
        raw_key = re.sub(r"[^a-z]", "", match.group("key").casefold())
        key = CONTROL_KEYS.get(raw_key)
        if key is not None:
            value = _normalise_value(key, match.group("value"), trusted_runtime=trusted_runtime)
            if value is not None:
                cue[key] = value
        # Recognized control tags are presentation metadata, never spoken text.
        return ""
    return _TAG_RE.sub(replace, segment)

def parse_avatar_presentation_text(
    text: str,
    *,
    trusted_runtime: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Remove supported avatar-control tags outside code and return their cue.

    Tags inside fenced or inline code are kept verbatim. The returned cue is
    safe to pass to the local avatar controller; it cannot authorize tools.
    """
    source = str(text or "")
    cue: dict[str, Any] = {}
    pieces = _PROTECTED_CODE_RE.split(source)
    for index in range(0, len(pieces), 2):
        pieces[index] = _clean_unprotected_segment(pieces[index], cue, trusted_runtime=trusted_runtime)
    cleaned = "".join(pieces)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([،؛,.!?؟:])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, cue

def resolve_avatar_presentation_effects(
    cue: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Translate a normalized cue into existing LUNA emotion/reaction/gesture calls."""
    normalized = normalize_avatar_presentation(cue)
    effect: dict[str, Any] = {}
    action = _ACTION_EFFECTS.get(normalized.get("action", ""), {})
    intent = _GESTURE_EFFECTS.get(normalized.get("gesture_intent", ""), {})
    for source in (action, intent):
        for key, value in source.items():
            effect.setdefault(key, value)
    expression_map = {"blinkright": "shy"}
    emotion = normalized.get("emotion") or expression_map.get(normalized.get("expression", ""))
    if emotion:
        effect["emotion"] = emotion
    gesture = effect.get("gesture")
    if gesture:
        effect["gesture_channel"] = GESTURE_CHANNELS.get(gesture)
    tone = normalized.get("social_tone", "soft")
    relationship = normalized.get("relationship_stage", "familiarizing")
    effect["intensity"] = max(0.0, min(1.0, _INTENSITY_BY_TONE[tone] * _RELATIONSHIP_SCALE[relationship]))
    duration_hint = normalized.get("duration_hint", "medium")
    effect["duration"] = _DURATION_SECONDS[duration_hint]
    gaze = normalized.get("gaze_target")
    if gaze == "user":
        effect["semantic_gaze"] = "level"
    elif gaze in {"down", "away"}:
        effect["semantic_gaze"] = "down_hesitant"
    elif gaze == "side":
        effect["semantic_gaze"] = "up_thinking"
    # A model-authored "screen" hint is deliberately not converted to a screen
    # point. Only the approved UIA/screen-focus path can provide that target.
    return effect

__all__ = [
    "ACTION_NAMES", "APPROVAL_STATES", "DURATION_HINTS", "EMOTION_NAMES",
    "EXPRESSION_NAMES", "GAZE_TARGETS", "GESTURE_INTENTS", "RELATIONSHIP_STAGES",
    "SOCIAL_TONES", "TASK_STATES", "normalize_avatar_presentation",
    "parse_avatar_presentation_text", "resolve_avatar_presentation_effects",
]
