# -*- coding: utf-8 -*-
"""محرك ELO لصعوبة الموضوع وقدرة الطالب — تقدير تكيفي خفيف.

مرجع الفكرة: Study Assistant (elo.py) / SkillCoco — تنفيذ مستقل على مقياس 0-100
بنفس منطق ELO (متوقع لوجستي + معامل تحديث K). FSRS يظل المسؤول الوحيد عن
مواعيد المراجعة، وELO لا يقرر شيئًا عن الجدولة — يقيس فقط الصعوبة والقدرة.

الصدق: التقدير يبدأ من قيمة محايدة 50 ولا يُعرض كقوة تنبؤية قبل أدلة كافية
(عدد المحاولات يظهر دائمًا إلى جانب الرقم).
"""
from __future__ import annotations

from typing import Any

START_RATING = 50.0
K_ABILITY = 8.0
K_DIFFICULTY = 6.0
SCALE = 400.0 * (100.0 / 50.0)


def expected_correct(ability: float, difficulty: float) -> float:
    """احتمال النجاح المتوقع لقدرة ضد صعوبة (لوجستي على مقياس 0-100)."""
    return 1.0 / (1.0 + 10.0 ** ((float(difficulty) - float(ability)) / SCALE))


def update(ability: float, difficulty: float, correct: bool) -> tuple[float, float]:
    """تحديث قدرة الطالب وصعوبة السؤال بعد محاولة مستقلة واحدة."""
    exp = expected_correct(ability, difficulty)
    outcome = 1.0 if correct else 0.0
    ability = min(100.0, max(0.0, float(ability) + K_ABILITY * (outcome - exp)))
    difficulty = min(100.0, max(0.0, float(difficulty) + K_DIFFICULTY * (exp - outcome)))
    return round(ability, 2), round(difficulty, 2)


def apply_attempt(entry: dict[str, Any], correct: bool) -> dict[str, Any]:
    """يحدث حقلي القدرة والصعوبة في سجل ملف المتعلم (in-place) ويعيده."""
    ability, difficulty = update(float(entry.get("elo_ability", START_RATING)),
                                 float(entry.get("elo_difficulty", START_RATING)), correct)
    entry["elo_ability"] = ability
    entry["elo_difficulty"] = difficulty
    return entry


__all__ = ["START_RATING", "expected_correct", "update", "apply_attempt"]
