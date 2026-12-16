# -*- coding: utf-8 -*-
"""محرك الإتقان الموزون بالأدلة — بوابة الإتقان والثقة والتفسير.

يجمع أدلة موضوع واحد في قرار مفسَّر:
- دقة الإجابات المستقلة (المصدر الأساسي).
- احتمال BKT p_known (من study_bkt_engine).
- سلسلة Successive Relearning (السلسلة الحالية/الأفضل/الانتكاسات).
- قدرة ELO مقابل صعوبة الموضوع (من study_elo_engine).

القواعد الصارمة:
- بوابة الإتقان (mastery gate): بلا حد أدنى من الأدلة لا يوجد «متقن» إطلاقًا.
- الثقة تُعرض دومًا بجانب الرقم (عينة صغيرة = ثقة منخفضة).
- لا يُدّعى أن أي نسبة تتوقع الأداء المستقبلي قطعيًا.
"""
from __future__ import annotations

from typing import Any

from .study_bkt_engine import MIN_EVIDENCE, p_known_from_history, successive_relearning
from .study_elo_engine import START_RATING, expected_correct

MASTERED_P_KNOWN = 0.80
CONFIDENT_ATTEMPTS = 10


def confidence_band(independent_attempts: int) -> str:
    if independent_attempts < MIN_EVIDENCE:
        return "منخفضة (عينة صغيرة)"
    if independent_attempts < CONFIDENT_ATTEMPTS:
        return "متوسطة"
    return "عالية"


def mastery_verdict(entry: dict[str, Any]) -> dict[str, Any]:
    """قرار إتقان مفسَّر لموضوع واحد من سجل ملف المتعلم."""
    independent_flags = [bool(x.get("correct"))
                         for x in entry.get("raw_attempts", []) if x.get("state") == "independent"]
    attempts = int(entry.get("independent_attempts", len(independent_flags)))
    p_known = p_known_from_history(independent_flags)
    relearn = successive_relearning(entry.get("raw_attempts", []))
    ability = float(entry.get("elo_ability", START_RATING))
    difficulty = float(entry.get("elo_difficulty", START_RATING))
    reasons: list[str] = []
    if p_known is None:
        return {
            "p_known": None, "mastered": False,
            "confidence": confidence_band(attempts),
            "evidence": {"independent_attempts": attempts, "streak": relearn["streak"],
                         "best_streak": relearn["best_streak"], "lapses": relearn["lapses"]},
            "reasons": [f"أدلة غير كافية: {attempts} محاولة مستقلة فقط (الأدنى {MIN_EVIDENCE}) "
                        "— لا تقدير احتمالي قبل إكمالها."],
        }
    gate = p_known >= MASTERED_P_KNOWN and relearn["streak"] >= 2
    reasons.append(f"احتمال الإتقان {round(p_known * 100)}% من {len(independent_flags)} محاولة مستقلة.")
    if relearn["streak"] >= 2:
        reasons.append(f"سلسلة إجابات صحيحة متتالية: {relearn['streak']} (تثبيت متتابع).")
    else:
        reasons.append("لا توجد سلسلة تثبيت كافية بعد (مطلوب إجابتان صحيحتان متتاليتان بلا مساعدة).")
    if relearn["lapses"]:
        reasons.append(f"انتكاسات بعد إجابات صحيحة: {relearn['lapses']} — المراجعة مستمرة.")
    expected = expected_correct(ability, difficulty)
    reasons.append(f"قدرة {round(ability)} مقابل صعوبة {round(difficulty)} — نجاح متوقع {round(expected * 100)}%.")
    return {
        "p_known": p_known, "mastered": gate,
        "confidence": confidence_band(attempts),
        "evidence": {"independent_attempts": attempts, "streak": relearn["streak"],
                     "best_streak": relearn["best_streak"], "lapses": relearn["lapses"],
                     "elo_ability": round(ability, 1), "elo_difficulty": round(difficulty, 1)},
        "reasons": reasons,
    }


__all__ = ["MIN_EVIDENCE", "MASTERED_P_KNOWN", "confidence_band", "mastery_verdict"]
