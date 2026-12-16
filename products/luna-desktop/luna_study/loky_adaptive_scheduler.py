"""Catalog feature: LOKY-134 (التدريس التكيفي).

مجدول مراجعة تكيفي لمركز الدراسة بخوارزمية FSRS (نفس الخوارزمية المعتمدة
في Anki) عبر حزمة fsrs — py-fsrs (MIT) — باعتمادية اختيارية صغيرة وتحميل
مؤجل. منطق التقييم وحالة الاستحقاق وترتيب الطابور Python خالص مُختبَر.

قاعدة الصدق: بلا الحزمة = unavailable_needs_setup؛ تواريخ المراجعة تُخزَّن
محليًا في قاعدة الذاكرة، ولا يخرج أي شيء من الجهاز.
"""
from __future__ import annotations

from datetime import datetime, timezone

FEATURE_ID = "LOKY-134"
FEATURE_NAME = "الجدولة التكيفية للمذاكرة (FSRS)"

RATING_KEYS = {"again": 1, "hard": 2, "good": 3, "easy": 4}

# إصدار بنية حالة البطاقة المخزنة: 2 = FSRS (v1 كان SM-2 داخل loky_study_suite).
SCHED_VERSION = 2

SETUP_GUIDE = [
    '1) python -m pip install "fsrs>=6.3.4,<7" (أو requirements-optional.txt — قسم الدراسة).',
    "2) مراجعة البطاقات في مركز الدراسة تمر تلقائيًا عبر FSRS بعد تثبيت الحزمة.",
]


def _load_fsrs():
    try:
        import fsrs  # type: ignore
        return fsrs
    except Exception:
        return None


def rating_from_answer(correct: bool, self_report=None) -> int:
    """تحويل نتيجة الإجابة (وتقرير الذات الاختياري) إلى تقييم FSRS الرقمي."""
    if self_report is not None:
        key = str(self_report).strip().lower()
        if key in RATING_KEYS:
            return RATING_KEYS[key]
    return RATING_KEYS["good"] if correct else RATING_KEYS["again"]


def rating_from_quality(quality) -> int:
    """تحويل درجة التقييم القديمة (0-5) إلى تقييم FSRS: 0-1=again، 2=hard، 3=good، 4-5=easy."""
    try:
        quality = int(quality)
    except (TypeError, ValueError) as exc:
        raise ValueError("درجة التقييم يجب أن تكون من 0 إلى 5.") from exc
    if not 0 <= quality <= 5:
        raise ValueError("درجة التقييم يجب أن تكون من 0 إلى 5.")
    if quality <= 1:
        return RATING_KEYS["again"]
    if quality == 2:
        return RATING_KEYS["hard"]
    if quality == 3:
        return RATING_KEYS["good"]
    return RATING_KEYS["easy"]


def _parse_due(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def due_status(card: dict, now=None) -> str:
    """حالة بطاقة: overdue / due_soon (خلال 24 ساعة) / scheduled."""
    now = now or datetime.now(timezone.utc)
    due = _parse_due(card.get("due"))
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    delta = (due - now).total_seconds()
    if delta < 0:
        return "overdue"
    if delta <= 24 * 3600:
        return "due_soon"
    return "scheduled"


def sort_queue(cards: list, now=None) -> list:
    """ترتيب طابور المذاكرة: المتأخرة أولًا ثم الأقرب استحقاقًا."""
    now = now or datetime.now(timezone.utc)

    def key(card):
        due = _parse_due(card.get("due"))
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        overdue_rank = 0 if (due - now).total_seconds() < 0 else 1
        return (overdue_rank, due)

    return sorted(cards, key=key)


class FsrsAdapter:
    """غلاف رقيق فوق حزمة fsrs — بطاقات قواميس قابلة للتخزين في SQLite."""

    def __init__(self, fsrs_module=None):
        self.fsrs = fsrs_module if fsrs_module is not None else _load_fsrs()

    def available(self) -> bool:
        return self.fsrs is not None

    def review(self, card_dict: dict, rating_key) -> dict:
        """مراجعة بطاقة: يعيد حالة البطاقة الجديدة كقاموس قابل للتخزين."""
        if self.fsrs is None:
            return {
                "status": "unavailable_needs_setup",
                "feature": FEATURE_ID,
                "setup": SETUP_GUIDE,
            }
        rating = rating_from_answer(True, rating_key) if isinstance(rating_key, str) else int(rating_key)
        if rating not in (1, 2, 3, 4):
            raise ValueError("تقييم FSRS يجب أن يكون من 1 إلى 4.")
        if "card_id" not in card_dict:
            raise ValueError("حالة البطاقة تحتاج card_id قبل المراجعة عبر FSRS.")
        card = self.fsrs.Card.from_dict(card_dict)
        scheduler = self.fsrs.Scheduler(enable_fuzzing=False)
        new_card, review_log = scheduler.review_card(card, rating)
        return {
            "status": "ok",
            "feature": FEATURE_ID,
            "card": new_card.to_dict(),
            "rating": rating,
        }


__all__ = [
    "FEATURE_ID",
    "FEATURE_NAME",
    "FsrsAdapter",
    "RATING_KEYS",
    "SCHED_VERSION",
    "SETUP_GUIDE",
    "due_status",
    "rating_from_answer",
    "rating_from_quality",
    "sort_queue",
]
