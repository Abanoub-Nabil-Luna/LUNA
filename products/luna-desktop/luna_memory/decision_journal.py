"""Catalog features: LOKY-070 (تتبع أسباب القرارات) + LOKY-135 (سجل القرارات
والنتائج الشخصية).

سجل قرارات شخصي محلي: يوثق القرار وسياقه وأسبابه وبدائله والتوقع، ثم يربط
النتيجة الفعلية لاحقًا ويحسب نسب النجاح — بلا شبكة ولا LLM، ومنطق Python
خالص مُختبَر. التخزين قواميس قابلة للتفريغ في SQLite/JSON.
"""
from __future__ import annotations

from datetime import datetime, timezone

FEATURE_ID = "LOKY-070"
FEATURE_IDS = ["LOKY-070", "LOKY-135"]
FEATURE_NAME = "سجل القرارات والنتائج الشخصية"


class DecisionJournal:
    """دفتر قرارات: توثيق → ربط نتيجة → إحصاءات صادقة. لا تخمين ولا حذف صامت."""

    def __init__(self, now=None):
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._decisions: dict = {}
        self._counter = 0

    def record(self, title, context="", causes=None, alternatives=None, expected="") -> str:
        self._counter += 1
        did = "D" + str(self._counter).zfill(4)
        self._decisions[did] = {
            "id": did,
            "title": str(title),
            "context": str(context),
            "causes": [str(c) for c in (causes or [])],
            "alternatives": [str(a) for a in (alternatives or [])],
            "expected": str(expected),
            "recorded_at": self._now().isoformat(),
            "outcome": None,
        }
        return did

    def link_outcome(self, decision_id, actual, success: bool) -> dict:
        d = self._decisions.get(decision_id)
        if d is None:
            return {"status": "error_not_found"}
        if d["outcome"] is not None:
            return {"status": "error_already_resolved", "id": decision_id}
        d["outcome"] = {
            "actual": str(actual),
            "success": bool(success),
            "at": self._now().isoformat(),
        }
        return {"status": "ok", "id": decision_id}

    def pending(self) -> list:
        return [d for d in self._decisions.values() if d["outcome"] is None]

    def get(self, decision_id):
        return self._decisions.get(decision_id)

    def stats(self) -> dict:
        total = len(self._decisions)
        resolved = [d for d in self._decisions.values() if d["outcome"] is not None]
        success = sum(1 for d in resolved if d["outcome"]["success"])
        rate = round(success / len(resolved), 3) if resolved else None
        return {"total": total, "resolved": len(resolved), "success_rate": rate}


__all__ = ["FEATURE_ID", "FEATURE_IDS", "FEATURE_NAME", "DecisionJournal"]
