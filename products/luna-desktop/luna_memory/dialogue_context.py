# -*- coding: utf-8 -*-
"""LOKY-121 — إدارة الحوار حسب الموقف.

سياسة حوار صريحة: وضع الموقف (تركيز/استعجال/استرخاء/ليل)، قابليّة
المقاطعة الحالية للمستخدم، وحجم الاستجابة المستهدف (مختصر/متوسط/مفصل)
يُشتق بقواعد معلنة لا بحدس. تنخفض المطولات تلقائيًا في الاستعجال،
والحسابات الطويلة تُجلّى لاحقًا في الاسترخاء. سياسة نصية فقط.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

FOCUSED = "focused"
URGENT = "urgent"
RELAXED = "relaxed"
NIGHT = "night"

MODES = {FOCUSED, URGENT, RELAXED, NIGHT}
SHORT, MEDIUM, DETAILED = "short", "medium", "detailed"

# القاعدة المعلنة: الطول الافتراضي لكل وضع
DEFAULT_LENGTH = {
    FOCUSED: MEDIUM,
    URGENT: SHORT,
    RELAXED: DETAILED,
    NIGHT: SHORT,
}


@dataclass
class DialogueSituation:
    """موقف حوار لحظي."""
    mode: str = FOCUSED
    interruptible: bool = True          # هل يمكن مقاطعة المستخدم الآن؟
    unread_notifications: int = 0
    active_task: Optional[str] = None   # مهمة قيد التنفيذ أمامه


class SituationalDialogueManager:
    """مدير الحوار حسب الموقف: قواعد معلنة، قرار صريح، بلا حدس."""

    URGENT_NOTIFICATIONS = 3     # فوقه يُفرض وضع استعجال

    def __init__(self) -> None:
        self._history: List[Dict[str, object]] = []

    def resolve_mode(self, situation: DialogueSituation) -> str:
        """حسم الوضع: الاستعجال الصريح يغلب، والإشعارات المتراكمة تفرضه."""
        if situation.mode not in MODES:
            raise ValueError(f"وضع غير معروف: {situation.mode}. المعروفة: {sorted(MODES)}")
        if situation.mode == URGENT:
            return URGENT
        if situation.unread_notifications >= self.URGENT_NOTIFICATIONS:
            return URGENT
        return situation.mode

    def target_length(self, situation: DialogueSituation) -> str:
        """الطول المستهدف للاستجابة في هذا الموقف."""
        return DEFAULT_LENGTH[self.resolve_mode(situation)]

    def plan_response(self, situation: DialogueSituation,
                      requested: str = "detailed") -> Dict[str, object]:
        """خطة استجابة صريحة: الطول النهائي + قواعد التأجيل/التبسيط.

        requested: ما طلبه المتصل (نوع المحتوى). القواعد:
        - استعجال: أي طلب مفصّل يُختصر، وكل شيء غير عاجل يُؤجل.
        - غير قابل للمقاطعة: لا شيء يُعرض إلا الخلاصة الواحدة.
        - ليل: الطول قصير والإشعارات تُرفع للصباح.
        """
        mode = self.resolve_mode(situation)
        length = DEFAULT_LENGTH[mode]
        defer: List[str] = []
        if mode == URGENT and requested == DETAILED:
            defer.append("الشرح المفصل مؤجل حتى انتهاء الاستعجال")
            length = SHORT
        if not situation.interruptible:
            defer.append("الإشعارات مؤجلة: المستخدم غير قابل للمقاطعة")
            length = SHORT
        if mode == NIGHT and situation.unread_notifications:
            defer.append(f"الإشعارات ({situation.unread_notifications}) مؤجلة إلى الصباح")
        plan = {
            "mode": mode,
            "target_length": length,
            "deferred": defer,
            "interruptible": situation.interruptible,
        }
        self._history.append(plan)
        return plan

    def history(self) -> List[Dict[str, object]]:
        return list(self._history)

    def summary(self) -> Dict[str, int]:
        """ملخص: كم استجابة خططت في كل وضع."""
        out: Dict[str, int] = {}
        for h in self._history:
            out[h["mode"]] = out.get(h["mode"], 0) + 1
        return out
