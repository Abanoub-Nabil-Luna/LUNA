"""Catalog feature: LOKY-061 (التعلم من تصحيحات المستخدم).

ذاكرة تصحيحات: كل تصحيح من المستخدم يُخزَّن كزوج (أصلي → مصحح)، وعند
ظهور نص قريب (تشابه difflib فوق العتبة) يُقترح التصحيح المحفوظ — بلا
شبكة ولا تدريب، وقابل للتفريغ في قاعدة الذاكرة.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time
from pathlib import Path

FEATURE_ID = "LOKY-061"
FEATURE_NAME = "التعلم من تصحيحات المستخدم"
_MAX_SIMILARITY = 0.98  # لا تشابه نصي يُعامل كيقين مطلق؛ العتبات الأعلى تعني "لا تصحيح تلقائي"
MAX_PAIRS = 2000

# حراسة الأسرار من المصدر الوحيد foundation.secrets — التصحيحات اللي فيها أسرار لا تُخزَّن أبدًا.
from .secrets import detect as _secrets_detect
from .secrets import SECRET_ASSIGNMENT_PATTERN


def looks_secret(text: str) -> bool:
    value = str(text or "")
    return bool(_secrets_detect(value)) or bool(SECRET_ASSIGNMENT_PATTERN.search(value))


class CorrectionLearner:
    """أقرب تصحيح محفوظ بحد تشابه صريح — بلا مطابقة خبيثة صامتة.

    حراسة (evolution_personalization): ما فيه أسرار في الدفتر، فيه حد أقصى
    للعدد مع إزالة الأقدم، إمكانية نسيان تصحيح بعينه (سياسة حذف صريحة)،
    وحفظ/تحميل دائم، وتصدير سجلات جاهزة للذاكرة العامة المشروعة.
    """

    def __init__(self, threshold: float = 0.75, ledger_path=None):
        self.threshold = float(threshold)
        self.ledger_path = Path(ledger_path) if ledger_path is not None else None
        self._pairs: list = []
        self.refused_secrets = 0

    def add_correction(self, original, corrected) -> dict:
        original = str(original or "").strip()
        corrected = str(corrected or "").strip()
        if not original or not corrected or original == corrected:
            return {"status": "error_invalid_pair"}
        if looks_secret(original) or looks_secret(corrected):
            self.refused_secrets += 1
            return {"status": "error_possibly_secret",
                    "reason": "يحتوي نمط مفتاح أو كلمة سر؛ لا يُخزَّن في ذاكرة التعلم."}
        self._pairs.append({"original": original, "corrected": corrected,
                            "added_at": time.time()})
        if len(self._pairs) > MAX_PAIRS:
            del self._pairs[0]
        return {"status": "ok", "count": len(self._pairs)}

    def forget(self, original) -> dict:
        """نسيان صريح — يزيل التصحيح كاملًا (الأصلي والمصحح) بلا نسخ مخفية."""
        original = str(original or "").strip().casefold()
        before = len(self._pairs)
        self._pairs = [p for p in self._pairs if p["original"].casefold() != original]
        removed = before - len(self._pairs)
        return {"status": "ok" if removed else "no_match", "removed": removed}

    def save(self) -> dict:
        if self.ledger_path is None:
            return {"status": "no_ledger_path"}
        try:
            self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.ledger_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._pairs, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.ledger_path)
        except OSError as exc:
            return {"status": "error_ledger_write", "error": type(exc).__name__}
        return {"status": "ok", "pairs": len(self._pairs)}

    def load(self) -> dict:
        if self.ledger_path is None:
            return {"status": "no_ledger_path"}
        if not self.ledger_path.is_file():
            return {"status": "empty", "pairs": 0}
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {"status": "error_ledger_unreadable", "error": type(exc).__name__}
        if not isinstance(data, list):
            return {"status": "error_ledger_schema"}
        pairs = [p for p in data if isinstance(p, dict)
                 and isinstance(p.get("original"), str) and isinstance(p.get("corrected"), str)
                 and not looks_secret(p["original"]) and not looks_secret(p["corrected"])]
        self.refused_secrets += len(data) - len(pairs)
        self._pairs = pairs[-MAX_PAIRS:]
        return {"status": "ok", "pairs": len(self._pairs)}

    def to_memory_records(self, *, limit: int = 50) -> list:
        """سجلات جاهزة للذاكرة العامة المشروعة — بمصدر صريح وبلا محتوى حساس."""
        records = []
        for pair in self._pairs[-max(1, min(200, int(limit))):]:
            records.append({
                "kind": "user_correction",
                "original": pair["original"],
                "corrected": pair["corrected"],
                "source": f"correction_learning:{FEATURE_ID}",
                "added_at": pair.get("added_at"),
            })
        return records

    def find_correction(self, text) -> dict:
        text = str(text or "").strip()
        if not text:
            return {"status": "no_match"}
        best = None
        best_score = 0.0
        for pair in self._pairs:
            score = min(difflib.SequenceMatcher(None, text.lower(), pair["original"].lower()).ratio(), _MAX_SIMILARITY)
            if score > best_score:
                best, best_score = pair, score
        if best is None or best_score < self.threshold:
            return {"status": "no_match"}
        return {
            "status": "ok",
            "corrected": best["corrected"],
            "score": round(best_score, 3),
            "matched_original": best["original"],
        }

    def stats(self) -> dict:
        return {"pairs": len(self._pairs), "threshold": self.threshold,
                "refused_secrets": self.refused_secrets, "max_pairs": MAX_PAIRS}


__all__ = ["FEATURE_ID", "FEATURE_NAME", "CorrectionLearner", "looks_secret"]
