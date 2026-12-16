"""Translate VEIO emotion results into MotionEngine and Qt fallback cues.

The facial compositor, action-unit catalogue, body channels, gesture scheduler,
confidence thresholds and cooldowns remain in the vendored MotionEngine engine.
This module only adapts VEIO's local emotion result and bridges legacy Qt names.
"""
from __future__ import annotations

import math
import re
import unicodedata


_USER_MAP = {
    "happy": ("happy", "nod_small", "none"),
    "excited": ("excited", "none", "celebrate"),
    "sad": ("tender", "tilt", "none"),
    "anxious": ("tender", "tilt", "none"),
    "angry": ("tender", "tilt", "none"),
    "tired": ("sleepy", "none", "none"),
    "curious": ("curious", "tilt", "none"),
    "focused": ("pensive", "none", "none"),
}

_AVATAR_MAP = {
    "happy": ("happy", "nod", "none"),
    "excited": ("excited", "none", "celebrate"),
    "sad": ("wistful", "tilt", "none"),
    "anxious": ("tender", "tilt", "none"),
    "angry": ("angry", "shake", "none"),
    "surprised": ("surprised", "nod_small", "none"),
    "shy": ("embarrassed", "tilt", "none"),
    "tired": ("sleepy", "none", "none"),
    "curious": ("curious", "tilt", "none"),
    "focused": ("pensive", "none", "none"),
    "neutral": ("neutral", "none", "none"),
    "relaxed": ("relaxed", "none", "none"),
    "tender": ("tender", "tilt", "none"),
    "concerned": ("concerned", "tilt", "none"),
    "pensive": ("pensive", "none", "none"),
    "sleepy": ("sleepy", "none", "none"),
    "embarrassed": ("embarrassed", "tilt", "none"),
    "uncertain": ("uncertain", "tilt", "none"),
    "skeptical_smile": ("skeptical_smile", "tilt", "none"),
    "amused": ("happy", "nod_small", "none"),
    "proud": ("proud", "nod_small", "none"),
}


def _normalize(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    value = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", value)
    value = value.translate(str.maketrans({
        "أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ؤ": "و", "ئ": "ي"
    }))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", value)).strip()


def _choice(name: str, confidence: float) -> dict:
    return {"choice": name or "none", "confidence": max(0.0, min(1.0, float(confidence)))}


def _contains_any(normalized: str, candidates: tuple[str, ...]) -> bool:
    """Match single words as tokens and multi-word phrases without partial-word hits."""
    tokens = set(normalized.split())
    return any(
        candidate in normalized if " " in candidate else candidate in tokens
        for candidate in candidates
    )


def build_motionengine_answers(
    speaker: str,
    emotion: str,
    confidence: float,
    text: str = "",
    variation: int = 0,
) -> dict:
    """Return the exact answer shape expected by MotionEngine Director.apply().

    No gesture engine, face compositor, timers or cooldowns are reimplemented
    here. MotionEngine owns those responsibilities.
    """
    speaker = str(speaker or "").strip().lower()
    if speaker not in {"user", "avatar"}:
        raise ValueError("speaker must be 'user' or 'avatar'")

    confidence = max(0.0, min(1.0, float(confidence)))
    normalized = _normalize(text)
    expression, head, hands = "none", "none", "none"

    if _contains_any(normalized, ("صباح الخير", "مساء الخير", "اهلا", "مرحبا", "ازيك", "hello", "hi there")):
        expression, head, hands = "happy", "nod_small", "wave"
        confidence = max(confidence, 0.72)
    elif _contains_any(normalized, ("شكرا", "متشكر", "thank you", "thanks")):
        expression, head = "happy", "nod_small"
        confidence = max(confidence, 0.70)
    elif _contains_any(normalized, ("اسف", "اعتذر", "معلش", "sorry", "i apologize")):
        expression, head = "tender", "tilt"
        confidence = max(confidence, 0.74)
    elif _contains_any(normalized, ("مبروك", "تهانينا", "congratulations", "well done")):
        expression, hands = "excited", "celebrate"
        confidence = max(confidence, 0.76)
    elif speaker == "avatar" and _contains_any(normalized, ("كسفتيني", "بتكسفني", "احرجتيني", "مكسوف", "محرجة", "shy", "embarrassed", "you flatter me")):
        expression, head = "embarrassed", "tilt"
        confidence = max(confidence, 0.76)
    elif _contains_any(normalized, (
        "انت متاكد", "انتي متاكدة", "متاكد من ده", "مش مقتنع", "مش مقتنعة",
        "مش مصدق", "مش مصدقة", "بتهزر", "بتتكلم جد", "are you sure",
        "you must be joking", "you're kidding", "i doubt that"
    )):
        expression, head = "skeptical_smile", "tilt"
        confidence = max(confidence, 0.74)
    elif _contains_any(normalized, (
        "حلوة دي", "ماشي يا سيدي", "يا ذكي", "يا عبقري", "شاطر اوي",
        "nice one", "good one", "well played", "clever move", "nice try"
    )):
        try:
            side = "left" if int(variation) % 2 == 0 else "right"
        except (TypeError, ValueError, OverflowError):
            side = "left"
        expression, head = "smirk_" + side, "tilt"
        confidence = max(confidence, 0.70)
    elif speaker == "avatar" and _contains_any(normalized, ("بجد", "فعلا", "really", "you sure")):
        try:
            side = "left" if int(variation) % 2 == 0 else "right"
        except (TypeError, ValueError, OverflowError):
            side = "left"
        expression, head = "one_brow_" + side, "tilt"
        confidence = max(confidence, 0.70)
    elif speaker == "avatar" and _contains_any(normalized, ("مش متأكدة", "مش متاكد", "مش واثقة", "مش واثق", "لست متأكدة", "not sure", "i'm uncertain")):
        expression, head = "uncertain", "tilt"
        confidence = max(confidence, 0.72)
    elif _contains_any(normalized, ("ايه ده", "يا نهار", "مش معقول", "واو", "مذهل", "wow", "no way", "what happened")):
        expression, head = "surprise", "nod_small"
        confidence = max(confidence, 0.72)
    elif _contains_any(normalized, ("ليه", "ازاي", "كيف", "لماذا", "هل", "فين", "اين", "امتى", "متى", "what", "why", "how", "where", "when")):
        expression, head = "curious", "tilt"
        confidence = max(confidence, 0.62)
    elif _contains_any(normalized, ("مش فاهم", "مش فاهمة", "مش مفهوم", "انا تايه", "i don't understand", "i am confused")):
        expression, head = "tender", "tilt"
        confidence = max(confidence, 0.68)
    elif _contains_any(normalized, ("هههه", "ضحك", "ضحكت", "haha", "hehe", "lol", "lmao")):
        expression, head = ("laugh" if speaker == "avatar" else "happy"), "nod_small"
        confidence = max(confidence, 0.68)
    elif _contains_any(normalized, ("بحبك", "احبك", "بحب", "love you", "i love you")):
        expression, hands = ("embarrassed" if speaker == "avatar" else "happy"), "hand_on_heart"
        confidence = max(confidence, 0.74)
    elif _contains_any(normalized, ("مع السلامة", "تصبح على خير", "باي", "goodbye", "bye")):
        expression, hands = "happy", "wave"
        confidence = max(confidence, 0.68)
    else:
        mapping = _USER_MAP if speaker == "user" else _AVATAR_MAP
        selected = mapping.get(str(emotion or "neutral").strip().lower())
        if selected:
            expression, head, hands = selected

    return {
        "speaker": speaker,
        "detected_emotion": str(emotion or "neutral").strip().lower(),
        "confidence": confidence,
        "answers": {
            "expression": _choice(expression, confidence),
            "head": _choice(head, confidence),
            "hands": _choice(hands, confidence),
            # VEIO receives typed text, not a noisy ASR transcript.
            "clear": {"noul": 1},
        },
    }



_FALLBACK_EMOTION_ALIASES = {
    # Brief FACS beats have no held Qt equivalent; actual FACS moods pass through.
    "one_brow_left": "skeptical_smile",
    "one_brow_right": "skeptical_smile_right",
    "surprise": "surprised",
    "laugh": "amused",
}
_FALLBACK_EMOTIONS = {
    "happy", "sad", "angry", "fear", "disgust", "contempt", "excited", "amused",
    "wistful", "tender", "love", "proud", "relieved", "shy", "curious", "skeptical",
    "confused", "pensive", "nervous", "disappointed", "sleepy", "pain", "pleading",
    "relaxed", "surprised", "concerned", "focused",
    "smirk_left", "smirk_right", "skeptical_smile", "skeptical_smile_right",
    "embarrassed", "uncertain",
}


def build_qt_fallback_cues(decision: dict) -> dict:
    """Translate upstream answer names to cues understood by the Qt fallback.

    The 3D path receives the original answer names unchanged. Only the legacy
    painter renderer uses this vocabulary bridge. Malformed presentation data
    is ignored safely so it cannot interrupt message delivery.
    """
    answers = decision.get("answers", {}) if isinstance(decision, dict) else {}
    if not isinstance(answers, dict):
        answers = {}

    expression = answers.get("expression", {})
    if not isinstance(expression, dict):
        expression = {}
    emotion = str(expression.get("choice", "none") or "none").strip().lower()
    emotion = _FALLBACK_EMOTION_ALIASES.get(emotion, emotion)
    if emotion not in _FALLBACK_EMOTIONS:
        emotion = None

    try:
        confidence = float(expression.get("confidence", 0.0))
    except (TypeError, ValueError, OverflowError):
        confidence = 0.0
    if not math.isfinite(confidence):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    gestures = {}
    for channel in ("head", "hands"):
        entry = answers.get(channel, {})
        if not isinstance(entry, dict):
            entry = {}
        choice = str(entry.get("choice", "none") or "none").strip().lower()
        if channel == "head" and choice == "nod_small":
            choice = "nod"
        gestures[channel] = choice if choice != "none" else None

    return {
        "emotion": emotion,
        "confidence": confidence,
        **gestures,
    }


__all__ = ["build_motionengine_answers", "build_qt_fallback_cues"]
