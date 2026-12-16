"""سياسة الاحتفاظ «الحذف الأسرع» — قرار المالك D-06/3 (2026-12-05).

النص المعتمد (سجل القرارات §5):
- سجلات الجلسات (logs/ + audit_log.jsonl + agent_runs.jsonl): حذف تلقائي بعد 7 أيام.
- تسجيلات جلسات التحكم (agent_logs/agent_*.jsonl): لا تعيش بعد إغلاق الجلسة —
  تُمحى عند إقلاع الجلسة الجديدة للتطبيق (تسجيلات التشغيل الحالي تبقى قابلة
  للمراجعة/إعادة التشغيل داخل الجلسة نفسها — F-002 يعمل أثناء الجلسة الحية).
- الذاكرة طويلة المدى (memory/chat_history/…): لا تُمحى إطلاقًا تلقائيًا —
  حذفها يدوي من المستخدم فقط (بنيةً: هذا الملف لا يلمس إلا logs/ وagent_logs/).

قواعد الأمان:
- تعمل فقط داخل جذري «logs/» و«agent_logs/» تحت جذر التطبيق (فحص resolve).
- أي سطر JSONL بلا طابع زمني قابل للقراءة يُبقى كما هو (فشل-محافظ، لا فقد بيانات).
- الدوال لا ترفع أبدًا — تجمع الأخطاء في التقرير.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_LOG_DAYS = 7  # قرار المالك D-06/3
_TS_KEYS = ("ts", "timestamp", "time", "date", "created_at", "started_at", "when")


def _is_stale(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False


def _parse_ts(value: Any, now: float) -> float | None:
    """حوّل قيمة طابع زمني إلى unix seconds؛ None إن تعذّر."""
    if isinstance(value, (int, float)) and value > 0:
        # unix seconds (أو milliseconds بحكم الحجم)
        return value / 1000.0 if value > 10**12 else float(value)
    if isinstance(value, str):
        s = value.strip()
        for cand in (s, s.replace("Z", "+00:00")):
            try:
                dt = datetime.fromisoformat(cand)
                if dt.tzinfo is None:
                    return dt.timestamp()
                return dt.timestamp()
            except ValueError:
                continue
        try:
            dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _entry_ts(entry: dict, now: float) -> float | None:
    for k in _TS_KEYS:
        if k in entry:
            ts = _parse_ts(entry[k], now)
            if ts is not None:
                return ts
    return None


def trim_jsonl(path: Path, days: int = DEFAULT_LOG_DAYS, now: float | None = None) -> dict:
    """قصّ ملف JSONL: يُبقى السطور الأحدث من N يومًا. الأسطر بلا طابع زمني تُبقى."""
    now = now if now is not None else time.time()
    cutoff = now - days * 86400
    report = {"file": path.name, "removed": 0, "kept": 0, "untouched_no_ts": 0, "errors": []}
    try:
        if not path.is_file():
            report["errors"].append("missing")
            return report
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        kept_lines: list[str] = []
        for ln in lines:
            if not ln.strip():
                continue
            try:
                entry = json.loads(ln)
            except ValueError:
                kept_lines.append(ln)  # سطر تالف يُبقى (لا فقد)
                report["kept"] += 1
                continue
            ts = _entry_ts(entry, now) if isinstance(entry, dict) else None
            if ts is None:
                kept_lines.append(ln)
                report["kept"] += 1
                report["untouched_no_ts"] += 1
            elif ts >= cutoff:
                kept_lines.append(ln)
                report["kept"] += 1
            else:
                report["removed"] += 1
        if report["removed"] and kept_lines != lines:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text("\n".join(kept_lines) + ("\n" if kept_lines else ""), encoding="utf-8")
            tmp.replace(path)
    except OSError as exc:
        report["errors"].append(str(exc))
    return report


def enforce_log_retention(base_dir: str | Path, days: int = DEFAULT_LOG_DAYS,
                          now: float | None = None) -> dict:
    """سجلات 7 أيام: ملفات logs/ الأقدم من N يوم تُحذف؛ JSONLs التراكمية تُقصّ سطرًا-سطرًا."""
    now = now if now is not None else time.time()
    cutoff = now - days * 86400
    base = Path(base_dir).resolve()
    report: dict[str, Any] = {"deleted_logs": [], "trimmed": [], "errors": []}
    logs_dir = base / "logs"
    if logs_dir.is_dir():
        for p in sorted(logs_dir.glob("*")):
            if not p.is_file():
                continue
            if _is_stale(p, cutoff):
                try:
                    p.unlink()
                    report["deleted_logs"].append(str(p.relative_to(base)))
                except OSError as exc:
                    report["errors"].append(str(exc))
    # JSONLs تراكمية خارج logs/: تُقصّ سطرًا-سطرًا (لا تُحذف كاملة)
    for rel in ("audit_log.jsonl", "agent_logs/agent_runs.jsonl"):
        p = base / rel
        if p.is_file():
            r = trim_jsonl(p, days=days, now=now)
            if r.get("removed") or r.get("errors"):
                report["trimmed"].append(r)
            report["errors"].extend(f"{rel}: {e}" for e in r.get("errors", []) if e != "missing")
    return report


def purge_closed_session_recordings(base_dir: str | Path,
                                    now: float | None = None) -> dict:
    """تسجيلات الجلسات المغلقة لا تعيش: تُحذف كل agent_*.jsonl الموجودة عند الإقلاع.

    تُستدعى مرة واحدة عند إقلاع التطبيق (قبل بدء أي جلسة تحكم جديدة) — كل ملف
    agent_*.jsonl موجود لحظتها هو تسجيل جلسة سابقة مغلقة.
    """
    now = now if now is not None else time.time()
    base = Path(base_dir).resolve()
    report: dict[str, Any] = {"purged": [], "errors": []}
    rec_dir = base / "agent_logs"
    if not rec_dir.is_dir():
        return report
    for p in sorted(rec_dir.glob("agent_*.jsonl")):
        if not p.is_file():
            continue
        if p.name == "agent_runs.jsonl":
            continue  # سجل تراكمي وليس تسجيل جلسة — يُقصّ بالطابع الزمني (enforce_log_retention)
        try:
            p.unlink()
            report["purged"].append(str(p.relative_to(base)))
        except OSError as exc:
            report["errors"].append(str(exc))
    return report


def startup_sweep(base_dir: str | Path, now: float | None = None) -> dict:
    """المسح الكامل عند الإقلاع: سجلات 7 أيام + محو تسجيلات الجلسات المغلقة.

    لا يرفع أبدًا — يُستدعى من install_excepthook عند الإقلاع.
    """
    try:
        out: dict[str, Any] = {"policy": "D-06/3 fast-deletion",
                               "log_days": DEFAULT_LOG_DAYS}
        out.update(enforce_log_retention(base_dir, now=now))
        rec = purge_closed_session_recordings(base_dir, now=now)
        out["purged_recordings"] = rec.get("purged", [])
        out["errors"] = list(out.get("errors", [])) + list(rec.get("errors", []))
        return out
    except Exception as exc:  # العزل الكامل عن الإقلاع
        return {"policy": "D-06/3 fast-deletion", "fatal": str(exc)}
