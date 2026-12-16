# -*- coding: utf-8 -*-
"""محرك التقييم والتدريب — فحص جودة الأسئلة، المزيج التكيفي، الروبرك، والتمارين.

مراجع الفكرة: Study Assistant (quizgen/exgen/exercise_rubric/patterns) وSkillCoco —
تنفيذ مستقل خفيف بلا اعتماديات فوق بيانات VEIO المحلية.

الصدق إلزامي:
- سؤال فاسد (خيارات مكررة/إجابة ناقصة/الإجابة مسربة في نص السؤال) لا يُعرض للطالب.
- تصحيح الإجابة المقالية ميكانيكي بالكلمات المفتاحية فقط، ويُعلن دائمًا
  أنه بحاجة لمراجعة — لا يُقدَّم أبدًا كدرجة نهائية مؤكدة.
- المزيج التكيفي يحتاج بيانات ملف متعلم فعلية؛ بلا أدلة يعيد قائمة فارغة
  ويظهر سبب الغياب بدل اختيار عشوائي.
"""
from __future__ import annotations

import re
from typing import Any

WEAK_RATIO = 0.6
ABILITY_STRETCH = 5.0
MIN_DISTINCT_OPTIONS = 2

_WORD = re.compile(r"[\w\u0600-\u06FF]{4,}")


def validate_question(question: dict[str, Any]) -> tuple[bool, str]:
    """فحص جودة السؤال قبل عرضه — يرفض الفاسد بسبب واضح."""
    qtype = str(question.get("type", "mcq")).lower()
    text = str(question.get("question", "")).strip()
    if len(text) < 5:
        return False, "نص السؤال فارغ أو قصير جدًا"
    qtype = {"اختيار": "mcq"}.get(qtype, qtype)
    if qtype == "mcq":
        options = [str(x).strip() for x in question.get("options", [])]
        idx = question.get("correct_index")
        if len(options) < MIN_DISTINCT_OPTIONS:
            return False, "خيارات غير كافية"
        if len(set(options)) != len(options):
            return False, "خيارات مكررة"
        if not isinstance(idx, int) or not 0 <= idx < len(options):
            return False, "مؤشر الإجابة الصحيحة خارج الخيارات"
    elif qtype == "multi_select":
        options = [str(x).strip() for x in question.get("options", [])]
        indices = question.get("correct_indices")
        if len(options) < 3 or len(set(options)) != len(options):
            return False, "خيارات multi_select غير سليمة"
        if not isinstance(indices, list) or not indices \
                or not all(isinstance(i, int) and 0 <= i < len(options) for i in indices):
            return False, "مؤشرات الإجابة خارج الخيارات"
    elif qtype == "true_false":
        if not isinstance(question.get("correct_boolean"), bool):
            return False, "قيمة صح/خطأ مفقودة"
    elif qtype == "ordering":
        items = [str(x).strip() for x in question.get("items", [])]
        order = question.get("display_order")
        if len(items) < 3 or len(set(items)) != len(items):
            return False, "بنود الترتيب ناقصة أو مكررة"
        if (not isinstance(order, list) or sorted(order) != list(range(len(items)))
                or len(set(order)) != len(items)):
            return False, "ترتيب العرض غير سليم"
    elif qtype == "matching":
        lefts = [str(x).strip() for x in question.get("lefts", [])]
        rights = [str(x).strip() for x in question.get("rights", [])]
        correct = question.get("correct_right_indices")
        if len(lefts) < 3 or len(set(lefts)) != len(lefts) or len(set(rights)) != len(rights):
            return False, "أعمدة التوصيل ناقصة أو مكررة"
        if (not isinstance(correct, list) or len(correct) != len(lefts)
                or sorted(correct) != list(range(len(lefts)))
                or any(not rights[j] for j in correct)):
            return False, "خريطة التوصيل غير سليمة"
    elif qtype in {"short_answer", "fill_blank"}:
        if not str(question.get("answer", "")).strip():
            return False, "الإجابة النموذجية مفقودة"
    else:
        return False, f"نوع غير معروف: {qtype}"
    answer = str(question.get("answer", "")).strip()
    if answer and len(answer) >= 4 and answer in text:
        return False, "الإجابة مسربة داخل نص السؤال"
    return True, ""


def filter_valid_questions(questions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    valid, rejected = [], []
    for question in questions:
        ok, reason = validate_question(question)
        if ok:
            valid.append(question)
        else:
            rejected.append(f"{str(question.get('question', ''))[:60]} — {reason}")
    return valid, rejected


def _difficulty_band(target: float) -> str:
    if target < 40:
        return "سهل"
    if target < 65:
        return "متوسط"
    return "صعب"


def adaptive_topic_mix(topics: list[dict[str, Any]], count: int,
                       *, stretch: float = ABILITY_STRETCH) -> list[dict[str, Any]]:
    """توزيع أسئلة الاختبار على الموضوعات حسب الضعف وقدرة الطالب.

    60% من الأسئلة لنقاط الضعف (الأضعف أولًا)، والباقي لأدنى إتقان.
    الهدف لكل موضوع = قدرة الطالب + استعراج بسيط، مع الحفاظ داخل 15-90.
    بلا بيانات كافية (لا محاولات مستقلة) يعيد قائمة فارغة — بلا اختلاق.
    """
    eligible = [t for t in topics
                if int(t.get("independent_attempts", 0) or t.get("attempts", 0)) > 0]
    if not eligible or count <= 0:
        return []
    count = int(count)
    weak = sorted([t for t in eligible if t.get("weak")],
                  key=lambda t: (float(t.get("relearning", {}).get("elo_ability", 50.0)), t.get("mastery", 0)))
    others = sorted([t for t in eligible if not t.get("weak")],
                    key=lambda t: (t.get("mastery", 0),
                                   -float(t.get("relearning", {}).get("elo_ability", 50.0))))
    weak_slots = min(len(weak), round(count * WEAK_RATIO))
    picks: list[tuple[dict[str, Any], int]] = []
    pool = weak + others
    if not pool:
        return []
    cycle = 0
    while len(picks) < count:
        for topic in pool:
            if len(picks) >= count:
                break
            is_weak = topic in weak
            if is_weak and cycle == 0 and len(picks) >= weak_slots:
                continue
            ability = float(topic.get("relearning", {}).get("elo_ability", 50.0))
            target = min(90.0, max(15.0, ability + (stretch if is_weak else 0.0)))
            picks.append((topic, round(target)))
        cycle += 1
        if cycle > count:
            break
    return [{"topic": topic.get("topic", ""), "subject": topic.get("subject", ""),
             "questions": 1, "target_difficulty": band, "difficulty_name": _difficulty_band(band)}
            for topic, band in picks]


def grade_with_rubric(answer: str, rubric: list[dict[str, Any]]) -> dict[str, Any]:
    """تصحيح ميكانيكي لإجابة مقالية معيارًا بمعيار (كلمات مفتاحية).

    النتيجة دائمًا بحاجة لمراجعة — ده فحص تغطية، مش تقييم فهم.
    """
    text = str(answer or "")
    folded = text.casefold()
    words = {w.casefold() for w in _WORD.findall(text)}
    details = []
    earned = 0.0
    total = 0.0
    for criterion in rubric:
        points = float(criterion.get("points", 1))
        total += points
        keywords = [str(k).casefold() for k in criterion.get("keywords", []) if str(k).strip()]
        matched = [k for k in keywords if k in folded
                   or any(k in w or w in k for w in words)] \
            if keywords else ([criterion.get("criterion", "")] if text.strip() else [])
        got = points * (len(matched) / len(keywords)) if keywords else (points if matched else 0.0)
        earned += got
        details.append({"criterion": criterion.get("criterion", ""),
                        "points": points, "earned": round(got, 2),
                        "matched": matched, "missing": [k for k in keywords if k not in matched]})
    percent = round(earned * 100 / total, 1) if total else None
    return {"earned": round(earned, 2), "total": total, "percent": percent,
            "criteria": details,
            "mechanical": True,
            "note": "تصحيح ميكانيكي بتغطية الكلمات المفتاحية — الدرجة النهائية تحتاج مراجعة."}


def build_error_drills(profile_topics: list[dict[str, Any]],
                       error_cards: list[dict[str, Any]],
                       *, min_repeats: int = 2) -> list[dict[str, Any]]:
    """تمارين علاجية حسب أنماط الخطأ المتكرر — من بطاقات الأخطاء الفعلية."""
    drills: list[dict[str, Any]] = []
    for topic in profile_topics:
        for pattern in topic.get("recurring_errors", []) or []:
            if int(pattern.get("count", 0)) < min_repeats:
                continue
            kind = str(pattern.get("type", ""))
            cards = [c for c in error_cards
                     if str(c.get("error_type", "")) == kind
                     and str(c.get("topic", "")) == str(topic.get("topic", ""))]
            if not cards:
                cards = [c for c in error_cards if str(c.get("error_type", "")) == kind]
            for card in cards[:3]:
                drills.append({"topic": topic.get("topic", ""), "error_type": kind,
                               "question": str(card.get("question", ""))[:300],
                               "answer": str(card.get("answer", ""))[:300],
                               "repeats": int(pattern.get("count", 0))})
    return drills[:20]


__all__ = ["validate_question", "filter_valid_questions", "adaptive_topic_mix",
           "grade_with_rubric", "build_error_drills", "WEAK_RATIO"]
