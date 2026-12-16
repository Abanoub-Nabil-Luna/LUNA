# -*- coding: utf-8 -*-
"""LOKY-097 — الاستنتاج عبر الخبرات.

استنتاج قائم على الحالات (Case-Based Reasoning مبسط ومحلي): حالات سابقة
(خصائص سياق → نتيجة)، استرجاع الأشبه بدرجة تشابه صريحة، ثم اقتراح مبني
على نتائج الحالات المشابهة فقط، مع تصريح انخفاض الثقة عند قلة الشواهد.
صفر شبكة، صفر نماذج لغوية: تشابه أبعاد معلنة بالكامل.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

MIN_SIMILAR = 0.34            # أقل تشابه يُقبل لاعتبار حالة شاهدًا
LOW_EVIDENCE_THRESHOLD = 2    # أقل من هذا العدد = ثقة منخفضة مصرّح بها


@dataclass
class Case:
    """حالة خبرة واحدة: سياق (خصائص) + فعل + نتيجة + نجاح؟"""
    case_id: str
    features: Dict[str, str]
    action: str
    outcome: str
    success: bool


@dataclass
class Suggestion:
    """اقتراح مُفسَّر: الفعل، الثقة، الشواهد، ومصدر كل شاهد."""
    action: str
    confidence: float
    evidence_count: int
    low_evidence: bool
    similar_cases: List[Tuple[str, float]] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)


class ExperienceReasoner:
    """محرك الاستنتاج عبر الخبرات: تخزين، استرجاع أشبه، اقتراح مُفسَّر."""

    def __init__(self) -> None:
        self._cases: Dict[str, Case] = {}

    def add_case(self, case: Case) -> None:
        if case.case_id in self._cases:
            raise ValueError(f"حالة مكررة: {case.case_id}")
        if not case.features:
            raise ValueError("حالة بلا خصائص مرفوضة: لا يمكن مقارنتها لاحقًا")
        self._cases[case.case_id] = case

    def similarity(self, a: Dict[str, str], b: Dict[str, str]) -> float:
        """تشابه جاكيه الموزون على المفاتيح المشتركة فقط.

        الدرجة = (خصائص مشتركة متطابقة) / (اتحاد المفاتيح). صريحة وقابلة للشرح.
        """
        if not a and not b:
            return 0.0
        keys_a, keys_b = set(a), set(b)
        union = keys_a | keys_b
        inter = keys_a & keys_b
        if not union:
            return 0.0
        matched = sum(1 for k in inter if a[k] == b[k])
        return matched / len(union)

    def retrieve(self, query: Dict[str, str], top_k: int = 5) -> List[Tuple[str, float]]:
        """أشبه الحالات بدرجاتها، تنازليًا، مع تجاهل غير المقبول."""
        scored = [
            (cid, round(self.similarity(query, c.features), 4))
            for cid, c in self._cases.items()
        ]
        scored = [(cid, s) for cid, s in scored if s >= MIN_SIMILAR]
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:top_k]

    def suggest(self, query: Dict[str, str]) -> Optional[Suggestion]:
        """اقتراح فعل بناءً على الحالات المشابهة فقط. بلا شواهد = None صريح."""
        sims = self.retrieve(query)
        if not sims:
            return None
        buckets: Dict[str, List[bool]] = {}
        for cid, s in sims:
            c = self._cases[cid]
            buckets.setdefault(c.action, []).append(c.success)
        # أفضل فعل: أعلى نسبة نجاح، وعند التعادل الأكثر شواهد
        best_action, best_rate, best_n = None, -1.0, 0
        reasons: List[str] = []
        for action, outcomes in sorted(buckets.items()):
            rate = sum(outcomes) / len(outcomes)
            reasons.append(f"الفعل «{action}» نجح في {sum(outcomes)}/{len(outcomes)} من الحالات المشابهة")
            if rate > best_rate or (rate == best_rate and len(outcomes) > best_n):
                best_action, best_rate, best_n = action, rate, len(outcomes)
        # الثقة = نسبة النجاح × جودة الشواهد (متوسط التشابه)
        avg_sim = sum(s for _, s in sims) / len(sims)
        confidence = round(best_rate * avg_sim, 4)
        return Suggestion(
            action=best_action,
            confidence=confidence,
            evidence_count=len(sims),
            low_evidence=len(sims) < LOW_EVIDENCE_THRESHOLD,
            similar_cases=sims,
            reasons=reasons,
        )

    def record_feedback(self, case: Case) -> None:
        """إضافة حالة جديدة من حصيلة فعل مقترح (تعلّم مستمر بالتخزين نفسه)."""
        self.add_case(case)

    def stats(self) -> Dict[str, int]:
        return {"cases": len(self._cases)}
