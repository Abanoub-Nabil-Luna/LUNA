"""Natural, renderer-independent behavior engine for the LUNA digital human.

The engine produces VRM 1.0 expressions, ARKit-compatible facial coefficients,
gaze, head motion, breathing, visemes, and non-repeating idle micro-actions.
It has no Qt, GPU, model, network, or audio-device dependency.

A renderer can consume :class:`AvatarFrame` directly. The current Qt avatar uses
a compatibility adapter; a future VRM/3D renderer can consume the same frame.
"""
from __future__ import annotations

import json
import math
import random
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .presentation import normalize_avatar_presentation


_STATES = {"ready", "listening", "thinking", "speaking", "error", "offline"}


def _load_facs_catalog() -> dict:
    relative_catalog = Path(__file__).resolve().parent / "data" / "facs.json"
    candidates = [relative_catalog]
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        candidates.append(Path(frozen_root) / "luna_avatar" / "data" / "facs.json")
    for candidate in candidates:
        try:
            if candidate.is_file():
                catalog = json.loads(candidate.read_text(encoding="utf-8"))
                break
        except (OSError, json.JSONDecodeError):
            catalog = None
    else:
        catalog = None

    # LUNA's additions are shared with the WebEngine MotionEngine catalog. Keep
    # the upstream FACS AU map intact and merge only the extra expression recipes.
    if catalog is not None:
        extras = [
            Path(__file__).resolve().parent / "data" / "luna-facs-extras.json",
        ]
        if frozen_root:
            extras.append(Path(frozen_root) / "luna_avatar" / "data" / "luna-facs-extras.json")
        for candidate in extras:
            try:
                if candidate.is_file():
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                    catalog.setdefault("expressions", {}).update(data.get("expressions", {}))
                    break
            except (OSError, json.JSONDecodeError, TypeError):
                continue
        return catalog

    # The behavior engine remains usable with its compact built-in fallback profiles.
    return {"au_map": {}, "expressions": {}}


_FACS_CATALOG = _load_facs_catalog()
_VRM_PRESETS = (
    "neutral", "happy", "angry", "sad", "relaxed", "surprised",
    "aa", "ih", "ou", "ee", "oh", "blink", "blinkLeft", "blinkRight",
    "lookUp", "lookDown", "lookLeft", "lookRight",
)
_VISEMES = {
    "a": "aa", "aa": "aa", "ah": "aa", "0": "aa",
    "i": "ih", "ih": "ih", "ee": "ee", "e": "ee",
    "u": "ou", "ou": "ou", "oo": "ou",
    "o": "oh", "oh": "oh",
}
_EMOTION_ALIASES = {
    "joy": "happy", "glad": "happy",
    "anxious": "tender", "worried": "tender", "concern": "tender", "concerned": "tender",
    "curiosity": "curious", "interested": "curious",
    "concentration": "pensive", "thinking": "pensive", "focused": "pensive",
    "tired": "sleepy", "calm": "neutral", "relaxed": "neutral",
    "neutral": "neutral",
    "mixed": "neutral",
}
_EMOTIONS = {
    "neutral": {},
    "happy": {"happy": 0.62},
    "sad": {"sad": 0.60},
    "angry": {"angry": 0.52},
    "relaxed": {"relaxed": 0.58},
    "surprised": {"surprised": 0.58},
    "curious": {"custom:curious": 0.55},
    "concerned": {"custom:concerned": 0.58},
    "focused": {"custom:focused": 0.48},
}
_ARKIT_EMOTIONS = {
    "neutral": {},
    "happy": {
        "mouthSmileLeft": 0.22, "mouthSmileRight": 0.24,
        "cheekSquintLeft": 0.08, "cheekSquintRight": 0.09,
        "eyeSquintLeft": 0.04, "eyeSquintRight": 0.04,
    },
    "sad": {
        "browInnerUp": 0.30, "mouthFrownLeft": 0.20,
        "mouthFrownRight": 0.22, "eyeSquintLeft": 0.06,
        "eyeSquintRight": 0.06,
    },
    "angry": {
        "browDownLeft": 0.24, "browDownRight": 0.25,
        "noseSneerLeft": 0.06, "noseSneerRight": 0.06,
        "mouthFrownLeft": 0.12, "mouthFrownRight": 0.12,
    },
    "relaxed": {
        "mouthSmileLeft": 0.06, "mouthSmileRight": 0.06,
        "eyeSquintLeft": 0.04, "eyeSquintRight": 0.04,
    },
    "surprised": {
        "browInnerUp": 0.32, "eyeWideLeft": 0.20,
        "eyeWideRight": 0.20, "jawOpen": 0.10,
    },
    "curious": {
        "browInnerUp": 0.15, "browOuterUpLeft": 0.20,
        "mouthPucker": 0.035,
    },
    "concerned": {
        "browInnerUp": 0.25, "browDownLeft": 0.08,
        "browDownRight": 0.06, "mouthFrownLeft": 0.09,
        "mouthFrownRight": 0.10,
    },
    "focused": {
        "browDownLeft": 0.10, "browDownRight": 0.10,
        "eyeSquintLeft": 0.08, "eyeSquintRight": 0.08,
    },
}
_REACTIONS = {
    "greeting": {"emotion": "happy", "weight": 0.34, "yaw": 0.0, "pitch": -2.0, "roll": 1.4, "nod": 0.0, "duration": 1.25},
    "acknowledge": {"emotion": "relaxed", "weight": 0.20, "yaw": 0.0, "pitch": 0.0, "roll": 0.0, "nod": 2.8, "duration": 0.85},
    "curious": {"emotion": "curious", "weight": 0.62, "yaw": 2.5, "pitch": -1.5, "roll": 4.0, "nod": 0.0, "duration": 1.35},
    "amused": {"emotion": "happy", "weight": 0.48, "yaw": -1.0, "pitch": 0.0, "roll": 2.0, "nod": 0.0, "duration": 1.45},
    "concerned": {"emotion": "concerned", "weight": 0.58, "yaw": 0.0, "pitch": 1.8, "roll": -1.0, "nod": 0.0, "duration": 1.6},
    "surprised": {"emotion": "surprised", "weight": 0.65, "yaw": 0.0, "pitch": -2.4, "roll": 0.0, "nod": 0.0, "duration": 0.95},
    "thinking": {"emotion": "focused", "weight": 0.38, "yaw": -2.0, "pitch": -3.0, "roll": -2.0, "nod": 0.0, "duration": 1.8},
    "encourage": {"emotion": "happy", "weight": 0.28, "yaw": 0.0, "pitch": -0.8, "roll": 0.0, "nod": 2.0, "duration": 1.0},
    "listen": {"emotion": "relaxed", "weight": 0.12, "yaw": 0.0, "pitch": 0.8, "roll": 2.0, "nod": 0.0, "duration": 1.2},
    "apologetic": {"emotion": "sad", "weight": 0.28, "yaw": 0.0, "pitch": 2.0, "roll": -1.0, "nod": 0.0, "duration": 1.1},
}


_GESTURES = {
    "wave": {"duration": 1.45, "channels": {"arm_lift_right": 0.82, "elbow_bend_right": 0.78, "hand_wave_right": 1.0}},
    "celebrate": {"duration": 1.25, "channels": {"arm_lift_left": 0.92, "arm_lift_right": 0.92, "elbow_bend_left": 0.22, "elbow_bend_right": 0.22}},
    "shrug": {"duration": 1.0, "channels": {"arm_lift_left": 0.40, "arm_lift_right": 0.40, "elbow_bend_left": 0.58, "elbow_bend_right": 0.58}},
    "open_palms": {"duration": 1.55, "channels": {"arm_lift_left": 0.32, "arm_lift_right": 0.32, "elbow_bend_left": 0.62, "elbow_bend_right": 0.62}},
    "hand_raise": {"duration": 1.15, "channels": {"arm_lift_right": 0.95, "elbow_bend_right": 0.10}},
    "perk_up": {"duration": 0.95, "channels": {"arm_lift_left": 0.16, "arm_lift_right": 0.16, "gesture_head_pitch": 0.05}},
    "point": {"duration": 1.0, "channels": {"arm_lift_right": 0.46, "elbow_bend_right": 0.24}},
    "wait": {"duration": 1.1, "channels": {"arm_lift_right": 0.55, "elbow_bend_right": 0.55}},
    "think": {"duration": 1.4, "channels": {"arm_lift_right": 0.34, "elbow_bend_right": 0.82}},
    "facepalm": {"duration": 1.0, "channels": {"arm_lift_right": 0.82, "elbow_bend_right": 0.90}},
    "hand_on_heart": {"duration": 1.3, "channels": {"arm_lift_right": 0.30, "elbow_bend_right": 0.88}},
    "explain": {"duration": 2.0, "channels": {"arm_lift_left": 0.40, "arm_lift_right": 0.40, "elbow_bend_left": 0.62, "elbow_bend_right": 0.62}},
    "present": {"duration": 1.55, "channels": {"arm_lift_right": 0.74, "elbow_bend_right": 0.28}},
    "soft_emphasis": {"duration": 0.92, "channels": {"arm_lift_right": 0.34, "elbow_bend_right": 0.48, "gesture_head_pitch": 0.055}},
    "nod": {"duration": 0.72, "channels": {"gesture_head_pitch": 0.14}},
    "shake": {"duration": 0.88, "channels": {"gesture_head_yaw": 0.14}},
    "tilt": {"duration": 1.35, "channels": {"gesture_head_roll": 0.13}},
    "look_around": {"duration": 1.4, "channels": {"gesture_head_yaw": 0.18}},
    "jump": {"duration": 0.9, "channels": {"gesture_body_bounce": 0.08}},
    "dance": {"duration": 2.2, "channels": {"gesture_head_roll": 0.08, "gesture_head_yaw": 0.09, "gesture_body_bounce": 0.035, "hand_wave_right": 0.55}},
}
_GESTURE_OSCILLATIONS = {"shake", "look_around", "dance"}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _approach(current: float, target: float, rate: float, dt: float) -> float:
    return target + (current - target) * math.exp(-rate * dt)


def _smooth01(value: float) -> float:
    value = _clamp(value)
    return value * value * (3.0 - 2.0 * value)


def respiration_envelope(phase: float) -> float:
    """Return a smooth inhale / short hold / longer exhale breathing curve."""
    phase = float(phase) % 1.0
    inhale_end = 0.34
    hold_end = 0.40
    exhale_end = 0.90
    if phase < inhale_end:
        return _smooth01(phase / inhale_end)
    if phase < hold_end:
        return 1.0
    if phase < exhale_end:
        return 1.0 - _smooth01((phase - hold_end) / (exhale_end - hold_end))
    # Post-exhale recoil dips briefly below rest so breathing oscillates around 0.5.
    return -0.08 * math.sin(math.pi * (phase - exhale_end) / (1.0 - exhale_end))


# Backward-compatible private alias used by focused engine tests.
_respiration_envelope = respiration_envelope


def _facs_profile(emotion: str, intensity: float) -> tuple[dict[str, float], dict[str, float]]:
    """Resolve one FACS recipe into Action Units and calibrated ARKit channels.

    Blendshape coefficients are starter values from the MIT MotionEngine catalog;
    every production 3D avatar still needs per-rig visual calibration.
    """
    profile = _FACS_CATALOG.get("expressions", {}).get(emotion)
    if not profile or profile.get("kind", "mood") != "mood":
        return {}, {}
    action_units: dict[str, float] = {}
    blendshapes: dict[str, float] = {}
    au_map = _FACS_CATALOG.get("au_map", {})
    for au_name, level in profile.get("aus", {}).items():
        base_name, _, side = au_name.partition("_")
        weight = _clamp(float(level) * intensity)
        if weight <= 0.0:
            continue
        action_units[au_name] = weight
        for morph, multiplier in au_map.get(base_name, {}).items():
            if side == "L" and not morph.endswith("Left"):
                continue
            if side == "R" and not morph.endswith("Right"):
                continue
            blendshapes[morph] = _clamp(blendshapes.get(morph, 0.0) + weight * float(multiplier))
    return action_units, blendshapes


@dataclass(frozen=True)
class AvatarFrame:
    """One renderer-neutral animation frame.

    VRM expression values and ARKit blendshape values are normalized to [0, 1].
    Head rotations are degrees; look_at coordinates are normalized to [-1, 1].
    """
    time: float
    state: str
    emotion: str
    reaction: str
    gesture: str
    vrm_expressions: dict[str, float]
    custom_expressions: dict[str, float]
    arkit_blendshapes: dict[str, float]
    facs_action_units: dict[str, float]
    oculus_visemes: dict[str, float]
    look_at: dict[str, float]
    head_rotation: dict[str, float]
    body_motion: dict[str, float]
    speech_level: float
    enabled: bool = True
    presentation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly copy for a renderer bridge."""
        return asdict(self)


class LunaAvatarBehaviorEngine:
    """Procedural human-like behavior with layered, interruptible animation.

    The engine deliberately does not infer a user's emotional state by itself.
    The application may pass a low-confidence cue from its local text analyzer;
    neutral/uncertain input remains neutral.
    """

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._time = 0.0
        self._state = "ready"
        self._enabled = True
        self._presentation_context: dict[str, Any] = {
            "task_state": "idle",
            "approval_state": "none",
            "relationship_stage": "familiarizing",
            "social_tone": "soft",
            "gaze_target": "user",
        }
        self._verified_task_event_id = ""

        self._emotion = "neutral"
        self._emotion_intensity = 0.0
        self._emotion_remaining = 0.0
        self._emotion_confidence = 0.0

        self._reaction = ""
        self._reaction_elapsed = 0.0
        self._reaction_duration = 0.0
        self._reaction_intensity = 0.0
        self._last_reaction = ""
        self._reaction_cooldowns: dict[str, float] = {}
        self._gesture = ""
        self._gesture_elapsed = 0.0
        self._gesture_duration = 0.0
        self._gesture_intensity = 0.0
        self._gesture_cooldowns: dict[str, float] = {}

        self._attention_target: tuple[float, float] | None = None
        self._gaze = [0.0, 0.0]
        self._gaze_goal = [0.0, 0.0]
        self._saccade_remaining = self._rng.uniform(0.8, 2.2)

        self._blink_remaining = self._rng.uniform(2.0, 4.8)
        self._blink_elapsed: float | None = None
        self._blink_duration = 0.15
        self._blink_weight = 0.0
        self._double_blink_pending = False

        self._micro_remaining = self._rng.uniform(4.0, 8.0)
        self._micro_kind = ""
        self._micro_elapsed = 0.0
        self._micro_duration = 0.9
        self._micro_amplitude = 1.0
        self._last_micro_kind = ""

        self._viseme = ""
        self._oculus_viseme = ""
        self._viseme_weight = 0.0
        self._audio_level = 0.0
        self._speech_pace = 1.0
        self._speech_energy = 0.0
        self._speech_emphasis = 0.0
        self._speech_pause = 0.0
        self._expression_values: dict[str, float] = {}
        self._custom_values: dict[str, float] = {}
        self._arkit_values: dict[str, float] = {}
        self._micro_sign = -1.0 if self._rng.random() < 0.5 else 1.0

        self._breath_period = self._rng.uniform(3.6, 4.6)
        self._breath_target_period = self._breath_period
        self._breath_phase = self._rng.uniform(0.0, math.tau)
        self._idle_motion_level = "full"
        self._vrm_smoothing_rate = 9.0

    @property
    def presentation_context(self) -> dict[str, Any]:
        """Return a copy of the normalized avatar-presentation context."""
        return dict(self._presentation_context)

    def set_presentation_context(self, raw: Any) -> dict[str, Any]:
        """Apply model/user presentation hints without accepting task authority."""
        updates = normalize_avatar_presentation(raw, trusted_runtime=False)
        if updates:
            self._presentation_context.update(updates)
        return self.presentation_context

    def set_verified_task_state(
        self,
        task_state: str,
        *,
        source: str,
        event_id: str,
        approval_state: str | None = None,
    ) -> bool:
        """Apply task status only when supplied by a trusted VEIO runtime path.

        This method is intentionally separate from set_presentation_context:
        model-authored text must never declare a computer task completed or approved.
        """
        trusted_sources = {"agent_runtime", "tool_executor", "approval_queue"}
        source_key = str(source or "").strip().lower()
        event_key = str(event_id or "").strip()
        if source_key not in trusted_sources or not event_key:
            return False
        if event_key == self._verified_task_event_id:
            return False
        raw: dict[str, Any] = {"task_state": task_state}
        if approval_state is not None:
            raw["approval_state"] = approval_state
        updates = normalize_avatar_presentation(raw, trusted_runtime=True)
        if "task_state" not in updates:
            return False
        self._presentation_context.update(updates)
        self._verified_task_event_id = event_key
        return True

    @property
    def state(self) -> str:
        return self._state

    @property
    def emotion(self) -> str:
        return self._emotion

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        was_enabled = self._enabled
        self._enabled = enabled
        if not enabled:
            self._reaction = ""
            self._gesture = ""
            self._micro_kind = ""
            self._micro_elapsed = 0.0
            self._blink_elapsed = None
            self._blink_weight = 0.0
            self._double_blink_pending = False
            self._blink_remaining = self._rng.uniform(2.0, 3.8)
            self._gaze = [0.0, 0.0]
            self._gaze_goal = [0.0, 0.0]
            self.clear_attention_target()
            self._viseme = ""
            self._oculus_viseme = ""
            self._viseme_weight = 0.0
            self._audio_level = 0.0
            self.set_speech_prosody()
        elif not was_enabled:
            # Resume gently: don't continue a half-finished blink or old glance.
            self._blink_elapsed = None
            self._blink_weight = 0.0
            self._double_blink_pending = False
            self._blink_remaining = self._rng.uniform(0.65, 1.35)
            self._saccade_remaining = self._rng.uniform(0.45, 0.95)
            self._gaze = [0.0, 0.0]
            self._gaze_goal = [0.0, 0.0]
            if self._idle_motion_level != "off":
                self._micro_kind = ""
                self._micro_elapsed = 0.0
                self._micro_remaining = self._rng.uniform(2.0, 4.0)

    def set_performance_budget(
        self, *, idle_motion: str = "full", viseme_smoothing_ms: int = 45
    ) -> None:
        """Tune ambient motion and facial-channel response without loading new assets."""
        level = str(idle_motion or "full").strip().lower()
        if level not in {"off", "reduced", "full"}:
            level = "full"
        self._idle_motion_level = level
        smoothing_ms = max(25, min(120, int(viseme_smoothing_ms)))
        if int(viseme_smoothing_ms) > 120:
            # Requested smoothing beyond the supported window resolves to the
            # slowest supported facial rate instead of snapping back to fast.
            self._vrm_smoothing_rate = 4.0
        else:
            self._vrm_smoothing_rate = max(4.0, min(24.0, 1000.0 / smoothing_ms))
        if level == "off":
            self._micro_kind = ""
            self._micro_remaining = 9999.0
        elif level == "reduced":
            self._micro_remaining = max(self._micro_remaining, 8.0)

    def set_state(self, state: str) -> bool:
        state = str(state or "ready").strip().lower()
        if state not in _STATES:
            state = "ready"
        previous_state = self._state
        changed = state != previous_state
        self._state = state
        if changed:
            self._breath_target_period = self._next_breath_period()
        if state == "offline":
            self._reaction = ""
            self._gesture = ""
            self._micro_kind = ""
            self._micro_elapsed = 0.0
            self._blink_elapsed = None
            self._blink_weight = 0.0
            self._double_blink_pending = False
            self._blink_remaining = self._rng.uniform(2.0, 3.8)
            self._gaze = [0.0, 0.0]
            self._gaze_goal = [0.0, 0.0]
            self.clear_attention_target()
            self._viseme = ""
            self._oculus_viseme = ""
            self._viseme_weight = 0.0
            self._audio_level = 0.0
            self.set_speech_prosody()
        elif previous_state == "offline" and changed:
            # A fresh online session starts from eye contact and a clean blink cycle.
            self._blink_elapsed = None
            self._blink_weight = 0.0
            self._double_blink_pending = False
            self._blink_remaining = self._rng.uniform(0.65, 1.35)
            self._saccade_remaining = self._rng.uniform(0.45, 0.95)
            if self._idle_motion_level != "off":
                self._micro_kind = ""
                self._micro_elapsed = 0.0
                self._micro_remaining = self._rng.uniform(2.0, 4.0)
        elif changed and state == "listening":
            self.trigger_reaction("listen")
        elif changed and state == "thinking":
            self.trigger_reaction("thinking")
        return changed

    def set_emotion(
        self,
        emotion: str,
        intensity: float = 0.55,
        confidence: float = 1.0,
        duration: float = 3.5,
    ) -> bool:
        """Set a soft expression cue; uncertain classifier output is ignored."""
        key = str(emotion or "neutral").strip().lower()
        key = _EMOTION_ALIASES.get(key, key)
        known_facs_mood = key in _FACS_CATALOG.get("expressions", {}) and _FACS_CATALOG["expressions"][key].get("kind", "mood") == "mood"
        if key not in _EMOTIONS and not known_facs_mood:
            return False
        confidence = _clamp(confidence)
        if confidence < 0.30:
            return False
        if key == "neutral":
            intensity = 0.0
        self._emotion = key
        self._emotion_confidence = confidence
        self._emotion_intensity = _clamp(intensity) * confidence
        self._emotion_remaining = max(0.0, min(float(duration), 30.0))
        return True

    def trigger_reaction(self, name: str, intensity: float = 1.0, force: bool = False) -> bool:
        """Start a varied reaction, with a per-reaction cooldown against repetition."""
        name = str(name or "").strip().lower()
        profile = _REACTIONS.get(name)
        if profile is None or not self._enabled or self._state == "offline":
            return False
        if not force and self._reaction_cooldowns.get(name, 0.0) > 0.0:
            return False
        self._reaction = name
        self._reaction_elapsed = 0.0
        self._reaction_duration = profile["duration"] * self._rng.uniform(0.90, 1.14)
        self._reaction_intensity = _clamp(intensity * self._rng.uniform(0.94, 1.06))
        self._last_reaction = name
        self._reaction_cooldowns[name] = max(1.7, profile["duration"] * 1.35)
        return True

    def set_gesture(self, name: str, intensity: float = 1.0, force: bool = False) -> bool:
        """Play a varied humanoid gesture; repeated identical gestures are rate-limited."""
        key = str(name or "").strip().lower()
        profile = _GESTURES.get(key)
        if profile is None or not self._enabled or self._state == "offline":
            return False
        if not force and self._gesture_cooldowns.get(key, 0.0) > 0.0:
            return False
        # Do not stack or abruptly replace a still-playing body gesture.
        if not force and self._gesture:
            return False
        self._gesture = key
        self._gesture_elapsed = 0.0
        self._gesture_duration = profile["duration"] * self._rng.uniform(0.92, 1.10)
        self._gesture_intensity = _clamp(intensity * self._rng.uniform(0.92, 1.08))
        self._gesture_cooldowns[key] = max(2.6, profile["duration"] * 1.45)
        return True

    def set_attention_target(self, x: float | None, y: float | None) -> None:
        """Set a normalized gaze target. None returns to natural gaze exploration."""
        if x is None:
            self._attention_target = None
            return
        self._attention_target = (_clamp(x, -1.0, 1.0), _clamp(y or 0.0, -1.0, 1.0))

    def clear_attention_target(self) -> None:
        self._attention_target = None

    def set_viseme(self, name: str | None, weight: float = 0.0) -> None:
        """Set a VRM phoneme (aa/ih/ee/oh/ou), typically from TTS alignment."""
        raw = str(name or "").strip()
        key = raw.upper()
        oculus_names = {"PP", "FF", "TH", "DD", "KK", "CH", "SS", "NN", "RR", "AA", "E", "I", "O", "U"}
        self._oculus_viseme = key if key in oculus_names else ""
        if key == "SIL":
            self._viseme = ""
            self._oculus_viseme = ""
            self._viseme_weight = 0.0
            return
        vrm_map = {"AA": "aa", "E": "ee", "I": "ih", "O": "oh", "U": "ou"}
        if self._oculus_viseme:
            self._viseme = vrm_map.get(key, "")
        else:
            normalized = raw.casefold()
            self._viseme = _VISEMES.get(normalized, normalized if normalized in {"aa", "ih", "ee", "oh", "ou"} else "")
        self._viseme_weight = _clamp(weight) if (self._viseme or self._oculus_viseme) else 0.0

    def set_audio_level(self, level: float) -> None:
        """Fallback mouth activity from normalized audio RMS when phonemes are absent."""
        self._audio_level = _clamp(level)

    def set_speech_prosody(
        self,
        pace: float = 1.0,
        energy: float = 0.0,
        emphasis: float = 0.0,
        pause: float = 0.0,
    ) -> None:
        """Apply a lightweight TTS-timed prosody cue for synchronized body language.

        These are timing/text-derived cues, not a claim of acoustic pitch or RMS
        measurement. Call with defaults to smoothly return to the resting rhythm.
        """
        self._speech_pace = _clamp(pace, 0.65, 1.5)
        self._speech_energy = _clamp(energy)
        self._speech_emphasis = _clamp(emphasis)
        self._speech_pause = _clamp(pause)

    def _tick_cooldowns(self, dt: float) -> None:
        """Age action cooldowns with simulation time, not wall-clock time."""
        for clocks in (self._reaction_cooldowns, self._gesture_cooldowns):
            for name, remaining in tuple(clocks.items()):
                next_value = remaining - dt
                if next_value <= 0.0:
                    clocks.pop(name, None)
                else:
                    clocks[name] = next_value

    def _next_blink_interval(self) -> float:
        """Use different natural blink rhythms while listening, thinking and speaking."""
        ranges = {
            "listening": (2.0, 4.1),
            "thinking": (1.8, 3.5),
            "speaking": (2.7, 5.0),
        }
        low, high = ranges.get(self._state, (2.2, 5.6))
        return self._rng.uniform(low, high)

    def _next_breath_period(self) -> float:
        """Choose a calm adult respiration period and ease into state changes."""
        ranges = {
            "ready": (3.6, 4.8),
            "listening": (3.4, 4.5),
            "thinking": (3.8, 5.0),
            "speaking": (3.2, 4.2),
            "error": (3.3, 4.3),
            "offline": (3.8, 4.8),
        }
        low, high = ranges.get(self._state, (3.6, 4.8))
        return self._rng.uniform(low, high)

    def _update_blink(self, dt: float) -> float:
        if not self._enabled or self._state == "offline":
            self._blink_weight = 0.0
            return 0.0
        if self._blink_elapsed is None:
            self._blink_remaining -= dt
            if self._blink_remaining <= 0.0:
                self._blink_elapsed = 0.0
                self._blink_duration = self._rng.uniform(0.115, 0.185)
            else:
                return 0.0
        self._blink_elapsed += dt
        p = _clamp(self._blink_elapsed / self._blink_duration)
        self._blink_weight = math.sin(math.pi * p) ** 0.85
        if p >= 1.0:
            self._blink_elapsed = None
            if self._double_blink_pending:
                self._blink_remaining = self._rng.uniform(0.08, 0.18)
                self._double_blink_pending = False
            else:
                chance = {
                    "listening": 0.17,
                    "thinking": 0.19,
                    "speaking": 0.09,
                }.get(self._state, 0.14)
                self._double_blink_pending = self._rng.random() < chance
                self._blink_remaining = self._next_blink_interval()
                if self._double_blink_pending:
                    self._blink_remaining = self._rng.uniform(0.08, 0.18)
        return self._blink_weight

    def _update_gaze(self, dt: float) -> tuple[float, float]:
        if not self._enabled or self._state == "offline":
            goal = (0.0, 0.0)
        elif self._attention_target is not None:
            goal = self._attention_target
        elif self._state == "thinking":
            # A brief upper-side focus reads as thought, without exaggerated eye rolling.
            goal = (-0.28 + 0.12 * math.sin(self._time / 2.3), -0.34)
        else:
            self._saccade_remaining -= dt
            if self._saccade_remaining <= 0.0:
                if self._state == "listening":
                    self._gaze_goal = [
                        self._rng.uniform(-0.11, 0.11),
                        self._rng.uniform(-0.07, 0.07),
                    ]
                    self._saccade_remaining = self._rng.uniform(1.7, 3.8)
                elif self._state == "speaking":
                    self._gaze_goal = [
                        self._rng.uniform(-0.17, 0.17),
                        self._rng.uniform(-0.09, 0.08),
                    ]
                    self._saccade_remaining = self._rng.uniform(2.0, 4.4)
                else:
                    # Performance profiles reduce ambient gaze activity on weaker devices.
                    if self._idle_motion_level == "off":
                        self._gaze_goal = [0.0, 0.0]
                        self._saccade_remaining = self._rng.uniform(5.0, 8.0)
                    elif self._idle_motion_level == "reduced":
                        self._gaze_goal = [
                            self._rng.uniform(-0.16, 0.16),
                            self._rng.uniform(-0.09, 0.09),
                        ]
                        self._saccade_remaining = self._rng.uniform(2.8, 5.0)
                    else:
                        # Idle glances are wider and less regular than conversational eye contact.
                        self._gaze_goal = [
                            self._rng.uniform(-0.34, 0.34),
                            self._rng.uniform(-0.20, 0.20),
                        ]
                        self._saccade_remaining = self._rng.uniform(0.9, 3.1)
            goal = tuple(self._gaze_goal)
        rate = 11.0 if self._attention_target is not None else (
            7.2 if self._state in {"listening", "speaking"} else 6.5
        )
        self._gaze[0] = _approach(self._gaze[0], goal[0], rate, dt)
        self._gaze[1] = _approach(self._gaze[1], goal[1], rate, dt)
        return self._gaze[0], self._gaze[1]

    def _update_micro_motion(self, dt: float) -> tuple[float, float, float]:
        if not self._enabled or self._state in {"offline", "error"} or self._idle_motion_level == "off":
            return 0.0, 0.0, 0.0
        if not self._micro_kind:
            self._micro_remaining -= dt
            if self._micro_remaining <= 0.0:
                kinds = ["glance", "tilt", "settle", "micro_nod"]
                if self._last_micro_kind in kinds:
                    kinds.remove(self._last_micro_kind)
                self._micro_kind = self._rng.choice(kinds)
                self._micro_elapsed = 0.0
                self._micro_duration = self._rng.uniform(0.55, 1.35)
                self._micro_amplitude = self._rng.uniform(0.28, 0.55) if self._idle_motion_level == "reduced" else self._rng.uniform(0.65, 1.2)
                self._micro_sign = -1.0 if self._rng.random() < 0.5 else 1.0
                self._last_micro_kind = self._micro_kind
                self._micro_remaining = self._rng.uniform(10.0, 16.0) if self._idle_motion_level == "reduced" else self._rng.uniform(4.0, 9.0)
        if not self._micro_kind:
            return 0.0, 0.0, 0.0
        self._micro_elapsed += dt
        p = _clamp(self._micro_elapsed / self._micro_duration)
        envelope = math.sin(math.pi * p) ** 0.8
        amp = self._micro_amplitude * envelope
        yaw = pitch = roll = 0.0
        if self._micro_kind == "glance":
            yaw = self._micro_sign * 1.8 * amp
        elif self._micro_kind == "tilt":
            roll = self._micro_sign * 2.2 * amp
        elif self._micro_kind == "micro_nod":
            pitch = 1.1 * math.sin(math.pi * p) * amp
        elif self._micro_kind == "settle":
            yaw = 0.6 * math.sin(math.pi * p) * amp
            roll = -0.5 * math.sin(math.pi * p) * amp
        if p >= 1.0:
            self._micro_kind = ""
            self._micro_remaining = self._rng.uniform(10.0, 16.0) if self._idle_motion_level == "reduced" else self._rng.uniform(4.0, 9.0)
        return yaw, pitch, roll

    def _emotion_weight(self, dt: float) -> float:
        if self._emotion == "neutral":
            return 0.0
        if self._emotion_remaining > 0.0:
            self._emotion_remaining = max(0.0, self._emotion_remaining - dt)
        else:
            self._emotion_intensity = _approach(self._emotion_intensity, 0.0, 0.9, dt)
            if self._emotion_intensity < 0.008:
                self._emotion = "neutral"
                self._emotion_intensity = 0.0
        return self._emotion_intensity

    def step(self, dt: float) -> AvatarFrame:
        """Advance the behavior simulation and return one normalized frame."""
        dt = max(0.0, min(float(dt), 0.1))
        self._time += dt
        self._tick_cooldowns(dt)
        if not self._enabled:
            return self._neutral_frame()

        self._breath_period = _approach(
            self._breath_period, self._breath_target_period, 0.45, dt
        )
        blink = self._update_blink(dt)
        gaze_x, gaze_y = self._update_gaze(dt)
        micro_yaw, micro_pitch, micro_roll = self._update_micro_motion(dt)
        emotion_weight = self._emotion_weight(dt)

        vrm = {name: 0.0 for name in _VRM_PRESETS}
        custom: dict[str, float] = {}
        arkit: dict[str, float] = {}
        facs_action_units: dict[str, float] = {}

        facs_aus, facs_face = _facs_profile(self._emotion, emotion_weight)
        if facs_aus or self._emotion in _FACS_CATALOG.get("expressions", {}):
            facs_action_units.update(facs_aus)
            arkit.update(facs_face)
            # VRM 1.0 preset expressions are a coarse alternate output to
            # the detailed ARKit/FACS channels. Renderers should choose one
            # calibrated facial path rather than applying both on top of each other.
            vrm_preset = {
                "happy": "happy", "excited": "happy", "amused": "happy",
                "love": "happy", "proud": "happy", "relieved": "happy",
                "sad": "sad", "wistful": "sad", "disappointed": "sad",
                "angry": "angry", "surprise": "surprised",
                "fear": "surprised", "curious": "surprised",
                "sleepy": "relaxed", "tender": "relaxed",
            }.get(self._emotion)
            if vrm_preset:
                vrm[vrm_preset] = emotion_weight
        else:
            for name, value in _EMOTIONS.get(self._emotion, {}).items():
                target = emotion_weight * value
                if name.startswith("custom:"):
                    custom[name.split(":", 1)[1]] = target
                elif name in vrm:
                    vrm[name] = target
            for name, value in _ARKIT_EMOTIONS.get(self._emotion, {}).items():
                arkit[name] = value * emotion_weight

        reaction_yaw = reaction_pitch = reaction_roll = reaction_nod = 0.0
        reaction_name = self._reaction
        if self._reaction and self._reaction in _REACTIONS:
            profile = _REACTIONS[self._reaction]
            self._reaction_elapsed += dt
            p = _clamp(self._reaction_elapsed / max(0.01, self._reaction_duration))
            envelope = math.sin(math.pi * p) ** 0.85
            weight = envelope * self._reaction_intensity
            reaction_emotion = profile["emotion"]
            reaction_weight = weight * profile["weight"]
            reaction_aus, reaction_face = _facs_profile(_EMOTION_ALIASES.get(reaction_emotion, reaction_emotion), reaction_weight)
            if reaction_aus:
                for name, value in reaction_aus.items():
                    facs_action_units[name] = max(facs_action_units.get(name, 0.0), value)
                for name, value in reaction_face.items():
                    arkit[name] = max(arkit.get(name, 0.0), value)
            else:
                for name, value in _EMOTIONS.get(reaction_emotion, {}).items():
                    target = reaction_weight * value
                    if name.startswith("custom:"):
                        key = name.split(":", 1)[1]
                        custom[key] = max(custom.get(key, 0.0), target)
                    else:
                        vrm[name] = max(vrm.get(name, 0.0), target)
                for name, value in _ARKIT_EMOTIONS.get(reaction_emotion, {}).items():
                    arkit[name] = max(arkit.get(name, 0.0), value * reaction_weight)
            reaction_yaw = profile["yaw"] * weight
            reaction_pitch = profile["pitch"] * weight
            reaction_roll = profile["roll"] * weight
            reaction_nod = profile["nod"] * math.sin(math.tau * p) * weight
            if p >= 1.0:
                self._reaction = ""
        else:
            reaction_name = ""

        # VRM standard expression names for auto blink and lip sync.
        vrm["blink"] = blink
        vrm["blinkLeft"] = blink
        vrm["blinkRight"] = blink
        if self._viseme:
            vrm[self._viseme] = self._viseme_weight
        oculus_visemes = {self._oculus_viseme: self._viseme_weight} if self._oculus_viseme else {}
        speech_level = max(self._audio_level, self._viseme_weight)
        if not self._viseme and not self._oculus_viseme:
            # RMS fallback is intentionally subtle; a TTS phoneme stream wins.
            vrm["aa"] = max(vrm["aa"], speech_level * 0.52)

        if gaze_x > 0.06:
            vrm["lookRight"] = min(1.0, gaze_x)
        elif gaze_x < -0.06:
            vrm["lookLeft"] = min(1.0, -gaze_x)
        if gaze_y > 0.06:
            vrm["lookDown"] = min(1.0, gaze_y)
        elif gaze_y < -0.06:
            vrm["lookUp"] = min(1.0, -gaze_y)

        arkit["eyeBlinkLeft"] = blink
        arkit["eyeBlinkRight"] = blink
        arkit["eyeLookOutLeft"] = max(0.0, gaze_x)
        arkit["eyeLookInRight"] = max(0.0, gaze_x)
        arkit["eyeLookInLeft"] = max(0.0, -gaze_x)
        arkit["eyeLookOutRight"] = max(0.0, -gaze_x)
        arkit["eyeLookUpLeft"] = arkit["eyeLookUpRight"] = max(0.0, -gaze_y)
        arkit["eyeLookDownLeft"] = arkit["eyeLookDownRight"] = max(0.0, gaze_y)
        if self._oculus_viseme:
            # Oculus channels already encode the mouth pose, including closed
            # bilabial consonants; don't add a generic jaw-open signal on top.
            arkit["viseme_" + self._oculus_viseme] = self._viseme_weight
        elif self._viseme:
            # Generic VRM phoneme channel; this remains an approximation without a phoneme aligner.
            arkit["viseme_" + self._viseme] = self._viseme_weight
        else:
            arkit["jawOpen"] = max(arkit.get("jawOpen", 0.0), speech_level * 0.62)

        # Smooth expression channels to avoid snapping between facial poses.
        vrm = self._smooth_values("vrm", vrm, dt, rate=self._vrm_smoothing_rate)
        custom = self._smooth_values("custom", custom, dt, rate=7.5)
        arkit = self._smooth_values("arkit", arkit, dt, rate=9.0)
        # Bridge contract: the VRM preset channels are always present (zeros
        # included) so renderers can bind once and never re-scan key sets;
        # jawOpen is the ARKit channel the lip-sync bridge always reads.
        vrm = {name: _clamp(vrm.get(name, 0.0)) for name in _VRM_PRESETS}
        arkit["jawOpen"] = _clamp(arkit.get("jawOpen", 0.0))
        # الرمشة رِفلكس سريع (0.115-0.185 ثانية): التنعيم بيبطّل قيمتها،
        # فبتتمرّر خام لتفضل واضحة ومقرؤة للريندرر.
        raw_blink = _clamp(blink)
        vrm["blink"] = vrm["blinkLeft"] = vrm["blinkRight"] = raw_blink
        arkit["eyeBlinkLeft"] = arkit["eyeBlinkRight"] = raw_blink
        # ARKit bridge contract: mirrored blendshape pairs are always both
        # present so renderers can bind once; asymmetric moods keep the
        # passive side explicitly at zero instead of a missing key.
        for name in list(arkit):
            if name.endswith("Left"):
                arkit.setdefault(name[:-4] + "Right", 0.0)
            elif name.endswith("Right"):
                arkit.setdefault(name[:-5] + "Left", 0.0)

        breath_phase = (
            self._time / self._breath_period + self._breath_phase / math.tau
        ) % 1.0
        breath = respiration_envelope(breath_phase)
        if self._state == "speaking" and self._speech_pause < 0.35:
            # Continuous speech slightly reduces chest excursion; pauses permit a fuller inhale.
            breath = 0.5 + (breath - 0.5) * 0.82
        idle_sway = math.sin(self._time / 4.7) * 0.45 if self._state == "ready" else 0.18 * math.sin(self._time / 5.2)
        head = {
            "yaw": _clamp((gaze_x * 6.0 + micro_yaw + reaction_yaw), -12.0, 12.0),
            "pitch": _clamp((-gaze_y * 4.0 + micro_pitch + reaction_pitch + reaction_nod), -9.0, 9.0),
            "roll": _clamp((idle_sway + micro_roll + reaction_roll), -8.0, 8.0),
        }
        body = {
            "breath": 0.5 + 0.5 * breath,
            "lean": _clamp((reaction_pitch * 0.025), -0.15, 0.15),
            "shoulder_sway": math.sin(self._time / 5.1) * 0.018 if self._state != "offline" else 0.0,
            "arm_lift_left": 0.0,
            "arm_lift_right": 0.0,
            "elbow_bend_left": 0.0,
            "elbow_bend_right": 0.0,
            "hand_wave_right": 0.0,
            "gesture_head_pitch": 0.0,
            "gesture_head_yaw": 0.0,
            "gesture_head_roll": 0.0,
            "gesture_body_bounce": 0.0,
            "speech_pace": self._speech_pace if self._state == "speaking" else 1.0,
            "speech_energy": self._speech_energy if self._state == "speaking" else 0.0,
            "speech_emphasis": self._speech_emphasis if self._state == "speaking" else 0.0,
            "speech_pause": self._speech_pause if self._state == "speaking" else 0.0,
        }
        gesture_name = self._gesture
        if self._gesture and self._gesture in _GESTURES:
            self._gesture_elapsed += dt
            progress = _clamp(self._gesture_elapsed / max(0.01, self._gesture_duration))
            gesture_envelope = math.sin(math.pi * progress) ** 0.72
            gesture_strength = gesture_envelope * self._gesture_intensity
            for channel, amount in _GESTURES[self._gesture]["channels"].items():
                if channel == "hand_wave_right":
                    body[channel] = math.sin(self._gesture_elapsed * 13.5) * float(amount) * gesture_strength
                elif self._gesture in _GESTURE_OSCILLATIONS and channel.startswith("gesture_head_"):
                    body[channel] = math.sin(progress * math.tau * 2.0) * float(amount) * gesture_strength
                elif self._gesture == "dance" and channel == "gesture_body_bounce":
                    body[channel] = (0.5 + 0.5 * math.sin(progress * math.tau * 2.0)) * float(amount) * gesture_strength
                else:
                    body[channel] = _clamp(float(amount) * gesture_strength)
            if progress >= 1.0:
                self._gesture = ""
        else:
            gesture_name = ""
        head["pitch"] = _clamp(head["pitch"] + body["gesture_head_pitch"] * 35.0, -14.0, 14.0)
        head["yaw"] = _clamp(head["yaw"] + body["gesture_head_yaw"] * 35.0, -16.0, 16.0)
        head["roll"] = _clamp(head["roll"] + body["gesture_head_roll"] * 35.0, -12.0, 12.0)
        return AvatarFrame(
            time=round(self._time, 4),
            state=self._state,
            emotion=self._emotion,
            reaction=reaction_name,
            gesture=gesture_name,
            vrm_expressions={k: _clamp(v) for k, v in vrm.items()},
            custom_expressions={k: _clamp(v) for k, v in custom.items()},
            arkit_blendshapes={k: _clamp(v) for k, v in arkit.items()},
            facs_action_units={k: _clamp(v) for k, v in facs_action_units.items()},
            oculus_visemes={k: _clamp(v) for k, v in oculus_visemes.items()},
            look_at={"x": _clamp(gaze_x, -1.0, 1.0), "y": _clamp(gaze_y, -1.0, 1.0)},
            head_rotation=head,
            body_motion=body,
            speech_level=_clamp(speech_level),
            enabled=self._enabled,
            presentation=dict(self._presentation_context),
        )

    def _smooth_values(self, group: str, targets: dict[str, float], dt: float, rate: float) -> dict[str, float]:
        current = self._expression_values if group == "vrm" else self._custom_values if group == "custom" else self._arkit_values
        keys = set(current) | set(targets)
        updated = {
            key: _approach(current.get(key, 0.0), targets.get(key, 0.0), rate, dt)
            for key in keys
        }
        updated = {key: value for key, value in updated.items() if value > 0.001}
        if group == "vrm":
            self._expression_values = updated
        elif group == "custom":
            self._custom_values = updated
        else:
            self._arkit_values = updated
        return {key: _clamp(value) for key, value in updated.items()}

    def _neutral_frame(self) -> AvatarFrame:
        zero_vrm = {name: 0.0 for name in _VRM_PRESETS}
        return AvatarFrame(
            time=round(self._time, 4), state=self._state, emotion="neutral",
            reaction="", gesture="", vrm_expressions=zero_vrm, custom_expressions={},
            arkit_blendshapes={}, facs_action_units={}, oculus_visemes={}, look_at={"x": 0.0, "y": 0.0},
            head_rotation={"yaw": 0.0, "pitch": 0.0, "roll": 0.0},
            body_motion={"breath": 0.0, "lean": 0.0, "shoulder_sway": 0.0,
                         "arm_lift_left": 0.0, "arm_lift_right": 0.0,
                         "elbow_bend_left": 0.0, "elbow_bend_right": 0.0,
                         "hand_wave_right": 0.0, "gesture_head_pitch": 0.0,
                         "gesture_head_yaw": 0.0, "gesture_head_roll": 0.0,
                         "gesture_body_bounce": 0.0, "speech_pace": 1.0,
                         "speech_energy": 0.0, "speech_emphasis": 0.0, "speech_pause": 0.0},
            speech_level=0.0,
            enabled=False,
            presentation=dict(self._presentation_context),
        )


def _word_visemes(word: str) -> list[tuple[str, float]]:
    """Map Arabic/Latin graphemes to approximate visible mouth-shape units.

    Edge TTS supplies real word start/end timestamps. It does not supply Arabic
    phone-level timestamps here, so the units inside each word are a local
    articulation-based estimate, not forced phoneme alignment.
    """
    text = unicodedata.normalize("NFKC", str(word or "")).casefold()
    units: list[tuple[str, float]] = []
    has_vowel = False

    weights = {
        "PP": 0.78, "FF": 0.88, "TH": 0.72, "DD": 0.62,
        "KK": 0.66, "CH": 0.76, "SS": 0.70, "NN": 0.74,
        "RR": 0.72, "SIL": 0.30,
        "aa": 1.55, "ih": 1.25, "ee": 1.28, "oh": 1.40, "ou": 1.45,
    }

    def push(label: str, multiplier: float = 1.0) -> None:
        weight = weights[label] * max(0.25, float(multiplier))
        if units and units[-1][0] == label:
            previous_label, previous_weight = units[-1]
            units[-1] = (previous_label, previous_weight + weight)
        else:
            units.append((label, weight))

    arabic_consonants = {
        "ب": "PP", "م": "PP",
        "ف": "FF",
        "ث": "TH", "ذ": "TH", "ظ": "TH",
        "ت": "DD", "د": "DD", "ط": "DD", "ض": "DD", "ل": "DD", "ة": "DD",
        "ك": "KK", "ق": "KK", "خ": "KK", "غ": "KK",
        "ج": "CH", "ش": "CH",
        "س": "SS", "ز": "SS", "ص": "SS",
        "ن": "NN", "ر": "RR",
        # Throat/glottal sounds have little stable lip evidence; SIL avoids
        # inventing a strong mouth pose for them.
        "ء": "SIL", "ه": "SIL", "ح": "SIL", "ع": "SIL",
    }
    arabic_vowels = {
        "ا": "aa", "أ": "aa", "إ": "aa", "آ": "aa", "ٱ": "aa",
        "َ": "aa", "ً": "aa", "ٰ": "aa",
        "ِ": "ih", "ٍ": "ih",
        "ُ": "ou", "ٌ": "ou",
        "ي": "ih", "ى": "ih", "ئ": "ih",
        "و": "ou", "ؤ": "ou",
    }
    latin_consonants = {
        "b": "PP", "p": "PP", "m": "PP",
        "f": "FF", "v": "FF",
        "t": "DD", "d": "DD", "l": "DD",
        "k": "KK", "g": "KK", "q": "KK",
        "j": "CH", "s": "SS", "z": "SS",
        "n": "NN", "r": "RR",
        "h": "SIL",
    }
    latin_vowels = {"a": "aa", "e": "ee", "i": "ih", "o": "oh", "u": "ou", "y": "ee", "w": "ou"}
    digraphs = {"sh": "CH", "ch": "CH", "th": "TH", "dh": "TH", "ph": "FF"}

    index = 0
    while index < len(text):
        pair = text[index:index + 2]
        if pair in digraphs:
            push(digraphs[pair])
            index += 2
            continue

        char = text[index]
        if char == "ّ":
            if units:
                label, prior = units[-1]
                units[-1] = (label, prior * 1.45)
            index += 1
            continue
        if char in {"ْ", "ـ"} or char.isspace() or unicodedata.category(char).startswith("P"):
            index += 1
            continue

        label = arabic_vowels.get(char)
        if label is not None:
            push(label)
            has_vowel = True
        elif char in arabic_consonants:
            push(arabic_consonants[char])
        elif char in latin_vowels:
            push(latin_vowels[char])
            has_vowel = True
        elif char in latin_consonants:
            push(latin_consonants[char])
        index += 1

    # Unvocalized Arabic spelling omits short vowels. Add only a restrained
    # helper vowel in otherwise all-consonant words; explicit long/short
    # vowels always take precedence and are never doubled by this fallback.
    contains_arabic = any("\u0600" <= char <= "\u06ff" for char in text)
    if contains_arabic and not has_vowel and len(units) >= 2:
        expanded: list[tuple[str, float]] = []
        for position, unit in enumerate(units):
            expanded.append(unit)
            if position % 2 == 0 and position < len(units) - 1:
                expanded.append(("aa", weights["aa"] * 0.42))
        units = expanded

    return units or [("aa", weights["aa"])]


def build_viseme_timeline(word_boundaries: list[dict]) -> list[dict]:
    """Turn TTS timestamps into a richer Arabic/Latin viseme stream.

    WordBoundary timings are retained as supplied by Edge TTS (100-nanosecond
    ticks). SentenceBoundary is a coarse compatibility fallback: VEIO splits
    that interval across its visible words before estimating each word's
    grapheme-level mouth poses. Within-word phone timing remains approximate.
    """
    timeline: list[dict] = []
    for boundary in word_boundaries or []:
        try:
            start_ms = max(0.0, float(boundary.get("offset", 0)) / 10_000.0)
            duration_ms = max(20.0, float(boundary.get("duration", 0)) / 10_000.0)
            text = str(boundary.get("text", "")).strip()
        except (TypeError, ValueError, AttributeError):
            continue
        if not text:
            continue

        words = [word for word in text.split() if word]
        if not words:
            continue
        if len(words) == 1:
            timed_words = [(words[0], start_ms, duration_ms)]
        else:
            weights = [
                max(1.0, len(word.strip(".,!?،؛:;؟")) ** 0.75)
                for word in words
            ]
            total_weight = sum(weights) or 1.0
            cursor = start_ms
            timed_words = []
            for word, weight in zip(words, weights):
                word_duration = duration_ms * weight / total_weight
                timed_words.append((word, cursor, word_duration))
                cursor += word_duration

        for word, word_start, word_duration in timed_words:
            units = _word_visemes(word)
            total_weight = sum(weight for _, weight in units) or 1.0
            cursor_ms = word_start
            for viseme, weight in units:
                slot_ms = word_duration * weight / total_weight
                attack_gap = min(5.0, slot_ms * 0.055)
                release_gap = min(7.0, slot_ms * 0.075)
                event_start = cursor_ms + attack_gap
                event_end = cursor_ms + slot_ms - release_gap
                if event_end <= event_start:
                    event_start = cursor_ms
                    event_end = cursor_ms + slot_ms
                timeline.append({
                    "start_ms": round(event_start, 2),
                    "end_ms": round(event_end, 2),
                    "viseme": viseme,
                    "text": word,
                    "attack_ms": round(min(30.0, slot_ms * 0.24), 2),
                    "release_ms": round(min(32.0, slot_ms * 0.25), 2),
                })
                cursor_ms += slot_ms
    timeline.sort(key=lambda event: (event["start_ms"], event["end_ms"]))
    return timeline


def build_viseme_timeline_from_arrays(visemes: list[str], times_ms: list[float], durations_ms: list[float]) -> list[dict]:
    """Convert timestamped Oculus visemes (TalkingHead/HeadTTS contract) to events.

    This preserves phoneme labels and timing exactly; a renderer may apply the
    full Oculus blendshape set or map it to the five VRM vowel presets.
    """
    timeline: list[dict] = []
    for name, start, duration in zip(visemes or [], times_ms or [], durations_ms or []):
        key = str(name or "").strip().upper()
        if key not in {"PP", "FF", "TH", "DD", "KK", "CH", "SS", "NN", "RR", "AA", "E", "I", "O", "U"}:
            continue
        try:
            start_ms = max(0.0, float(start))
            duration_ms = max(0.0, float(duration))
        except (TypeError, ValueError):
            continue
        if duration_ms <= 0.0:
            continue
        timeline.append({"start_ms": round(start_ms, 2), "end_ms": round(start_ms + duration_ms, 2), "viseme": key})
    return sorted(timeline, key=lambda event: (event["start_ms"], event["end_ms"]))


def _prosody_word_records(word_boundaries: list[dict]) -> list[tuple[str, float, float]]:
    """Keep provider word boundaries one-to-one; timing stays provider-sourced."""
    records: list[tuple[str, float, float]] = []
    for boundary in word_boundaries or []:
        try:
            start_ms = max(0.0, float(boundary.get("offset", 0)) / 10_000.0)
            duration_ms = max(20.0, float(boundary.get("duration", 0)) / 10_000.0)
            text = str(boundary.get("text", "")).strip()
        except (TypeError, ValueError, AttributeError):
            continue
        if not text:
            continue
        records.append((text, start_ms, duration_ms))
    records.sort(key=lambda record: (record[1], record[1] + record[2]))
    return records


def _prosody_values(word: str, duration_ms: float, median_ms: float) -> tuple[float, float, float, float]:
    """Convert visible TTS word timing and punctuation into restrained prosody cues."""
    normalized = unicodedata.normalize("NFKC", str(word or "")).casefold()
    clean = normalized.strip(" \t.,!?،؛:;؟…ـ—-")
    ratio = max(0.45, min(2.0, float(duration_ms) / max(1.0, median_ms)))
    # Longer timed words are generally slower; brief words generally faster.
    pace = max(0.68, min(1.42, 1.08 / (ratio ** 0.24)))
    energy = 0.28 + max(0.0, min(0.34, (ratio - 0.85) * 0.22))
    emphasis = 0.0
    emphatic_words = {
        "مهم", "أكيد", "طبعا", "بالضبط", "فعلا", "بالتأكيد", "أبدا", "مستحيل",
        "great", "exactly", "important", "absolutely", "never", "yes",
    }
    if clean in emphatic_words:
        emphasis = 0.82
        energy = min(1.0, energy + 0.18)
    elif len(clean) >= 7:
        emphasis = 0.18
    if re.search(r"[!?؟!]", normalized):
        emphasis = max(emphasis, 0.46)
        energy = min(1.0, energy + 0.12)
    if re.search(r"[.!؟…]", normalized):
        pause = 0.78
    elif re.search(r"[,،;؛:]", normalized):
        pause = 0.38
    else:
        pause = 0.08
    if not clean:
        energy = 0.0
        emphasis = 0.0
    return round(pace, 3), round(max(0.0, min(1.0, energy)), 3), round(emphasis, 3), pause


def build_speech_prosody_timeline(word_boundaries: list[dict]) -> list[dict]:
    """Build conservative body-rhythm cues from Edge TTS timed word boundaries.

    Timing is provider-sourced. Energy/emphasis are inferred from relative word
    duration and punctuation, not waveform amplitude, pitch tracking, or emotion.
    """
    records = _prosody_word_records(word_boundaries)
    if not records:
        return []
    durations = sorted(record[2] for record in records)
    median = durations[len(durations) // 2]
    timeline = []
    for word, start_ms, duration_ms in records:
        pace, energy, emphasis, pause = _prosody_values(word, duration_ms, median)
        timeline.append({
            "start_ms": round(start_ms, 2),
            "end_ms": round(start_ms + duration_ms, 2),
            "word": word,
            "pace": pace,
            "energy": energy,
            "emphasis": emphasis,
            "pause": pause,
        })
    return timeline


def speech_prosody_at(position_ms: float, timeline: list[dict]) -> tuple[float, float, float, float]:
    """Return pace, energy, emphasis and pause for one audio playback position.

    A punctuation pause is applied only after its word ends and before the next
    word starts; it is never applied while the next word is being pronounced.
    """
    try:
        position = max(0.0, float(position_ms))
    except (TypeError, ValueError):
        return 1.0, 0.0, 0.0, 0.0
    events = sorted(
        (event for event in timeline or [] if isinstance(event, dict)),
        key=lambda event: float(event.get("start_ms", 0.0)),
    )
    for index, event in enumerate(events):
        try:
            start_ms = float(event.get("start_ms", 0.0))
            end_ms = float(event.get("end_ms", start_ms))
        except (TypeError, ValueError):
            continue
        if end_ms <= start_ms:
            continue
        if start_ms <= position < end_ms:
            span = max(1.0, end_ms - start_ms)
            progress = max(0.0, min(1.0, (position - start_ms) / span))
            try:
                pace = _clamp(float(event.get("pace", 1.0)), 0.65, 1.5)
                energy = _clamp(float(event.get("energy", 0.0)))
                emphasis = _clamp(float(event.get("emphasis", 0.0)))
            except (TypeError, ValueError):
                pace, energy, emphasis = 1.0, 0.0, 0.0
            emphasis *= max(0.0, min(1.0, 1.0 - abs(progress - 0.52) / 0.52))
            return pace, energy, emphasis, 0.08

        next_start = float("inf")
        if index + 1 < len(events):
            try:
                next_start = float(events[index + 1].get("start_ms", end_ms))
            except (TypeError, ValueError):
                next_start = end_ms
        if end_ms <= position < next_start:
            try:
                pause = _clamp(float(event.get("pause", 0.0)))
            except (TypeError, ValueError):
                pause = 0.0
            return 1.0, 0.04, 0.0, pause

    return 1.0, 0.0, 0.0, 0.0


def build_approximate_speech_prosody_timeline(text: str, duration_ms: float) -> list[dict]:
    """Approximate prosody for local TTS and preserve estimated punctuation gaps."""
    words = [word for word in str(text or "").split() if word]
    try:
        total_ms = max(0.0, float(duration_ms))
    except (TypeError, ValueError):
        return []
    if not words or total_ms <= 0.0:
        return []

    weights = [max(1.0, len(re.sub(r"[^\w]", "", word)) ** 0.75) for word in words]
    total_weight = sum(weights) or 1.0
    pause_after = []
    for word in words:
        if re.search(r"[.!؟…]", word):
            pause_after.append(min(180.0, total_ms * 0.12))
        elif re.search(r"[,،;؛:]", word):
            pause_after.append(min(95.0, total_ms * 0.07))
        else:
            pause_after.append(0.0)

    total_pause = sum(pause_after)
    pause_budget = total_ms * 0.22
    if total_pause > pause_budget > 0:
        factor = pause_budget / total_pause
        pause_after = [value * factor for value in pause_after]
        total_pause = pause_budget

    speech_duration = max(0.0, total_ms - total_pause)
    boundaries = []
    cursor = 0.0
    for word, weight, gap in zip(words, weights, pause_after):
        span = speech_duration * weight / total_weight
        boundaries.append({
            "offset": int(cursor * 10_000),
            "duration": int(span * 10_000),
            "text": word,
        })
        cursor += span + gap
    return build_speech_prosody_timeline(boundaries)


def build_approximate_viseme_timeline(text: str, duration_ms: float) -> list[dict]:
    """Fallback timeline for local TTS backends that do not expose word timing."""
    words = [word for word in str(text or "").split() if any(ch.isalnum() or '\u0600' <= ch <= '\u06ff' for ch in word)]
    try:
        total_ms = max(0.0, float(duration_ms))
    except (TypeError, ValueError):
        return []
    if not words or total_ms <= 0.0:
        return []
    # Longer words receive proportionally more time; punctuation naturally
    # remains in the gap between words.
    weights = [max(1, len(word.strip(".,!?،؛:;؟")) ** 0.75) for word in words]
    total_weight = sum(weights) or 1.0
    boundaries: list[dict] = []
    cursor_ms = 0.0
    for word, weight in zip(words, weights):
        word_duration = total_ms * weight / total_weight
        boundaries.append({
            "offset": int(cursor_ms * 10_000),
            "duration": int(word_duration * 10_000),
            "text": word,
        })
        cursor_ms += word_duration
    return build_viseme_timeline(boundaries)


__all__ = ["AvatarFrame", "LunaAvatarBehaviorEngine", "build_viseme_timeline", "build_viseme_timeline_from_arrays", "build_approximate_viseme_timeline", "build_speech_prosody_timeline", "build_approximate_speech_prosody_timeline", "speech_prosody_at"]
