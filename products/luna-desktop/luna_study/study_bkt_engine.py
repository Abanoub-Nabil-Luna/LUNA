# -*- coding: utf-8 -*-
"""محرك BKT الخفيف (Bayesian Knowledge Tracing) — طبقة إتقان المفاهيم.

مرجع الفكرة: pyBKT / OpenTutor / LearningOS / Cairn — التنفيذ هنا مستقل
وبلا اعتماديات: تحديث بايزي لاحتمال الإتقان من تسلسل الإجابات المستقلة.

الصدق إلزامي:
- لا رقم احتمالي دون حد أدنى من الأدلة (MIN_EVIDENCE).
- الإجابات بتلميح أو بعد كشف الحل لا تغذي BKT أبدًا (الإتقان من المستقلة فقط).
- الاحتمال يُحسب من سجل المحاولات الخام نفسه (بلا حالة مخزنة تفسد)،
  فالترحيل والنسخ الاحتياطية القديمة تعمل دون تحويل.
"""
from __future__ import annotations

from typing import Any

MIN_EVIDENCE = 3

DEFAULT_PARAMS = {
    "p_init": 0.10,
    "p_learn": 0.15,
    "p_guess": 0.25,
    "p_slip": 0.10,
}


def bkt_update(p_known: float, correct: bool, *, p_guess: float, p_slip: float) -> float:
    """تحديث بايزي واحد لاحتمال الإتقان من نتيجة محاولة مستقلة."""
    p_known = min(max(float(p_known), 0.0), 1.0)
    if correct:
        num = p_known * (1.0 - p_slip)
        den = num + (1.0 - p_known) * p_guess
    else:
        num = p_known * p_slip
        den = num + (1.0 - p_known) * (1.0 - p_guess)
    return num / den if den > 0 else p_known


def bkt_learn(p_known: float, p_learn: float) -> float:
    """انتقال التعلم: فرصة أن المفهوم يُتقن بعد المحاولة."""
    return p_known + (1.0 - p_known) * float(p_learn)


def p_known_from_history(independent_correct_flags: list[bool], *,
                         params: dict[str, float] | None = None) -> float | None:
    """احتمال الإتقان من سجل الإجابات المستقلة بالترتيب — أو None دون أدلة كافية."""
    flags = [bool(x) for x in independent_correct_flags]
    if len(flags) < MIN_EVIDENCE:
        return None
    p = dict(DEFAULT_PARAMS if params is None else params)
    known = float(p["p_init"])
    for correct in flags:
        known = bkt_update(known, correct, p_guess=p["p_guess"], p_slip=p["p_slip"])
        known = bkt_learn(known, p["p_learn"])
    return round(known, 4)


def successive_relearning(raw_attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """تكرار التعلم المتتابع: أطول سلسلة إجابات مستقلة صحيحة حالية + الانتكاسات.

    السلسلة تنقطع عند أول خطأ مستقل أو عند الإجابة بتلميح/بعد كشف.
    """
    streak = 0
    best = 0
    lapses = 0
    for attempt in raw_attempts:
        state = str(attempt.get("state", ""))
        correct = bool(attempt.get("correct"))
        if state == "independent" and correct:
            streak += 1
            best = max(best, streak)
        elif state == "independent":
            if streak >= 1:
                lapses += 1
            streak = 0
    return {"streak": streak, "best_streak": best, "lapses": lapses}


__all__ = ["MIN_EVIDENCE", "DEFAULT_PARAMS", "bkt_update", "bkt_learn",
           "p_known_from_history", "successive_relearning"]
