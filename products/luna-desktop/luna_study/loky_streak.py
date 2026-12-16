"""Study streak: counts consecutive days with at least one study action (no dependencies)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path


class StudyStreak:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _load(self) -> dict[str, int]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            days = data.get("days", {}) if isinstance(data, dict) else {}
            return {str(k): int(v) for k, v in days.items()}
        except Exception:  # noqa: BLE001 - corrupt/missing file just means "no history"
            return {}

    def record(self, when: date | None = None, count: int = 1) -> None:
        day = (when or datetime.now().date()).isoformat()
        days = self._load()
        days[day] = days.get(day, 0) + max(1, int(count))
        keep = dict(sorted(days.items())[-800:])
        tmp = self.path.with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"days": keep}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def summary(self, today: date | None = None) -> dict:
        today = today or datetime.now().date()
        days = {date.fromisoformat(k): v for k, v in self._load().items() if _valid(k)}
        cursor = today if today in days else today - timedelta(days=1)  # streak stays alive until midnight
        current = 0
        while cursor in days:
            current += 1
            cursor -= timedelta(days=1)
        best, run, prev = 0, 0, None
        for d in sorted(days):
            run = run + 1 if prev is not None and d - prev == timedelta(days=1) else 1
            best, prev = max(best, run), d
        week = sum(v for d, v in days.items() if 0 <= (today - d).days < 7)
        return {"current": current, "best": best, "studied_today": today in days,
                "today_count": days.get(today, 0), "week_count": week, "total_days": len(days)}

    def text(self, today: date | None = None) -> str:
        s = self.summary(today)
        if not s["total_days"]:
            return "لسه ما بدأتش سلسلة. راجع بطاقة واحدة النهارده وهتبدأ! 🔥"
        lines = [f"🔥 سلسلتك الحالية: {s['current']} يوم متتالي", f"🏆 أطول سلسلة: {s['best']} يوم",
                 f"📅 النهارده: {'ذاكرت ✅ (' + str(s['today_count']) + ' عملية)' if s['studied_today'] else 'لسه ما ذاكرتش ⏳'}",
                 f"📈 آخر 7 أيام: {s['week_count']} عملية مراجعة"]
        if not s["studied_today"] and s["current"]:
            lines.append(f"راجع بطاقة واحدة قبل نص الليل عشان متخسرش سلسلة الـ {s['current']} يوم.")
        return "\n".join(lines)


def _valid(text: str) -> bool:
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        return False
