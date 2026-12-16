# -*- coding: utf-8 -*-
"""جسر الأفاتار بأحداث Runtime المركزية (المرحلة 5) — منطق خالص + توزيع رفيع.

الفجوة (أمر التنفيذ — المرحلة 5): الأفاتار كان يستقبل حالات مهام الوكلاء فقط،
أما التفكير والبحث وقراءة الملفات وتشغيل الفريق وانتظار المزودين والتحكم في
Windows فلم تصل إليه كأنشطة. هذه الوحدة تجعل LUNA في الأفاتار هي **نفس LUNA
التي تنفذ العمل** — حالة واحدة تستقبل أنشطة كل الأنظمة.

- `resolve_avatar_reaction`: يترجم نشاط Runtime موحدًا إلى (حالة، شعور، إيماءة)
  من المفردات الصالحة فعليًا للأفاتار الموجود — النشاط المجهول يعيد None بلا
  اختراع.
- `AvatarRuntimeBridge`: يوزع على الأفاتار الموجود بلا استبداله، مع كبح
  التكرار (نفس الترجمة خلال فترة قصيرة لا يُعاد)، وأي فشل في العرض لا يمس
  مسار التنفيذ أبدًا (يعيد False).
- `avatar_activity` مدير سياق: يعلن النشاط عند الدخول ويعيد الحالة السابقة
  عند الخروج.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Callable

VALID_STATES = ("ready", "listening", "thinking", "speaking", "error", "offline")
VALID_EMOTIONS = frozenset({
    "happy", "sad", "curious", "concerned", "focused", "relaxed", "embarrassed",
    "uncertain", "skeptical_smile", "amused", "proud", "angry", "surprised",
    "tender", "pensive", "sleepy",
})
VALID_GESTURES = frozenset({"wave", "jump", "nod", "tilt", "look_around", "clapping"})

# نشاط Runtime موحد → (حالة، شعور، إيماءة). القيم اختيارية.
ACTIVITY_REACTIONS: dict[str, dict[str, str]] = {
    "ready": {"state": "ready"},
    "listening": {"state": "listening"},
    "thinking": {"state": "thinking"},
    "speaking": {"state": "speaking", "emotion": "relaxed"},
    "executing": {"state": "thinking", "emotion": "focused"},
    "searching": {"state": "thinking", "emotion": "curious"},
    "reading_file": {"state": "thinking", "emotion": "focused"},
    "team_running": {"state": "thinking", "emotion": "focused"},
    "waiting_providers": {"state": "thinking", "emotion": "pensive"},
    "controlling_computer": {"state": "thinking", "emotion": "focused"},
    "awaiting_approval": {"state": "listening", "emotion": "uncertain"},
    "task_completed": {"state": "ready", "emotion": "proud", "gesture": "nod"},
    "task_failed": {"state": "error", "emotion": "concerned"},
    "idle": {"state": "ready"},
}

_MIN_REPEAT_INTERVAL = 1.5


def resolve_avatar_reaction(activity: str) -> dict[str, str] | None:
    """ترجمة نشاط موحد إلى مفردات الأفاتار الصالحة — المجهول يعيد None."""
    base = ACTIVITY_REACTIONS.get(str(activity or "").strip())
    if base is None:
        return None
    reaction: dict[str, str] = {}
    if base.get("state") in VALID_STATES:
        reaction["state"] = base["state"]
    if base.get("emotion") in VALID_EMOTIONS:
        reaction["emotion"] = base["emotion"]
    if base.get("gesture") in VALID_GESTURES:
        reaction["gesture"] = base["gesture"]
    return reaction or None


class AvatarRuntimeBridge:
    """يوزع أنشطة Runtime على الأفاتار الموجود — كبح تكرار + فشل صامت آمن."""

    def __init__(self, avatar: Any, *, clock: Callable[[], float] = time.monotonic,
                 min_repeat_interval: float = _MIN_REPEAT_INTERVAL):
        self._avatar = avatar
        self._clock = clock
        self._min_interval = max(0.0, float(min_repeat_interval))
        self._last_key = ""
        self._last_at = -1e9
        self._delivered = 0
        self._suppressed = 0
        self._failed = 0

    def announce(self, activity: str) -> bool:
        reaction = resolve_avatar_reaction(activity)
        if reaction is None or self._avatar is None:
            return False
        key = repr(sorted(reaction.items()))
        now = self._clock()
        if key == self._last_key and (now - self._last_at) < self._min_interval:
            self._suppressed += 1
            return False
        try:
            if reaction.get("emotion"):
                self._avatar.set_emotion(reaction["emotion"])
            if reaction.get("gesture"):
                self._avatar.play_gesture(reaction["gesture"])
            self._avatar.set_state(reaction["state"])
        except Exception:
            self._failed += 1
            return False
        self._last_key = key
        self._last_at = now
        self._delivered += 1
        return True

    def current_state(self) -> str:
        try:
            return str(getattr(self._avatar, "state", "") or "")
        except Exception:
            return ""

    @contextmanager
    def activity(self, name: str):
        """سياق نشاط: يعلن عند الدخول ويعيد `ready` عند الخروج."""
        self.announce(name)
        try:
            yield self
        finally:
            self.announce("idle")

    def stats(self) -> dict[str, int]:
        return {"delivered": self._delivered, "suppressed": self._suppressed,
                "failed": self._failed}


__all__ = [
    "AvatarRuntimeBridge", "ACTIVITY_REACTIONS", "VALID_STATES", "VALID_EMOTIONS",
    "VALID_GESTURES", "resolve_avatar_reaction",
]
