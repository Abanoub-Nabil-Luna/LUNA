"""Animated Qt fallback avatar and shared behavior controller for the LUNA persona.

Drop-in replacement for the previous ``lok_visual_avatar.py``: the public API
(``VisualAvatar``, ``state``, ``set_state``) is unchanged, so ``main.py`` needs
no edits.

What moves
----------
* Always: breathing, head sway, random blinks (sometimes double), antenna sway,
  eyes that glance around, and eyes that follow the mouse cursor.
* Per state: listening (head tilt, wide eyes, ear waves), thinking (eyes look
  up, orbiting dots), speaking (mouth, head bob, "talking hands", chest
  equalizer), error (sad face, head shake), offline (eyes closed, drooping, zzz).
* Gestures: wave, nod, shake, jump, dance, look_around, celebrate, perk_up, tilt.
  They play from a click / double-click / right-click menu, automatically while
  idle (rarely), on start-up (a wave), when the microphone opens (perk up) and
  on errors (shake).

The motion engine is plain Python (no Qt) and the widget only paints, so the
whole thing is light: Qt painting only, no images, models, network or assets.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QBrush, QPen, QPainter, QPainterPath, QRadialGradient, QCursor
from PySide6.QtWidgets import QWidget, QMenu

from .behavior import AvatarFrame, LunaAvatarBehaviorEngine, respiration_envelope
from .director import build_motionengine_answers, build_qt_fallback_cues
from .presentation import normalize_avatar_presentation, resolve_avatar_presentation_effects


# ---------------------------------------------------------------------------
# small math helpers
# ---------------------------------------------------------------------------
def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def _smooth(x: float) -> float:
    x = _clamp(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _window(p: float, fade_in: float, fade_out: float) -> float:
    """0 at both ends of p in [0, 1], 1 in the middle (smooth)."""
    return _smooth(p / fade_in) * _smooth((1.0 - p) / fade_out)


def _approach(current: float, target: float, rate: float, dt: float) -> float:
    return target + (current - target) * math.exp(-rate * dt)


def _keyframes(p: float, keys) -> float:
    """Smooth interpolation through (position, value) keys sorted by position."""
    if p <= keys[0][0]:
        return keys[0][1]
    for (p0, v0), (p1, v1) in zip(keys, keys[1:]):
        if p <= p1:
            return _lerp(v0, v1, _smooth((p - p0) / max(1e-9, p1 - p0)))
    return keys[-1][1]


# ---------------------------------------------------------------------------
# pose: everything the painter needs for one frame
# ---------------------------------------------------------------------------
@dataclass
class Pose:
    # Offsets are in avatar-canvas pixels (the canvas is 120 x 140).
    head_dx: float = 0.0
    head_dy: float = 0.0
    head_tilt: float = 0.0      # degrees, positive = clockwise
    body_dy: float = 0.0
    body_sx: float = 1.0
    body_sy: float = 1.0
    eye_dx: float = 0.0         # -1..1 gaze direction
    eye_dy: float = 0.0
    eye_open: float = 1.0       # 0 closed .. 1.3 wide
    eye_happy: float = 0.0      # 0..1, >0.5 draws "^ ^" eyes
    brow_l: float = 0.0         # -1 worried .. +1 raised
    brow_r: float = 0.0
    mouth_open: float = 0.0     # 0..1
    smile: float = 0.4          # -1 frown .. +1 big smile
    mouth_asymmetry: float = 0.0  # -1..1, different left/right mouth corners
    arm_l: float = 14.0         # degrees from hanging straight down
    arm_r: float = 14.0
    fore_l: float = 4.0         # forearm bend relative to the upper arm
    fore_r: float = 4.0
    antenna: float = 0.0        # degrees
    glow: float = 0.55
    ring: float = 0.0           # 0..1 pulse
    fx_dots: float = 0.0
    fx_dots_phase: float = 0.0  # radians
    fx_waves: float = 0.0
    fx_waves_phase: float = 0.0  # 0..1
    fx_zzz: float = 0.0
    fx_zzz_phase: float = 0.0   # 0..1
    fx_sparkle: float = 0.0
    fx_sparkle_phase: float = 0.0  # seconds
    eq: tuple = (0.15, 0.15, 0.15, 0.15, 0.15)
    gesture: str = ""
    time: float = 0.0


def _clamp_pose(p: Pose) -> Pose:
    p.head_dx = _clamp(p.head_dx, -8.0, 8.0)
    p.head_dy = _clamp(p.head_dy, -14.0, 10.0)
    p.head_tilt = _clamp(p.head_tilt, -22.0, 22.0)
    p.body_dy = _clamp(p.body_dy, -14.0, 8.0)
    p.body_sx = _clamp(p.body_sx, 0.85, 1.15)
    p.body_sy = _clamp(p.body_sy, 0.85, 1.15)
    p.eye_dx = _clamp(p.eye_dx, -1.0, 1.0)
    p.eye_dy = _clamp(p.eye_dy, -1.0, 1.0)
    p.eye_open = _clamp(p.eye_open, 0.0, 1.3)
    p.eye_happy = _clamp(p.eye_happy, 0.0, 1.0)
    p.brow_l = _clamp(p.brow_l, -1.0, 1.0)
    p.brow_r = _clamp(p.brow_r, -1.0, 1.0)
    p.mouth_open = _clamp(p.mouth_open, 0.0, 1.0)
    p.smile = _clamp(p.smile, -1.0, 1.0)
    p.mouth_asymmetry = _clamp(p.mouth_asymmetry, -1.0, 1.0)
    p.arm_l = _clamp(p.arm_l, -5.0, 170.0)
    p.arm_r = _clamp(p.arm_r, -5.0, 170.0)
    p.fore_l = _clamp(p.fore_l, -60.0, 90.0)
    p.fore_r = _clamp(p.fore_r, -60.0, 90.0)
    p.antenna = _clamp(p.antenna, -60.0, 60.0)
    p.glow = _clamp(p.glow, 0.0, 1.0)
    p.ring = _clamp(p.ring, 0.0, 1.0)
    p.fx_dots = _clamp(p.fx_dots, 0.0, 1.0)
    p.fx_waves = _clamp(p.fx_waves, 0.0, 1.0)
    p.fx_zzz = _clamp(p.fx_zzz, 0.0, 1.0)
    p.fx_sparkle = _clamp(p.fx_sparkle, 0.0, 1.0)
    p.eq = tuple(_clamp(v, 0.0, 1.0) for v in p.eq)
    return p


# ---------------------------------------------------------------------------
# gestures: each one edits the pose using p (0..1 progress), e (smooth
# envelope, 0 at both ends so every gesture starts and ends at the base pose)
# and tl (seconds since the gesture started)
# ---------------------------------------------------------------------------
def _g_wave(pose, p, e, tl):
    ph = max(0.0, tl - 0.25)
    swing = math.sin(math.tau * 2.8 * ph)
    pose.arm_r = _lerp(pose.arm_r, 122.0, e)
    pose.fore_r = _lerp(pose.fore_r, 48.0 + 30.0 * swing, e)
    pose.eye_happy = max(pose.eye_happy, e)
    pose.smile = _lerp(pose.smile, 1.0, e)
    pose.head_tilt += 5.0 * e
    pose.antenna += 8.0 * e * swing


def _g_nod(pose, p, e, tl):
    pose.head_dy += 3.6 * math.sin(math.tau * 2.0 * p) * e
    pose.eye_open *= 1.0 - 0.35 * e
    pose.smile = _lerp(pose.smile, 0.9, 0.8 * e)
    pose.brow_l += 0.3 * e
    pose.brow_r += 0.3 * e
    pose.antenna += 6.0 * math.sin(math.tau * 2.0 * p + 0.8) * e


def _g_shake(pose, p, e, tl):
    wob = math.sin(math.tau * 3.0 * p)
    pose.head_dx += 4.0 * wob * e
    pose.head_tilt += 2.5 * math.cos(math.tau * 3.0 * p) * e
    pose.smile = _lerp(pose.smile, -0.6, e)
    pose.eye_open *= 1.0 - 0.3 * e
    pose.brow_l -= 0.6 * e
    pose.brow_r -= 0.6 * e
    pose.antenna += 14.0 * wob * e


def _g_jump(pose, p, e, tl):
    crouch = math.sin(math.pi * p / 0.2) if p < 0.2 else 0.0
    land = math.sin(math.pi * (p - 0.8) / 0.2) if p > 0.8 else 0.0
    air = math.sin(math.pi * (p - 0.2) / 0.6) if 0.2 <= p <= 0.8 else 0.0
    height = 9.0 * air
    pose.body_dy += -height + 2.0 * (crouch + land)
    pose.head_dy += -height + 3.0 * (crouch + land)
    pose.body_sy *= 1.0 - 0.07 * (crouch + land) + 0.03 * air
    pose.body_sx *= 1.0 + 0.05 * (crouch + land)
    k = air ** 0.7
    pose.arm_l = _lerp(pose.arm_l, 150.0, k)
    pose.arm_r = _lerp(pose.arm_r, 150.0, k)
    pose.eye_happy = max(pose.eye_happy, k)
    pose.smile = _lerp(pose.smile, 1.0, k)
    pose.antenna += 12.0 * math.sin(math.tau * 2.0 * p) * e


def _g_dance(pose, p, e, tl):
    beat = abs(math.sin(math.tau * 1.0 * tl))      # 2 bounces per second
    side = math.sin(math.tau * 1.0 * tl)
    pose.body_dy -= 2.2 * beat * e
    pose.head_dy -= 3.0 * beat * e
    pose.head_dx += 3.2 * side * e
    pose.head_tilt += 9.0 * side * e
    pose.arm_l = _lerp(pose.arm_l, 95.0 + 45.0 * side, e)
    pose.arm_r = _lerp(pose.arm_r, 95.0 - 45.0 * side, e)
    pose.fore_l = _lerp(pose.fore_l, 25.0 * math.sin(math.tau * 2.0 * tl), e)
    pose.fore_r = _lerp(pose.fore_r, -25.0 * math.sin(math.tau * 2.0 * tl), e)
    pose.eye_happy = max(pose.eye_happy, e)
    pose.smile = _lerp(pose.smile, 1.0, e)
    pose.antenna += 16.0 * side * e
    pose.fx_sparkle = max(pose.fx_sparkle, 0.6 * e)


def _g_look_around(pose, p, e, tl):
    gx = _keyframes(p, ((0.0, 0.0), (0.18, -1.0), (0.42, -1.0), (0.62, 1.0), (0.84, 1.0), (1.0, 0.0)))
    k = _smooth(p / 0.08) * _smooth((1.0 - p) / 0.08)
    pose.eye_dx = _lerp(pose.eye_dx, gx, k)
    pose.eye_dy = _lerp(pose.eye_dy, -0.1, k)
    pose.head_dx += 3.0 * gx * k
    pose.head_tilt += 4.0 * gx * k


def _g_celebrate(pose, p, e, tl):
    hop = 5.0 * abs(math.sin(math.tau * 1.5 * tl)) * e
    pose.body_dy -= hop
    pose.head_dy -= hop
    pose.arm_l = _lerp(pose.arm_l, 158.0, e)
    pose.arm_r = _lerp(pose.arm_r, 158.0, e)
    pose.fore_l = _lerp(pose.fore_l, 25.0 * math.sin(math.tau * 3.0 * tl), e)
    pose.fore_r = _lerp(pose.fore_r, -25.0 * math.sin(math.tau * 3.0 * tl), e)
    pose.eye_happy = max(pose.eye_happy, e)
    pose.smile = _lerp(pose.smile, 1.0, e)
    pose.mouth_open = max(pose.mouth_open, 0.6 * e * (0.5 + 0.5 * math.sin(math.tau * 3.0 * tl)))
    pose.antenna += 18.0 * math.sin(math.tau * 3.0 * tl) * e
    pose.head_tilt += 6.0 * math.sin(math.tau * 1.5 * tl) * e
    pose.fx_sparkle = max(pose.fx_sparkle, e)


def _g_perk_up(pose, p, e, tl):
    pose.head_dy -= 2.5 * e
    pose.eye_open *= 1.0 + 0.25 * e
    pose.brow_l += 0.9 * e
    pose.brow_r += 0.9 * e
    pose.antenna += 22.0 * math.sin(math.tau * 3.0 * p) * e
    pose.body_sy *= 1.0 + 0.03 * e
    pose.body_dy -= 2.5 * 4.0 * p * (1.0 - p)
    pose.glow = min(1.0, pose.glow + 0.35 * e)


def _g_tilt(pose, p, e, tl):
    pose.head_tilt += 12.0 * e
    pose.head_dx += 1.5 * e
    pose.brow_l += 0.9 * e
    pose.brow_r -= 0.2 * e
    pose.eye_dx = _lerp(pose.eye_dx, 0.45, 0.8 * e)
    pose.eye_dy = _lerp(pose.eye_dy, -0.25, 0.8 * e)
    pose.smile += 0.3 * e
    pose.antenna += 8.0 * math.sin(math.tau * 1.2 * tl) * e


def _g_hand_on_heart(pose, p, e, tl):
    """Soft, centered hand-to-heart pose for gratitude and affectionate cues."""
    pulse = 0.025 * math.sin(math.tau * 1.2 * tl)
    pose.arm_l = _lerp(pose.arm_l, -48.0, e)
    pose.arm_r = _lerp(pose.arm_r, -48.0, e)
    pose.fore_l = _lerp(pose.fore_l, 23.0 + pulse * 100.0, e)
    pose.fore_r = _lerp(pose.fore_r, 23.0 - pulse * 100.0, e)
    pose.head_tilt += 1.8 * e
    pose.smile = _lerp(pose.smile, 0.82, e)
    pose.eye_happy = max(pose.eye_happy, 0.35 * e)
    pose.glow = min(1.0, pose.glow + 0.08 * e)



def _g_explain(pose, p, e, tl):
    """Open the forearms and palms in a calm explanatory rhythm."""
    wave = math.sin(math.tau * 1.2 * tl)
    pose.arm_l = _lerp(pose.arm_l, 64.0 + 5.0 * wave, e)
    pose.arm_r = _lerp(pose.arm_r, 64.0 - 5.0 * wave, e)
    pose.fore_l = _lerp(pose.fore_l, -42.0, e)
    pose.fore_r = _lerp(pose.fore_r, -42.0, e)
    pose.head_tilt += 1.5 * math.sin(math.tau * 0.8 * tl) * e
    pose.smile = _lerp(pose.smile, 0.52, 0.55 * e)


def _g_open_palms(pose, p, e, tl):
    """Raise both forearms with open, welcoming palms."""
    pulse = math.sin(math.tau * 0.8 * tl)
    pose.arm_l = _lerp(pose.arm_l, 48.0 + 3.0 * pulse, e)
    pose.arm_r = _lerp(pose.arm_r, 48.0 - 3.0 * pulse, e)
    pose.fore_l = _lerp(pose.fore_l, -32.0, e)
    pose.fore_r = _lerp(pose.fore_r, -32.0, e)
    pose.smile = _lerp(pose.smile, 0.56, 0.45 * e)


def _g_shrug(pose, p, e, tl):
    """Lift both shoulders and open the hands for a small, questioning shrug."""
    pulse = math.sin(math.pi * min(1.0, p))
    pose.arm_l = _lerp(pose.arm_l, 60.0, e)
    pose.arm_r = _lerp(pose.arm_r, 60.0, e)
    pose.fore_l = _lerp(pose.fore_l, -28.0, e)
    pose.fore_r = _lerp(pose.fore_r, -28.0, e)
    pose.head_dy -= 1.8 * pulse * e
    pose.head_tilt += 2.0 * e
    pose.brow_l += 0.25 * e
    pose.brow_r += 0.25 * e


def _g_think(pose, p, e, tl):
    """Rest a hand near the chin and direct the eyes slightly upward."""
    pose.arm_r = _lerp(pose.arm_r, 28.0, e)
    pose.fore_r = _lerp(pose.fore_r, -54.0, e)
    pose.head_tilt += 3.2 * e
    pose.eye_dy = _lerp(pose.eye_dy, -0.28, 0.65 * e)
    pose.eye_dx = _lerp(pose.eye_dx, 0.12, 0.65 * e)
    pose.brow_l += 0.22 * e
    pose.brow_r += 0.22 * e
    pose.smile = _lerp(pose.smile, 0.18, 0.35 * e)


def _g_facepalm(pose, p, e, tl):
    """Cover the upper face briefly, with a small downward head tilt."""
    pose.arm_r = _lerp(pose.arm_r, -58.0, e)
    pose.fore_r = _lerp(pose.fore_r, 48.0, e)
    pose.head_dy += 2.2 * e
    pose.head_tilt += 3.0 * e
    pose.eye_open *= 1.0 - 0.42 * e
    pose.brow_l -= 0.18 * e
    pose.brow_r -= 0.18 * e


def _g_point(pose, p, e, tl):
    """Extend the right forearm to direct attention to an object or region."""
    pose.arm_r = _lerp(pose.arm_r, 108.0, e)
    pose.fore_r = _lerp(pose.fore_r, -2.0, e)
    pose.head_dx += 1.4 * e
    pose.eye_dx = _lerp(pose.eye_dx, 0.36, 0.7 * e)


def _g_present(pose, p, e, tl):
    """Present something to the right with a relaxed open hand."""
    pose.arm_r = _lerp(pose.arm_r, 102.0, e)
    pose.fore_r = _lerp(pose.fore_r, -8.0, e)
    pose.head_dx += 1.8 * e
    pose.eye_dx = _lerp(pose.eye_dx, 0.32, 0.7 * e)
    pose.smile = _lerp(pose.smile, 0.48, 0.6 * e)


def _g_soft_emphasis(pose, p, e, tl):
    """Short, low-amplitude hand beat for one spoken point."""
    pulse = math.sin(math.pi * min(1.0, p))
    pose.arm_r = _lerp(pose.arm_r, 46.0, e)
    pose.fore_r = _lerp(pose.fore_r, -16.0, e)
    pose.head_dy -= 1.2 * pulse * e
    pose.smile = _lerp(pose.smile, 0.52, 0.45 * e)


# name -> (duration seconds, function, fade in, fade out, Arabic label)
_GESTURES = {
    "wave": (2.0, _g_wave, 0.15, 0.15, "لوّح"),
    "nod": (1.0, _g_nod, 0.12, 0.12, "هز راسك (موافق)"),
    "shake": (0.95, _g_shake, 0.12, 0.2, "هز راسك (لا)"),
    "jump": (0.9, _g_jump, 0.02, 0.02, "اقفز"),
    "dance": (3.6, _g_dance, 0.1, 0.1, "ارقص"),
    "look_around": (2.6, _g_look_around, 0.1, 0.1, "بص حواليك"),
    "celebrate": (2.4, _g_celebrate, 0.12, 0.12, "احتفل"),
    "perk_up": (0.8, _g_perk_up, 0.2, 0.3, "انتبه"),
    "tilt": (1.8, _g_tilt, 0.25, 0.25, "مال براسك"),
    "hand_on_heart": (1.35, _g_hand_on_heart, 0.20, 0.24, "ضع يدك على قلبك"),
    "explain": (2.0, _g_explain, 0.22, 0.24, "اشرح بيديك"),
    "present": (1.55, _g_present, 0.18, 0.22, "قدّم شيئًا"),
    "soft_emphasis": (0.92, _g_soft_emphasis, 0.10, 0.18, "أبرز نقطة"),
    "open_palms": (1.55, _g_open_palms, 0.20, 0.24, "افتح كفيك"),
    "shrug": (1.0, _g_shrug, 0.12, 0.18, "ارفع كتفيك"),
    "think": (1.4, _g_think, 0.22, 0.24, "فكر وضع يدك على ذقنك"),
    "facepalm": (1.0, _g_facepalm, 0.10, 0.20, "ضع يدك على وجهك"),
    "point": (1.0, _g_point, 0.16, 0.18, "أشر إلى شيء"),
}
GESTURES = tuple(_GESTURES)
GESTURE_LABELS = {name: spec[4] for name, spec in _GESTURES.items()}

_IDLE_GESTURES = (("look_around", 5), ("tilt", 3), ("wave", 1))
_CLICK_GESTURES = ("wave", "jump", "nod", "tilt", "look_around")

STATES = ("ready", "listening", "thinking", "speaking", "error", "offline")

# Smoothed per-state "mood": the avatar eases between these when the state changes.
_STATE_BASE = {
    "ready": dict(tilt=0.0, lift=0.0, eye=1.0, smile=0.40, brow_l=0.0, brow_r=0.0, glow=0.55,
                  droop=0.0, rest_arm=14.0, talk=0.0, dots=0.0, waves=0.0, zzz=0.0),
    "listening": dict(tilt=6.0, lift=-1.5, eye=1.2, smile=0.10, brow_l=0.55, brow_r=0.55, glow=0.75,
                      droop=0.0, rest_arm=14.0, talk=0.0, dots=0.0, waves=1.0, zzz=0.0),
    "thinking": dict(tilt=-5.0, lift=0.0, eye=0.92, smile=0.0, brow_l=0.85, brow_r=-0.15, glow=0.70,
                     droop=0.0, rest_arm=14.0, talk=0.0, dots=1.0, waves=0.0, zzz=0.0),
    "speaking": dict(tilt=0.0, lift=-0.5, eye=1.05, smile=0.25, brow_l=0.15, brow_r=0.15, glow=0.90,
                     droop=0.0, rest_arm=14.0, talk=1.0, dots=0.0, waves=0.0, zzz=0.0),
    "error": dict(tilt=-4.0, lift=2.0, eye=0.75, smile=-0.85, brow_l=-0.9, brow_r=-0.9, glow=0.95,
                  droop=28.0, rest_arm=8.0, talk=0.0, dots=0.0, waves=0.0, zzz=0.0),
    "offline": dict(tilt=9.0, lift=6.0, eye=0.0, smile=0.0, brow_l=0.0, brow_r=0.0, glow=0.12,
                    droop=55.0, rest_arm=20.0, talk=0.0, dots=0.0, waves=0.0, zzz=1.0),
}


def _speech_env(t: float) -> float:
    """Pseudo speech loudness: syllables inside words with small pauses between them."""
    syllable = 0.5 + 0.5 * math.sin(math.tau * 3.4 * t)
    word = 0.5 + 0.5 * math.sin(math.tau * 0.55 * t + 0.7)
    gate = _smooth((word - 0.18) / 0.2)
    flutter = 0.65 + 0.35 * math.sin(math.tau * 7.3 * t + 1.3)
    return _clamp(syllable * flutter * (0.15 + 0.85 * gate) * 1.15, 0.0, 1.0)


class AvatarMotion:
    """Turns (state, time, gestures, gaze) into a Pose. Pure Python, no Qt."""

    def __init__(self, rng: random.Random | None = None):
        self._rng = rng or random.Random()
        self._state = "ready"
        self._enabled = True
        self._t = 0.0
        self._base = dict(_STATE_BASE["ready"])
        self._gesture = ""
        self._g_elapsed = 0.0
        self._blink_in = self._next_blink_interval()
        self._blink_p = None
        self._breath_period = self._rng.uniform(3.6, 4.6)
        self._breath_target_period = self._breath_period
        self._breath_phase = self._rng.random()
        self._idle_in = self._rng.uniform(6.0, 12.0)
        self._gaze = [0.0, 0.0]
        self._sacc = [0.0, 0.0]
        self._sacc_in = 1.0
        self._look = None
        self._look_changed = -999.0
        self._eq = [0.15] * 5

    # -- control ----------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def gesture(self) -> str:
        return self._gesture

    def set_enabled(self, enabled: bool) -> None:
        was_enabled = self._enabled
        self._enabled = bool(enabled)
        if not self._enabled:
            self._gesture = ""
            self._blink_p = None
            self._blink_in = self._rng.uniform(2.0, 3.8)
        elif not was_enabled:
            self._blink_p = None
            self._blink_in = self._rng.uniform(0.65, 1.35)

    def set_state(self, state: str) -> bool:
        state = str(state or "ready").strip().lower()
        if state not in STATES:
            state = "ready"
        if state == self._state:
            return False
        previous_state = self._state
        self._state = state
        self._breath_target_period = self._next_breath_period()
        self._idle_in = self._rng.uniform(6.0, 10.0)
        if state == "offline":
            self._gesture = ""
            self._blink_p = None
            self._blink_in = self._rng.uniform(2.0, 3.8)
        else:
            if previous_state == "offline":
                self._blink_p = None
                self._blink_in = self._rng.uniform(0.65, 1.35)
            if self._enabled and state == "error":
                self._start("shake")
            elif self._enabled and state == "listening":
                self._start("perk_up")
        return True

    def play(self, name: str) -> bool:
        """Start a gesture. Refused while offline (emergency stop) or with motion off."""
        if name not in _GESTURES or not self._enabled or self._state == "offline":
            return False
        self._start(name)
        return True

    def stop_gesture(self) -> None:
        self._gesture = ""

    def set_look_target(self, x, y=None) -> None:
        """Gaze target in -1..1 (e.g. from the mouse cursor); None = no target."""
        if x is None:
            self._look = None
            return
        new = (_clamp(float(x), -1.0, 1.0), _clamp(float(y or 0.0), -1.0, 1.0))
        if self._look is None or abs(new[0] - self._look[0]) + abs(new[1] - self._look[1]) > 0.04:
            self._look_changed = self._t
        self._look = new

    def _start(self, name: str) -> None:
        self._gesture = name
        self._g_elapsed = 0.0

    # -- simulation ---------------------------------------------------------
    def step(self, dt: float) -> Pose:
        dt = _clamp(float(dt), 0.0, 0.1)
        self._t += dt
        t = self._t
        st = self._state
        target = _STATE_BASE[st]
        for key, value in target.items():
            self._base[key] = _approach(self._base[key], value, 6.0, dt)
        b = self._base

        pose = Pose(time=t)
        pose.smile = b["smile"]
        pose.brow_l, pose.brow_r = b["brow_l"], b["brow_r"]
        pose.glow = b["glow"]
        pose.fx_dots, pose.fx_waves, pose.fx_zzz = b["dots"], b["waves"], b["zzz"]
        pose.head_tilt = b["tilt"]
        pose.head_dy = b["lift"]
        pose.eye_open = b["eye"]
        pose.arm_l = pose.arm_r = b["rest_arm"]
        pose.antenna = b["droop"]
        pose.fore_l = pose.fore_r = 4.0

        if not self._enabled:
            # Calm static pose: no gestures, blinking, gaze or oscillation.
            pose.eq = tuple(self._eq_target(st, t, 0.0, calm=True))
            return _clamp_pose(pose)

        # State-aware asymmetric breathing, shared with the 3D behavior engine.
        self._breath_period = _approach(
            self._breath_period, self._breath_target_period, 0.45, dt
        )
        breath_phase = (t / self._breath_period + self._breath_phase) % 1.0
        breath = 2.0 * respiration_envelope(breath_phase) - 1.0
        if st == "speaking":
            breath *= 0.82
        calm = 0.6 if st == "offline" else 1.0
        pose.body_sy = 1.0 + 0.02 * calm * breath
        pose.body_sx = 1.0 - 0.008 * calm * breath
        pose.head_dy -= 0.8 * calm * breath
        sway = math.sin(math.tau * t / 5.3) * (1.2 if st in ("ready", "speaking") else 0.6)
        if st == "listening":
            sway += 2.0 * math.sin(math.tau * t / 2.1)
        pose.head_tilt += sway
        pose.arm_l += 1.5 * math.sin(math.tau * t / 4.1 + 1.0)
        pose.arm_r += 1.5 * math.sin(math.tau * t / 4.1)
        pulse = 0.5 + 0.5 * math.sin(math.tau * t / 3.8)
        pose.ring = pulse
        pose.glow = b["glow"] * (0.85 + 0.15 * pulse)

        # speech
        env = _speech_env(t) if b["talk"] > 0.02 else 0.0
        talk = b["talk"]
        pose.mouth_open = env * talk
        pose.brow_l += 0.25 * env * talk
        pose.brow_r += 0.25 * env * talk
        pose.head_dy += 0.9 * env * talk
        if talk > 0.02:
            hand_r = max(0.0, math.sin(math.tau * 0.37 * t)) ** 2
            hand_l = max(0.0, math.sin(math.tau * 0.29 * t + 1.2)) ** 2
            pose.arm_r += 18.0 * hand_r * talk
            pose.fore_r += 25.0 * hand_r * talk
            pose.arm_l += 14.0 * hand_l * talk
            pose.fore_l += 20.0 * hand_l * talk
        droop_k = 1.0 - _clamp(b["droop"] / 40.0, 0.0, 1.0)
        pose.antenna += (5.0 * math.sin(math.tau * t / 2.6) + 4.0 * env * talk) * droop_k

        # gaze
        gx, gy = self._update_gaze(dt)
        pose.eye_dx, pose.eye_dy = gx, gy
        pose.head_dx += gx * 1.5
        pose.head_dy += gy * 0.8
        pose.head_tilt += gx * 1.5

        # blink
        pose.eye_open *= self._update_blink(dt)

        # effects
        pose.fx_dots_phase = math.tau * 0.9 * t
        pose.fx_waves_phase = (t * 0.9) % 1.0
        pose.fx_zzz_phase = (t * 0.35) % 1.0
        pose.fx_sparkle_phase = t
        goal = self._eq_target(st, t, env, calm=False)
        self._eq = [_approach(c, g, 14.0, dt) for c, g in zip(self._eq, goal)]
        pose.eq = tuple(self._eq)

        # gestures (explicit, or occasionally on their own while idle)
        if self._gesture:
            self._g_elapsed += dt
            duration = _GESTURES[self._gesture][0]
            if self._g_elapsed >= duration:
                self._gesture = ""
        elif st == "ready":
            self._idle_in -= dt
            if self._idle_in <= 0.0:
                names = [n for n, _ in _IDLE_GESTURES]
                weights = [w for _, w in _IDLE_GESTURES]
                self._start(self._rng.choices(names, weights)[0])
                self._idle_in = self._rng.uniform(9.0, 22.0)
        if self._gesture:
            duration, fn, fade_in, fade_out, _label = _GESTURES[self._gesture]
            p = _clamp(self._g_elapsed / duration, 0.0, 1.0)
            fn(pose, p, _window(p, fade_in, fade_out), self._g_elapsed)
            pose.gesture = self._gesture
        return _clamp_pose(pose)

    def _next_breath_period(self) -> float:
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

    def _next_blink_interval(self) -> float:
        ranges = {
            "ready": (2.2, 5.6),
            "listening": (2.0, 4.1),
            "thinking": (1.8, 3.5),
            "speaking": (2.7, 5.0),
            "error": (1.8, 3.2),
            "offline": (2.2, 4.8),
        }
        low, high = ranges.get(self._state, (2.2, 5.6))
        return self._rng.uniform(low, high)

    def _fresh_look(self):
        if self._look is not None and (self._t - self._look_changed) < 6.0:
            return self._look
        return None

    def _update_gaze(self, dt: float):
        st, t = self._state, self._t
        if st == "thinking":
            tx, ty, rate = -0.55 + 0.35 * math.sin(math.tau * t / 3.1), -0.7, 4.0
        elif st == "error":
            tx, ty, rate = 0.0, 0.45, 5.0
        elif st == "offline":
            tx, ty, rate = 0.0, 0.3, 5.0
        else:
            amp = 0.5 if st == "speaking" else 0.6 if st == "listening" else 1.0
            look = self._fresh_look()
            if look is not None:
                tx, ty, rate = look[0] * 0.95, look[1] * 0.8, 9.0
            else:
                self._sacc_in -= dt
                if self._sacc_in <= 0.0:
                    self._sacc = [self._rng.uniform(-0.5, 0.5), self._rng.uniform(-0.3, 0.3)]
                    self._sacc_in = self._rng.uniform(1.4, 4.2)
                tx, ty, rate = self._sacc[0] * amp, self._sacc[1] * amp, 12.0
        self._gaze[0] = _approach(self._gaze[0], tx, rate, dt)
        self._gaze[1] = _approach(self._gaze[1], ty, rate, dt)
        return self._gaze[0], self._gaze[1]

    def _update_blink(self, dt: float) -> float:
        if self._state == "offline":
            self._blink_p = None
            return 1.0
        if self._blink_p is None:
            self._blink_in -= dt
            if self._blink_in <= 0.0:
                self._blink_p = 0.0
            return 1.0
        self._blink_p += dt / 0.16
        if self._blink_p >= 1.0:
            self._blink_p = None
            self._blink_in = 0.1 if self._rng.random() < 0.18 else self._next_blink_interval()
            return 1.0
        return 1.0 - math.sin(math.pi * self._blink_p)

    @staticmethod
    def _eq_target(state: str, t: float, env: float, calm: bool):
        out = []
        for k in range(5):
            if calm or state == "ready":
                v = 0.14 + (0.0 if calm else 0.04 * math.sin(math.tau * 0.5 * t + k))
            elif state == "speaking":
                v = 0.15 + 0.85 * _clamp(env * (0.5 + 0.5 * abs(math.sin(math.tau * (2.3 + 0.55 * k) * t + 1.1 * k))), 0.0, 1.0)
            elif state == "listening":
                v = 0.2 + 0.3 * (0.5 + 0.5 * math.sin(math.tau * 0.9 * t + k * 0.8))
            elif state == "thinking":
                v = 0.15 + 0.5 * max(0.0, math.sin(math.tau * (1.1 * t - k * 0.18))) ** 2
            elif state == "error":
                v = 0.1 + 0.08 * abs(math.sin(math.tau * 5.0 * t + k * 2.1))
            else:
                v = 0.04
            out.append(v)
        return out


# ---------------------------------------------------------------------------
# painting (canvas of 120 x 140 units, scaled to the widget)
# ---------------------------------------------------------------------------
CANVAS_W, CANVAS_H = 120.0, 140.0
_ARM_UPPER, _ARM_FORE = 15.0, 13.0


def _rgba(color: QColor, alpha: float) -> QColor:
    return QColor(color.red(), color.green(), color.blue(), int(_clamp(alpha, 0.0, 255.0)))


def _pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _line_path(points) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(points[0][0], points[0][1])
    for x, y in points[1:]:
        path.lineTo(x, y)
    return path


def _arc_points(cx, cy, rx, ry, a0, a1, steps=10):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]


def _stroke(painter: QPainter, path: QPainterPath, pen: QPen) -> None:
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)


def _draw_arm(painter, shoulder, upper_deg, fore_deg, side, color):
    sx, sy = shoulder
    a1 = math.radians(upper_deg)
    a2 = math.radians(upper_deg + fore_deg)
    ex, ey = sx + side * math.sin(a1) * _ARM_UPPER, sy + math.cos(a1) * _ARM_UPPER
    hx, hy = ex + side * math.sin(a2) * _ARM_FORE, ey + math.cos(a2) * _ARM_FORE
    limb = _line_path([(sx, sy), (ex, ey), (hx, hy)])
    _stroke(painter, limb, _pen(QColor("#39758b"), 7.0))
    _stroke(painter, limb, _pen(QColor("#1a4558"), 4.6))
    painter.setPen(_pen(_rgba(color, 230), 1.2))
    painter.setBrush(QColor("#2b5a72"))
    painter.drawEllipse(QPointF(ex, ey), 2.8, 2.8)
    painter.drawEllipse(QPointF(hx, hy), 4.2, 4.2)


def _draw_star(painter, cx, cy, r, color, alpha):
    path = QPainterPath()
    for i in range(8):
        radius = r if i % 2 == 0 else r * 0.35
        ang = math.radians(-90 + i * 45)
        x, y = cx + radius * math.cos(ang), cy + radius * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_rgba(color, alpha))
    painter.drawPath(path)


def paint_pose(painter: QPainter, pose: Pose, color: QColor, width: float, height: float, effects_level: int = 2) -> None:
    """Draw one frame of the avatar. ``painter`` must already be active."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scale = min(width / CANVAS_W, height / CANVAS_H)
    painter.save()
    painter.translate((width - CANVAS_W * scale) / 2.0, (height - CANVAS_H * scale) / 2.0)
    painter.scale(scale, scale)
    cx = 60.0
    effects = max(0, min(2, int(effects_level)))
    effect_strength = (0.0, 0.55, 1.0)[effects]
    glow = pose.glow * effect_strength

    # halo and ring
    if effects > 0:
        halo = QRadialGradient(QPointF(cx, 62.0), 58.0)
        halo.setColorAt(0.0, _rgba(color, (30 + 60 * glow) * effect_strength))
        halo.setColorAt(1.0, _rgba(color, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(halo))
        painter.drawEllipse(QPointF(cx, 62.0), 56.0, 52.0)
    painter.setPen(QPen(_rgba(color, 90 + 65 * pose.ring * effect_strength), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(cx, 62.0), 49.0, 45.0)

    # body (breathes; arms and chest equalizer move with it)
    painter.save()
    painter.translate(0.0, pose.body_dy)
    painter.translate(cx, 130.0)
    painter.scale(pose.body_sx, pose.body_sy)
    painter.translate(-cx, -130.0)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#2b5265"))
    painter.drawRoundedRect(QRectF(cx - 6.5, 80.0, 13.0, 16.0), 5.0, 5.0)
    body = QPainterPath()
    body.moveTo(22.0, 130.0)
    body.quadTo(26.0, 96.0, cx, 92.0)
    body.quadTo(94.0, 96.0, 98.0, 130.0)
    body.quadTo(cx, 138.0, 22.0, 130.0)
    painter.setPen(QPen(QColor("#39758b"), 1.4))
    painter.setBrush(QColor("#102a3a"))
    painter.drawPath(body)
    bar_w, gap, base = 3.2, 2.6, 123.0
    x0 = cx - (5 * bar_w + 4 * gap) / 2.0
    painter.setPen(Qt.PenStyle.NoPen)
    for i, value in enumerate(pose.eq):
        h = 2.5 + 11.5 * value
        painter.setBrush(_rgba(color, 120 + 120 * value))
        painter.drawRoundedRect(QRectF(x0 + i * (bar_w + gap), base - h, bar_w, h), 1.4, 1.4)
    _draw_arm(painter, (cx - 24.0, 102.0), pose.arm_l, pose.fore_l, -1, color)
    _draw_arm(painter, (cx + 24.0, 102.0), pose.arm_r, pose.fore_r, 1, color)
    painter.restore()

    # head: tilts around the neck, follows the gaze, hops with jumps
    painter.save()
    painter.translate(pose.head_dx, pose.head_dy)
    painter.translate(cx, 86.0)
    painter.rotate(pose.head_tilt)
    painter.translate(0.0, -28.0)

    tip_a = math.radians(pose.antenna)
    tip = (17.0 * math.sin(tip_a), -26.0 - 17.0 * math.cos(tip_a))
    _stroke(painter, _line_path([(0.0, -25.0), tip]), _pen(_rgba(color, 200), 1.8))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_rgba(color, 55 * glow + 20))
    painter.drawEllipse(QPointF(tip[0], tip[1]), 6.0 + 1.5 * pose.ring, 6.0 + 1.5 * pose.ring)
    painter.setBrush(color)
    painter.drawEllipse(QPointF(tip[0], tip[1]), 3.0, 3.0)

    ear_alpha = 110 + 120 * min(1.0, pose.fx_waves)
    for side in (-1, 1):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(color, ear_alpha))
        painter.drawRoundedRect(QRectF(side * 32.5 - 2.5, -9.0, 5.0, 18.0), 2.5, 2.5)

    painter.setPen(QPen(_rgba(color, 210), 1.8))
    painter.setBrush(QColor("#0d2433"))
    painter.drawRoundedRect(QRectF(-31.0, -26.0, 62.0, 52.0), 20.0, 20.0)
    painter.setPen(QPen(_rgba(color, 90), 1.0))
    painter.setBrush(QColor("#071722"))
    painter.drawRoundedRect(QRectF(-24.0, -20.0, 48.0, 36.0), 13.0, 13.0)

    # brows
    for side, brow in ((-1, pose.brow_l), (1, pose.brow_r)):
        if abs(brow) < 0.12:
            continue
        if brow >= 0:
            inner_y = outer_y = -14.0 - 2.2 * brow
        else:
            inner_y, outer_y = -14.0 + 3.0 * brow, -14.0 - 1.2 * brow
        _stroke(painter, _line_path([(side * 17.0, outer_y), (side * 7.0, inner_y)]),
                _pen(_rgba(color, 120 + 90 * min(1.0, abs(brow))), 1.7))

    # eyes
    eye_color = _rgba(color, 245)
    for side in (-1, 1):
        ex = side * 12.0 + pose.eye_dx * 3.0
        ey = -4.0 + pose.eye_dy * 2.2
        if pose.eye_happy > 0.5:
            _stroke(painter, _arc_path_up(ex, ey), _pen(eye_color, 2.4))
            continue
        width = 8.5 * (1.0 + (pose.eye_open - 1.0) * 0.5 if pose.eye_open > 1.0 else 1.0)
        height = max(1.8, 9.0 * pose.eye_open)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(color, 40))
        painter.drawRoundedRect(QRectF(ex - width / 2 - 2.0, ey - height / 2 - 2.0, width + 4.0, height + 4.0), 5.0, 5.0)
        painter.setBrush(eye_color)
        painter.drawRoundedRect(QRectF(ex - width / 2, ey - height / 2, width, height), 4.0, 4.0)

    # mouth
    mouth_y = 10.0
    if pose.mouth_open > 0.06:
        painter.setPen(_pen(eye_color, 1.6))
        painter.setBrush(_rgba(color, 70))
        painter.drawEllipse(QPointF(0.0, mouth_y), 4.5 + 1.5 * pose.mouth_open, 1.2 + 5.0 * pose.mouth_open)
    else:
        mouth = QPainterPath()
        asym = 2.6 * pose.mouth_asymmetry
        mouth.moveTo(-7.0, mouth_y + asym)
        mouth.cubicTo(-3.8, mouth_y + 8.5 * pose.smile + asym,
                      3.8, mouth_y + 8.5 * pose.smile - asym,
                      7.0, mouth_y - asym)
        _stroke(painter, mouth, _pen(eye_color, 1.8))

    # head effects: listening waves and thinking dots; low power can suppress them.
    if effects > 0 and pose.fx_waves > 0.02:
        for side in (-1, 1):
            for i in range(2):
                frac = (pose.fx_waves_phase + i * 0.5) % 1.0
                r = 6.0 + frac * 12.0
                pts = _arc_points(0.0, 0.0, r, r, -55.0, 55.0)
                pts = [(side * 33.0 + side * x, y) for x, y in pts]
                _stroke(painter, _line_path(pts), _pen(_rgba(color, 200 * (1.0 - frac) * pose.fx_waves * effect_strength), 1.6))
    if effects > 0 and pose.fx_dots > 0.02:
        painter.setPen(Qt.PenStyle.NoPen)
        for k in range(3):
            ang = pose.fx_dots_phase + k * math.tau / 3.0
            depth = (math.sin(ang) + 1.0) / 2.0
            painter.setBrush(_rgba(color, (90 + 150 * depth) * pose.fx_dots * effect_strength))
            r = 1.8 + 1.4 * depth
            painter.drawEllipse(QPointF(20.0 * math.cos(ang), -38.0 + 5.0 * math.sin(ang)), r, r)
    painter.restore()

    # screen-space effects
    if effects > 0 and pose.fx_zzz > 0.02:
        for i in range(3):
            frac = (pose.fx_zzz_phase + i / 3.0) % 1.0
            size = 4.0 + 3.0 * frac
            zx, zy = 82.0 + 12.0 * frac, 44.0 - 28.0 * frac
            _stroke(painter, _line_path([(zx, zy), (zx + size, zy), (zx, zy + size), (zx + size, zy + size)]),
                    _pen(_rgba(color, 220 * (1.0 - frac) * pose.fx_zzz * effect_strength), 1.3))
    if effects > 0 and pose.fx_sparkle > 0.02:
        spots = ((14.0, 40.0), (106.0, 36.0), (22.0, 96.0), (100.0, 92.0), (34.0, 20.0), (88.0, 18.0))
        for i, (sx, sy) in enumerate(spots):
            twinkle = 0.5 + 0.5 * math.sin(pose.fx_sparkle_phase * 7.0 + i * 1.7)
            _draw_star(painter, sx, sy, 2.5 + 2.5 * twinkle, color, 230 * twinkle * pose.fx_sparkle * effect_strength)
    painter.restore()


def _arc_path_up(ex: float, ey: float) -> QPainterPath:
    """The '^' shaped happy eye."""
    path = QPainterPath()
    path.moveTo(ex - 4.5, ey + 2.0)
    path.quadTo(ex, ey - 6.5, ex + 4.5, ey + 2.0)
    return path


# ---------------------------------------------------------------------------
# the widget
# ---------------------------------------------------------------------------
class VisualAvatar(QWidget):
    """Lightweight Qt fallback avatar and renderer-independent behavior source."""

    modelImportRequested = Signal()
    savedModelRequested = Signal()
    simpleAvatarRequested = Signal()
    talkingHeadModelRequested = Signal()

    VALID_STATES = {"ready", "listening", "thinking", "speaking", "error", "offline"}
    STATE_TEXT = {
        "ready": "جاهز لمساعدتك",
        "listening": "بسمعك...",
        "thinking": "بفكر...",
        "speaking": "بتكلم معاك...",
        "error": "فيه مشكلة",
        "offline": "متوقف مؤقتًا",
    }
    STATE_COLORS = {
        "ready": QColor("#28c7e8"),
        "listening": QColor("#48e0b0"),
        "thinking": QColor("#a78bfa"),
        "speaking": QColor("#38bdf8"),
        "error": QColor("#fb7185"),
        "offline": QColor("#718096"),
    }
    GESTURES = GESTURES

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "ready"
        self._motion = AvatarMotion()
        self._behavior = LunaAvatarBehaviorEngine()
        self._behavior_frame = self._behavior.step(0.0)
        self.last_motion_decision = None
        self.last_motion_decision_sequence = 0
        self._pose = Pose()
        self._follow_cursor = True
        self._manual_attention = False
        self._external_rendering = False
        self._has_saved_3d_model = False
        self._last_tick = time.monotonic()
        self._frame_interval_ms = 33
        self._behavior_tick_ms = 33
        self._behavior_elapsed = 0.0
        self._effects_level = 2
        self._last_click = 0.0
        self._last_speech_emphasis_gesture_at = -10.0
        self._greeted = False
        self._rng = random.Random()
        self.setObjectName("lunaVisualAvatar")
        self.setAccessibleName("شخصية LUNA المرئية")
        self.setAccessibleDescription(self.STATE_TEXT[self._state])
        self.setFixedSize(120, 140)
        self.setToolTip("شخصية LUNA المرئية — اضغط عليها عشان تتحرك، أو كليك يمين للقائمة")
        self._timer = QTimer(self)
        self._timer.setInterval(self._frame_interval_ms)
        self._timer.timeout.connect(self._animate)
        self._timer.start()

    # -- state ------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        state = str(state or "ready").strip().lower()
        if state not in self.VALID_STATES:
            state = "ready"
        if state == self._state:
            return
        self._state = state
        self._motion.set_state(state)
        self._behavior.set_state(state)
        self._behavior_frame = self._behavior.step(0.0)
        self.setAccessibleDescription(self.STATE_TEXT[state])
        self.update()

    # -- motion controls --------------------------------------------------
    def play_gesture(self, name: str) -> bool:
        """Let the shared behavior controller approve before either renderer animates."""
        behavior_started = self._behavior.set_gesture(name)
        if not behavior_started:
            return False
        # The Qt painter only implements a subset; 3D still receives the complete frame.
        self._motion.play(name)
        self.update()
        return True

    @property
    def motion_enabled(self) -> bool:
        return self._motion.enabled

    def set_motion_enabled(self, enabled: bool) -> None:
        """Turn all movement off (calm static pose) or on; useful for reduced motion."""
        self._motion.set_enabled(bool(enabled))
        self._behavior.set_enabled(bool(enabled))
        # Publish the enable/disable state immediately to the active 3D renderer.
        self._behavior_frame = self._behavior.step(0.0)
        self._timer.setInterval(self._frame_interval_ms if enabled else 250)
        self.update()

    def set_performance_budget(
        self,
        frame_interval_ms: int,
        behavior_tick_ms: int,
        *,
        effects_level: int = 2,
        idle_motion: str = "full",
        viseme_smoothing_ms: int = 45,
    ) -> None:
        """Apply bounded frame, ambient-motion, visual-effect and facial-response budgets."""
        self._frame_interval_ms = max(16, min(100, int(frame_interval_ms)))
        self._behavior_tick_ms = max(16, min(100, int(behavior_tick_ms)))
        self._effects_level = max(0, min(2, int(effects_level)))
        self._behavior.set_performance_budget(
            idle_motion=idle_motion,
            viseme_smoothing_ms=viseme_smoothing_ms,
        )
        self._behavior_elapsed = 0.0
        if self._motion.enabled:
            self._timer.setInterval(self._frame_interval_ms)

    @property
    def follow_cursor(self) -> bool:
        return self._follow_cursor

    def set_follow_cursor(self, follow: bool) -> None:
        self._follow_cursor = bool(follow)
        if not self._follow_cursor and not self._manual_attention:
            self._motion.set_look_target(None)

    def set_saved_model_available(self, available: bool) -> None:
        self._has_saved_3d_model = bool(available)

    def set_external_rendering(self, enabled: bool) -> None:
        """Keep the shared behavior simulation alive while a 3D view is visible."""
        self._external_rendering = bool(enabled)
        if self._external_rendering:
            self.set_follow_cursor(False)
        else:
            self.set_follow_cursor(True)
        self._last_tick = time.monotonic()

    def set_external_renderer_active(self, enabled: bool) -> None:
        """Compatibility alias used by the TalkingHead host."""
        self.set_external_rendering(enabled)

    def set_emotion(self, emotion: str, intensity: float = 0.55, confidence: float = 1.0,
                    duration: float = 3.5) -> bool:
        """Apply a contextual expression cue without diagnosing the user."""
        changed = self._behavior.set_emotion(emotion, intensity, confidence, duration)
        if changed:
            self.update()
        return changed

    def _apply_motion_decision(self, speaker: str, text: str, data: dict):
        # Only translate VEIO's local emotion result. The vendored MotionEngine
        # Director owns expression validation, confidence thresholds, gesture
        # scheduling, per-channel cooldowns and relaxation for the 3D renderer.
        next_sequence = self.last_motion_decision_sequence + 1
        decision = build_motionengine_answers(
            speaker,
            data.get("emotion", "neutral"),
            data.get("confidence", 0.0),
            text,
            variation=next_sequence,
        )
        self.last_motion_decision = decision
        self.last_motion_decision_sequence = next_sequence

        # Keep the existing lightweight Qt renderer as a functional fallback.
        # MotionEngine's answer names are translated to Qt's supported vocabulary;
        # the 3D page continues to receive the original decision unchanged.
        fallback = build_qt_fallback_cues(decision)
        if fallback["emotion"]:
            expression_name = str(decision.get("answers", {}).get("expression", {}).get("choice", ""))
            expression_duration = 1.15 if expression_name.startswith("one_brow_") else 3.4
            self.set_emotion(
                fallback["emotion"],
                intensity=0.48,
                confidence=fallback["confidence"],
                duration=expression_duration,
            )
        for channel in ("head", "hands"):
            gesture = fallback[channel]
            if gesture:
                self.play_gesture(gesture)
        return self.last_motion_decision

    def observe_user_text(self, text: str):
        """Create a speaker-aware listening reaction using VEIO's local analyzer."""
        try:
            from loky_emotional_intelligence import analyze_emotion
            result = analyze_emotion(str(text or ""))
            return self._apply_motion_decision("user", str(text or ""), result.to_dict())
        except Exception:
            # Avatar cues are presentation-only and must never break message sending.
            return None

    def observe_avatar_text(self, text: str):
        """Drive LUNA's own face/gesture from her generated reply, not the user's mood."""
        try:
            from loky_emotional_intelligence import analyze_emotion
            result = analyze_emotion(str(text or ""))
            data = result.to_dict()
            decision = self._apply_motion_decision("avatar", str(text or ""), data)
            from luna_emotion_prosody import apply_emotion_prosody
            apply_emotion_prosody(self._behavior, data.get("emotion"), data.get("confidence", 0.0))
            return decision
        except Exception:
            return None

    def react(self, name: str, intensity: float = 1.0) -> bool:
        started = self._behavior.trigger_reaction(name, intensity)
        if started:
            self.update()
        return started

    def apply_presentation_cue(self, cue: dict) -> dict:
        """Apply a structured persona cue through the existing LUNA controllers."""
        normalized = normalize_avatar_presentation(cue)
        if not normalized:
            return {"ok": False, "reason": "no_valid_presentation_cue"}
        self._behavior.set_presentation_context(normalized)
        effects = resolve_avatar_presentation_effects(normalized)
        intensity = float(effects.get("intensity", 0.48))
        duration = float(effects.get("duration", 2.8))
        confidence = max(0.30, min(1.0, intensity))
        emotion = str(effects.get("emotion") or "neutral")
        emotion_applied = self._behavior.set_emotion(
            emotion, intensity=intensity, confidence=confidence, duration=duration
        ) if effects.get("emotion") else False
        reaction = str(effects.get("reaction") or "")
        reaction_applied = self._behavior.trigger_reaction(reaction, intensity) if reaction else False
        gesture = str(effects.get("gesture") or "")
        gesture_applied = self._behavior.set_gesture(gesture, intensity) if gesture else False
        if gesture_applied:
            # Qt is only a fallback renderer; the 3D renderer consumes the same
            # normalized behavior frame and the MotionEngine decision below.
            self._motion.play(gesture)

        next_sequence = self.last_motion_decision_sequence + 1
        decision = build_motionengine_answers(
            "avatar", emotion, confidence, text="", variation=next_sequence
        )
        gesture_channel = effects.get("gesture_channel")
        if gesture_applied and gesture_channel in {"head", "hands"}:
            decision["answers"][gesture_channel] = {
                "choice": gesture,
                "confidence": confidence,
            }
        self.last_motion_decision = decision
        self.last_motion_decision_sequence = next_sequence
        self._behavior_frame = self._behavior.step(0.0)
        self.update()
        return {
            "ok": True,
            "emotion_applied": emotion_applied,
            "reaction_applied": reaction_applied,
            "gesture_applied": gesture_applied,
            "gesture": gesture if gesture_applied else "",
            "decision_sequence": next_sequence,
        }

    def set_presentation_context(self, cue: dict) -> dict:
        """Update metadata without asking the renderer to perform a reaction."""
        result = self._behavior.set_presentation_context(cue)
        self._behavior_frame = self._behavior.step(0.0)
        self.update()
        return result

    def set_verified_task_state(
        self,
        task_state: str,
        *,
        source: str,
        event_id: str,
        approval_state: str | None = None,
    ) -> bool:
        """Accept task-state presentation only from a trusted VEIO runtime source."""
        previous_state = self._behavior.presentation_context.get("task_state", "idle")
        changed = self._behavior.set_verified_task_state(
            task_state,
            source=source,
            event_id=event_id,
            approval_state=approval_state,
        )
        if not changed:
            return False
        current_state = self._behavior.presentation_context.get("task_state", "idle")
        if current_state != previous_state:
            state_cues = {
                "working": {
                    "emotion": "focused", "gesture_intent": "working",
                    "social_tone": "serious", "duration_hint": "short",
                },
                "needs_approval": {
                    "emotion": "uncertain", "gesture_intent": "thinking",
                    "social_tone": "calm", "duration_hint": "short",
                },
                "completed": {
                    "emotion": "happy", "gesture_intent": "success",
                    "social_tone": "bright", "duration_hint": "medium",
                },
                "failed": {
                    "emotion": "concerned", "gesture_intent": "apologize",
                    "social_tone": "soft", "duration_hint": "short",
                },
                "blocked": {
                    "emotion": "concerned", "gesture_intent": "apologize",
                    "social_tone": "soft", "duration_hint": "short",
                },
                "expired": {
                    "emotion": "uncertain", "gesture_intent": "thinking",
                    "social_tone": "calm", "duration_hint": "short",
                },
            }
            cue = state_cues.get(current_state)
            if cue:
                self.apply_presentation_cue(cue)
        self._behavior_frame = self._behavior.step(0.0)
        self.update()
        return True

    def set_attention_target(self, x, y=0.0) -> None:
        self._manual_attention = x is not None
        self._behavior.set_attention_target(x, y)
        if x is not None:
            self._motion.set_look_target(x, y)
        else:
            self._motion.set_look_target(None)
        self.update()

    def set_viseme(self, name: str | None, weight: float = 0.0) -> None:
        self._behavior.set_viseme(name, weight)

    def set_audio_level(self, level: float) -> None:
        self._behavior.set_audio_level(level)

    def set_speech_prosody(
        self, pace: float = 1.0, energy: float = 0.0, emphasis: float = 0.0, pause: float = 0.0
    ) -> None:
        self._behavior.set_speech_prosody(pace, energy, emphasis, pause)

    @property
    def behavior_frame(self) -> dict:
        """Latest renderer-neutral facial/body frame for a future 3D renderer."""
        return self._behavior_frame.to_dict()

    @staticmethod
    def _apply_behavior_frame(pose: Pose, frame: AvatarFrame) -> None:
        """Apply new facial cues to the legacy renderer without double-driving motion.

        AvatarMotion remains the sole 2D controller for gaze, blinking, breathing
        and head sway. The renderer-neutral frame retains those channels for 3D.
        """
        face = frame.arkit_blendshapes
        smile_l = face.get("mouthSmileLeft", 0.0)
        smile_r = face.get("mouthSmileRight", 0.0)
        frown_l = face.get("mouthFrownLeft", 0.0)
        frown_r = face.get("mouthFrownRight", 0.0)
        smile = 0.5 * (smile_l + smile_r)
        frown = 0.5 * (frown_l + frown_r)
        brow_up = face.get("browInnerUp", 0.0)
        pose.smile = _clamp(pose.smile + 0.72 * smile - 0.78 * frown, -1.0, 1.0)
        pose.mouth_asymmetry = _clamp(
            pose.mouth_asymmetry + 0.74 * ((smile_l - smile_r) - (frown_l - frown_r)),
            -1.0, 1.0,
        )
        pose.brow_l = _clamp(pose.brow_l + 0.48 * brow_up + 0.22 * face.get("browOuterUpLeft", 0.0)
                             - 0.48 * face.get("browDownLeft", 0.0), -1.0, 1.0)
        pose.brow_r = _clamp(pose.brow_r + 0.48 * brow_up + 0.22 * face.get("browOuterUpRight", 0.0)
                             - 0.48 * face.get("browDownRight", 0.0), -1.0, 1.0)
        eye_squint = 0.5 * (face.get("eyeSquintLeft", 0.0) + face.get("eyeSquintRight", 0.0))
        eye_wide = 0.5 * (face.get("eyeWideLeft", 0.0) + face.get("eyeWideRight", 0.0))
        # Emotional eyelid shaping is separate from the old renderer's blink cycle.
        pose.eye_open = _clamp(pose.eye_open * (1.0 - 0.30 * eye_squint + 0.24 * eye_wide), 0.0, 1.3)

        body = frame.body_motion
        speech_energy = _clamp(body.get("speech_energy", 0.0))
        speech_emphasis = _clamp(body.get("speech_emphasis", 0.0))
        speech_pace = _clamp(body.get("speech_pace", 1.0), 0.65, 1.5)
        speech_pause = _clamp(body.get("speech_pause", 0.0))
        pulse = 0.5 + 0.5 * math.sin(frame.time * 2.6 * speech_pace)
        if frame.state == "speaking":
            level = 0.10 + 0.62 * speech_energy * (0.45 + 0.55 * pulse)
            level *= 1.0 - 0.34 * speech_pause
            pose.eq = tuple(_clamp(level * (0.76 + 0.08 * index)) for index in range(5))
            arm_drive = speech_energy * (1.0 - 0.72 * speech_pause)
            pose.arm_l += 0.35 * arm_drive
            pose.arm_r += 0.35 * arm_drive
            pose.head_tilt += 0.7 * speech_emphasis * math.sin(frame.time * 1.8)
            pose.glow = max(pose.glow, 0.38 + 0.28 * speech_energy)
        else:
            pose.eq = tuple(0.15 for _ in range(5))

        if frame.state == "speaking":
            # Override the legacy pseudo-speech oscillator with the current
            # phoneme/viseme, so lips can close for P/B/M and rest between words.
            viseme_opening = {
                "PP": 0.0, "FF": 0.08, "TH": 0.16, "DD": 0.15, "KK": 0.27,
                "CH": 0.20, "SS": 0.10, "NN": 0.08, "RR": 0.28, "AA": 0.72,
                "E": 0.29, "I": 0.18, "O": 0.53, "U": 0.31,
            }
            mouth = max(0.58 * face.get("jawOpen", 0.0),
                        *(value * weight for name, weight in frame.oculus_visemes.items()
                          for value in [viseme_opening.get(name, 0.0)]))
            if not frame.oculus_visemes:
                mouth = max(mouth, 0.58 * frame.vrm_expressions.get("aa", 0.0))
            pose.mouth_open = _clamp(mouth, 0.0, 1.0)
        elif face.get("jawOpen", 0.0) > 0.0:
            pose.mouth_open = max(pose.mouth_open, 0.58 * face.get("jawOpen", 0.0))

    # -- frame loop -------------------------------------------------------
    def _drive_qt_speech_emphasis(self, frame: AvatarFrame) -> bool:
        """Use existing Qt gesture clips on provider-timed speech emphasis peaks."""
        if frame.state != "speaking" or not self._motion.enabled:
            return False
        body = frame.body_motion
        energy = _clamp(body.get("speech_energy", 0.0))
        emphasis = _clamp(body.get("speech_emphasis", 0.0))
        pause = _clamp(body.get("speech_pause", 0.0))
        pace = _clamp(body.get("speech_pace", 1.0), 0.65, 1.5)
        if emphasis < 0.72 or energy < 0.48 or pause >= 0.45:
            return False
        cooldown = 2.35 / max(0.8, min(1.3, pace))
        if frame.time - self._last_speech_emphasis_gesture_at < cooldown:
            return False
        # Energy selects amplitude; this uses existing gesture definitions only.
        gesture = "soft_emphasis" if energy >= 0.62 else "nod"
        if not self.play_gesture(gesture):
            return False
        self._last_speech_emphasis_gesture_at = frame.time
        return True

    def _cursor_target(self):
        try:
            local = self.mapFromGlobal(QCursor.pos())
        except Exception:
            return None
        dx = (local.x() - self.width() / 2.0) / 260.0
        dy = (local.y() - self.height() * 0.42) / 200.0
        return _clamp(dx, -1.0, 1.0), _clamp(dy, -1.0, 1.0)

    def _animate(self) -> None:
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        if not self.isVisible() and not self._external_rendering:
            return
        if self.isVisible() and self._follow_cursor and self._motion.enabled and not self._manual_attention:
            target = self._cursor_target()
            if target is not None:
                self._motion.set_look_target(target[0], target[1])
        self._pose = self._motion.step(dt)
        self._behavior_elapsed += max(0.0, dt)
        if self._behavior_elapsed * 1000.0 >= self._behavior_tick_ms:
            behavior_dt = min(0.1, self._behavior_elapsed)
            self._behavior_elapsed = 0.0
            self._behavior_frame = self._behavior.step(behavior_dt)
        # The 3D MotionEngine path has its own timed prosody director. Only the
        # lightweight Qt fallback needs this bridge into its existing gestures.
        if not self._external_rendering:
            self._drive_qt_speech_emphasis(self._behavior_frame)
        self._apply_behavior_frame(self._pose, self._behavior_frame)
        if self.isVisible():
            self.update()

    def showEvent(self, event):  # noqa: N802 - Qt override
        self._last_tick = time.monotonic()
        if not self._greeted:
            self._greeted = True
            self.react("greeting", 0.55)
            QTimer.singleShot(1200, lambda: self.play_gesture("wave"))
        super().showEvent(event)

    # -- interaction ------------------------------------------------------
    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            now = time.monotonic()
            if now - self._last_click > 0.7:
                self._last_click = now
                self.play_gesture(self._rng.choice(_CLICK_GESTURES))
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.play_gesture("dance")
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802 - Qt override
        menu = QMenu(self)
        for name in GESTURES:
            action = menu.addAction(GESTURE_LABELS[name])
            action.triggered.connect(lambda checked=False, g=name: self.play_gesture(g))
        menu.addSeparator()
        motion = menu.addAction("تفعيل حركة الأفاتار")
        motion.setCheckable(True)
        motion.setChecked(self.motion_enabled)
        motion.toggled.connect(self.set_motion_enabled)
        follow = menu.addAction("العينين تتابع المؤشر")
        follow.setCheckable(True)
        follow.setChecked(self._follow_cursor)
        follow.toggled.connect(self.set_follow_cursor)
        menu.addSeparator()
        load_model = menu.addAction("تحميل / تغيير شخصية LUNA ثلاثية الأبعاد…")
        load_model.triggered.connect(self.modelImportRequested.emit)
        saved_model = menu.addAction("عرض آخر شخصية LUNA محفوظة")
        saved_model.setEnabled(self._has_saved_3d_model)
        saved_model.triggered.connect(self.savedModelRequested.emit)
        talking_head = menu.addAction("استخدام شخصية LUNA البشرية الافتراضية (GLB)")
        talking_head.triggered.connect(self.talkingHeadModelRequested.emit)
        simple_model = menu.addAction("العودة للأفاتار الخفيف")
        simple_model.triggered.connect(self.simpleAvatarRequested.emit)
        menu.exec(event.globalPos())

    # -- painting ---------------------------------------------------------
    def paintEvent(self, event):  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        paint_pose(
            painter, self._pose, self.STATE_COLORS[self._state],
            float(self.width()), float(self.height()), effects_level=self._effects_level
        )
        painter.end()
