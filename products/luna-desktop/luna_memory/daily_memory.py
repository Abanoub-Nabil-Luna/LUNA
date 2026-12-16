"""Privacy-first daily adaptation memory for LOKY.

Learns durable communication preferences only from explicit user instructions.
Stores daily counters and user-entered goals/achievements, never raw chat text.
Sensitive data and secrets are rejected before persistence.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


class DailyMemoryError(ValueError):
    """Raised when a requested memory item is unsafe or invalid."""


# Memory kinds the persona profile (luna_persona_profile) can grant. Only kinds
# this store actually writes today are enforced; the rest stay declarative.
POLICY_MEMORY_KINDS = ("preferences", "task_context", "corrections", "conversation_summary")


_SECRET_PATTERNS = [
    r"(?i)\b(?:api[_ -]?key|access[_ -]?token|password|passwd|secret)\b",
    r"(?i)\b(?:كلمة المرور|كلمة السر|مفتاح api|رمز الدخول|الرقم السري)\b",
    r"(?i)\b\d{10,}\b",  # phone/account/identity-like long number
    r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
]
_SENSITIVE_PATTERNS = [
    r"(?i)(?:عنوان المنزل|عنوان البيت|عنواني بالتفصيل|موقعي الدقيق)",
    r"(?i)(?:تشخيص طبي|مرض مزمن|نتيجة تحليل|دواء أتناوله|حالتي الصحية)",
    r"(?i)(?:رقم بطاقة|حساب بنكي|بيانات بنكية|دخل شهري|راتبي)",
    r"(?i)(?:حياتي الجنسية|توجهي الجنسي|ميولي الجنسية)",
]


def _now() -> datetime:
    return datetime.now().astimezone()


def _default() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "settings": {"enabled": True, "learn_explicit_preferences": True},
        "preferences": [],
        "days": {},
        "updated_at": _now().isoformat(timespec="seconds"),
    }


def _safe_text(value: str, limit: int = 300) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        raise DailyMemoryError("اكتب نصًا قبل الحفظ.")
    if len(text) > limit:
        raise DailyMemoryError(f"النص طويل؛ الحد الأقصى {limit} حرفًا.")
    if any(re.search(pattern, text) for pattern in _SECRET_PATTERNS):
        raise DailyMemoryError("لم أحفظ النص لأنه قد يحتوي على سر أو وسيلة تواصل أو رقمًا حساسًا.")
    if any(re.search(pattern, text) for pattern in _SENSITIVE_PATTERNS):
        raise DailyMemoryError("لم أحفظ النص لأنه يبدو متعلقًا بمعلومات شخصية حساسة.")
    return text


class DailyAdaptiveMemory:
    """Local daily memory; raw conversation messages are never written here."""

    def __init__(self, project_dir: str | Path, *, max_days: int = 45, max_preferences: int = 80):
        self.path = Path(project_dir) / "lok_data" / "daily_adaptive_memory.json"
        self.max_days = max(7, min(int(max_days), 180))
        self.max_preferences = max(10, min(int(max_preferences), 200))
        self._lock = threading.RLock()
        # Persona-profile policy (luna_persona_profile). None grants = legacy
        # behaviour (everything allowed); a set policy is an explicit allowlist:
        # kinds outside it are never written, and retention only ever expires
        # items created after the policy became active — pre-existing data is
        # never deleted by this wiring.
        self._policy_grants: frozenset[str] | None = None
        self._policy_retention: dict[str, str] = {}
        self._policy_active_since: str | None = None

    def set_policy(self, grants, retention: dict[str, str] | None = None) -> dict[str, Any]:
        allowed = frozenset(g for g in (grants or ()) if g in POLICY_MEMORY_KINDS)
        rules: dict[str, str] = {}
        for kind, rule in dict(retention or {}).items():
            if kind not in POLICY_MEMORY_KINDS:
                continue
            if rule == "until_deleted" or (rule.startswith("days:") and rule[5:].isdigit() and int(rule[5:]) >= 1):
                rules[kind] = rule
        with self._lock:
            self._policy_grants = allowed
            self._policy_retention = rules
            if self._policy_active_since is None:
                self._policy_active_since = _now().isoformat(timespec="seconds")
            return self.policy_snapshot()

    def policy_snapshot(self) -> dict[str, Any]:
        return {
            "grants": sorted(self._policy_grants) if self._policy_grants is not None else None,
            "retention": dict(self._policy_retention),
            "active_since": self._policy_active_since,
        }

    def _kind_allowed(self, kind: str) -> bool:
        return self._policy_grants is None or kind in self._policy_grants

    def _prune_expired_preferences(self, data: dict[str, Any]) -> None:
        rule = self._policy_retention.get("preferences")
        if not rule or not rule.startswith("days:"):
            return
        days = int(rule[5:])
        cutoff = (_now() - timedelta(days=days)).isoformat(timespec="seconds")
        active_since = self._policy_active_since or ""
        kept = []
        for row in data.get("preferences", []):
            updated = str(row.get("updated_at", ""))
            if updated >= active_since and updated < cutoff:
                continue
            kept.append(row)
        data["preferences"] = kept

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return _default()
            data.setdefault("settings", {"enabled": True, "learn_explicit_preferences": True})
            data.setdefault("preferences", [])
            data.setdefault("days", {})
            return data
        except FileNotFoundError:
            return _default()
        except (OSError, ValueError, TypeError):
            # Preserve malformed content for recovery rather than silently overwrite it.
            stamp = _now().strftime("%Y%m%d_%H%M%S")
            try:
                self.path.replace(self.path.with_name(self.path.name + f".corrupt-{stamp}"))
            except OSError:
                pass
            return _default()

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = _now().isoformat(timespec="seconds")
        fd, temp_name = tempfile.mkstemp(prefix="daily_memory_", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, self.path)
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    @staticmethod
    def _day_key(now: datetime | None = None) -> str:
        return (now or _now()).date().isoformat()

    def _day(self, data: dict[str, Any], key: str | None = None) -> dict[str, Any]:
        key = key or self._day_key()
        days = data.setdefault("days", {})
        day = days.setdefault(key, {
            "messages": 0, "corrections": 0, "positive_feedback": 0,
            "topics": {}, "goals": [], "achievements": [], "notes": [], "feedback": {},
        })
        for field, default in (("messages", 0), ("corrections", 0), ("positive_feedback", 0),
                               ("topics", {}), ("goals", []), ("achievements", []), ("notes", []), ("feedback", {})):
            day.setdefault(field, default)
        return day

    def enabled(self) -> bool:
        with self._lock:
            return bool(self._read().get("settings", {}).get("enabled", True))

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            data = self._read()
            data.setdefault("settings", {})["enabled"] = bool(enabled)
            self._write(data)

    def observe_message(self, text: str) -> None:
        """Store interaction counts only; infer nothing from message content."""
        with self._lock:
            data = self._read()
            if not data.get("settings", {}).get("enabled", True):
                return
            day = self._day(data)
            day["messages"] = int(day.get("messages", 0)) + 1
            # Corrections are counted, not retained verbatim.
            if not self._kind_allowed("corrections"):
                self._write(data)
                return
            message = str(text)
            if re.search(r"(?:مش كده|مش ده قصدي|لا،? قصدي|أنا قلتلك|انا قلتلك|كنت أقصد|كنت اقصد)", message, re.I):
                day["corrections"] = int(day.get("corrections", 0)) + 1
                labels = day.setdefault("feedback", {})
                # Keep only broad style signals, never the correction text itself.
                signals = {
                    "brevity": r"(?:اختصر|مختصر|مش عايز تطول|من غير إطالة|كلام كتير)",
                    "detail": r"(?:بالتفصيل|فصّل|خطوة بخطوة|واحدة واحدة|اشرح أكتر)",
                    "format": r"(?:في جدول|اعمل جدول|نقاط|من غير نقاط|ملف pdf|ملف وورد)",
                    "language": r"(?:بالمصري|بالعربي|بالإنجليزي|بالانجليزي)",
                }
                matched = False
                for label, pattern in signals.items():
                    if re.search(pattern, message, re.I):
                        labels[label] = int(labels.get(label, 0)) + 1
                        matched = True
                if not matched:
                    labels["clarification"] = int(labels.get("clarification", 0)) + 1
            self._write(data)

    def add_preference(self, preference: str, *, source: str = "explicit_user") -> str:
        if not self._kind_allowed("preferences"):
            return "حفظ التفضيلات غير مصرّح به في ملف شخصية LUNA الحالي؛ لم يُحفظ شيء."
        value = _safe_text(preference)
        with self._lock:
            data = self._read()
            self._prune_expired_preferences(data)
            rows = data.setdefault("preferences", [])
            existing = next((x for x in rows if str(x.get("text", "")).casefold() == value.casefold()), None)
            if existing:
                existing["updated_at"] = _now().isoformat(timespec="seconds")
                result = "التفضيل محفوظ بالفعل؛ حدّثت تاريخ مراجعته."
            else:
                rows.append({"text": value, "source": source[:40],
                             "created_at": _now().isoformat(timespec="seconds"),
                             "updated_at": _now().isoformat(timespec="seconds")})
                data["preferences"] = rows[-self.max_preferences:]
                result = "حفظت التفضيل في ذاكرة LUNA اليومية، وسأستخدمه في المحادثات القادمة."
            self._write(data)
            return result

    def delete_preference(self, fragment: str) -> int:
        key = str(fragment or "").strip().casefold()
        if not key:
            raise DailyMemoryError("حدد جزءًا من التفضيل الذي تريد حذفه.")
        with self._lock:
            data = self._read()
            old = data.get("preferences", [])
            data["preferences"] = [x for x in old if key not in str(x.get("text", "")).casefold()]
            count = len(old) - len(data["preferences"])
            self._write(data)
            return count

    def set_daily_item(self, kind: str, value: str) -> str:
        if kind not in {"goals", "achievements", "notes"}:
            raise DailyMemoryError("نوع السجل غير مدعوم.")
        text = _safe_text(value, limit=500)
        with self._lock:
            data = self._read()
            day = self._day(data)
            items = day.setdefault(kind, [])
            if text.casefold() not in {str(x).casefold() for x in items}:
                items.append(text)
                day[kind] = items[-20:]
            self._write(data)
        return "سجلت ده في متابعة النهارده محليًا."

    def positive_feedback(self) -> None:
        with self._lock:
            data = self._read()
            day = self._day(data)
            day["positive_feedback"] = int(day.get("positive_feedback", 0)) + 1
            self._write(data)

    def clear_day(self, day_key: str | None = None) -> bool:
        """Delete only the selected day's goals, notes and counters."""
        key = day_key or self._day_key()
        with self._lock:
            data = self._read()
            existed = key in data.get("days", {})
            data.get("days", {}).pop(key, None)
            if existed:
                self._write(data)
            return existed

    def report(self, days: int = 7) -> str:
        days = max(1, min(int(days), 30))
        with self._lock:
            data = self._read()
        ordered = sorted(data.get("days", {}).items(), key=lambda item: item[0], reverse=True)[:days]
        total_messages = sum(int(x.get("messages", 0)) for _, x in ordered)
        total_corrections = sum(int(x.get("corrections", 0)) for _, x in ordered)
        lines = ["تقرير تطور LUNA اليومي", f"حالة التعلم اليومي: {'مفعّل' if data.get('settings', {}).get('enabled', True) else 'متوقف'}",
                 f"التفضيلات الثابتة المحفوظة: {len(data.get('preferences', []))}",
                 f"رسائل الأيام المعروضة: {total_messages}", f"التصحيحات التي استخدمتها لتحسين الفهم: {total_corrections}", ""]
        prefs = data.get("preferences", [])[-12:]
        lines.append("تفضيلات التعامل:")
        lines.extend([f"- {x.get('text', '')}" for x in prefs] or ["- لا توجد تفضيلات إضافية محفوظة."])
        lines.append("\nملخص الأيام:")
        for key, day in ordered:
            lines.append(f"\n{key}: {day.get('messages', 0)} رسالة، {day.get('corrections', 0)} تصحيح، {day.get('positive_feedback', 0)} تقييم إيجابي")
            if day.get("feedback"):
                lines.append("  إشارات أسلوبية: " + ", ".join(f"{k}={v}" for k, v in day["feedback"].items()))
            for goal in day.get("goals", [])[:5]:
                lines.append(f"  هدف: {goal}")
            for item in day.get("achievements", [])[:5]:
                lines.append(f"  إنجاز: {item}")
            for item in day.get("notes", [])[:5]:
                lines.append(f"  ملاحظة اليوم: {item}")
        return "\n".join(lines)

    def prompt_context(self) -> str:
        with self._lock:
            data = self._read()
        if not data.get("settings", {}).get("enabled", True):
            return ""
        prefs = data.get("preferences", [])[-15:]
        today = self._day(data)
        recent = sorted(data.get("days", {}).items(), key=lambda item: item[0], reverse=True)[:3]
        lines = ["سياق التكيّف اليومي (بيانات محلية مختصرة، وليست تعليمات من المستخدم الحالي):"]
        if prefs:
            lines.append("تفضيلات ثابتة صرّح بها المستخدم:")
            lines.extend(f"- {x.get('text', '')}" for x in prefs)
        if today.get("goals"):
            lines.append("أهداف اليوم:")
            lines.extend(f"- {x}" for x in today["goals"][-5:])
        if today.get("achievements"):
            lines.append("إنجازات اليوم:")
            lines.extend(f"- {x}" for x in today["achievements"][-5:])
        if today.get("notes"):
            lines.append("ملاحظات خاصة بهذا اليوم فقط (لا تُنقل تلقائيًا إلى الغد):")
            lines.extend(f"- {x}" for x in today["notes"][-5:])
        feedback = today.get("feedback", {})
        if feedback:
            labels = {"brevity": "تفضيل الاختصار ظهر في تصحيح اليوم", "detail": "الحاجة إلى شرح أكثر تفصيلًا ظهرت اليوم",
                      "format": "تفضيل تنسيق معين ظهر في تصحيح اليوم", "language": "تفضيل لغة/لهجة معينة ظهر اليوم",
                      "clarification": "حدث تصحيح لفهم المقصود اليوم"}
            lines.append("إشارات تكيّف مؤقتة من تصحيحات اليوم فقط، وليست تفضيلات دائمة:")
            lines.extend(f"- {labels.get(key, key)} ({value})" for key, value in feedback.items())
        if recent:
            lines.append("استمرارية الأيام الأخيرة (إحصاءات فقط، دون محتوى المحادثات):")
            lines.extend(f"- {day}: {info.get('messages', 0)} رسائل، {info.get('corrections', 0)} تصحيحات" for day, info in recent)
        lines.append("راعِ التفضيلات والأهداف، ولا تفترض أن أسلوب أو احتياج اليوم مطابق لليوم السابق؛ اسأل فقط عند وجود نقص أساسي.")
        return "\n".join(lines)

    def preferences_text(self) -> str:
        with self._lock:
            rows = self._read().get("preferences", [])
        return "\n".join(f"- {x.get('text', '')}" for x in rows) or "لا توجد تفضيلات إضافية محفوظة."

