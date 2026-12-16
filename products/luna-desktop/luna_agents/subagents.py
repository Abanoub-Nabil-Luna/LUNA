"""Catalog feature: LOKY-101 (مجتمع العقول المتخصصة).

Bounded, explicit subagent task lifecycle for LUNA.

Adapted from the reviewed Hermes Agent and Holix lifecycle patterns, but owned by
VEIO and deliberately narrower: no autonomous background execution, shell/tools,
child spawning, worktree access, or automatic resume. A task runs only after an
explicit tool call and confirmation, through the one existing LUNA orchestrator.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .safety import sanitize_log_text


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TASKS_PATH = PROJECT_ROOT / "data" / "state" / "subagent_tasks.json"
VALID_STATES = {"queued", "running", "completed", "failed", "interrupted", "cancelled"}
RUNNABLE_STATES = {"queued", "failed", "interrupted"}
MAX_TASKS = 100
MAX_ATTEMPTS = 3
MAX_TASK_CHARS = 8_000
MAX_CONTEXT_CHARS = 5_000
MAX_RESULT_CHARS = 10_000


class SubagentTaskError(ValueError):
    """A task request violates the bounded VEIO lifecycle contract."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    # Reuse LUNA's existing credential redaction before any persistent write.
    return sanitize_log_text(text)[:limit]


def _task_id(value: Any) -> str:
    result = str(value or "").strip()
    if not re.fullmatch(r"sub-[0-9a-f]{32}", result):
        raise SubagentTaskError("معرّف المهمة غير صالح.")
    return result


class LunaSubagentManager:
    """Persistent queue/record manager; execution is always explicit and foregrounded."""

    def __init__(
        self,
        tasks_path: str | Path | None = None,
        orchestrator: Any = None,
        max_tasks: int = MAX_TASKS,
        max_attempts: int = MAX_ATTEMPTS,
    ):
        self.tasks_path = Path(tasks_path or DEFAULT_TASKS_PATH).expanduser()
        self.orchestrator = orchestrator
        self.max_tasks = max(10, min(int(max_tasks), 500))
        self.max_attempts = max(1, min(int(max_attempts), 5))
        self._lock = threading.RLock()
        self._tasks: list[dict[str, Any]] = self._load()

    def bind_orchestrator(self, orchestrator: Any) -> None:
        """Bind the single orchestrator already owned by main.py."""
        self.orchestrator = orchestrator

    def _load(self) -> list[dict[str, Any]]:
        try:
            if self.tasks_path.is_symlink():
                return []
            if not self.tasks_path.is_file():
                return []
            if self.tasks_path.stat().st_size > 2 * 1024 * 1024:
                return []
            payload = json.loads(self.tasks_path.read_text(encoding="utf-8"))
            rows = payload.get("tasks", []) if isinstance(payload, dict) else []
            if not isinstance(rows, list):
                return []
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            return []

        loaded: list[dict[str, Any]] = []
        changed = False
        for raw in rows[-self.max_tasks:]:
            if not isinstance(raw, dict):
                changed = True
                continue
            try:
                task_id = _task_id(raw.get("id"))
                role = str(raw.get("role", "")).strip()
                task = _safe_text(raw.get("task"), MAX_TASK_CHARS)
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", role) or not task:
                    raise ValueError("invalid row")
                status = str(raw.get("status", "queued"))
                if status not in VALID_STATES:
                    raise ValueError("invalid status")
                attempts = max(0, min(int(raw.get("attempts", 0)), self.max_attempts))
                row = {
                    "id": task_id,
                    "role": role,
                    "task": task,
                    "context": _safe_text(raw.get("context"), MAX_CONTEXT_CHARS),
                    "status": status,
                    "attempts": attempts,
                    "created_at": str(raw.get("created_at") or _now())[:80],
                    "updated_at": str(raw.get("updated_at") or _now())[:80],
                    "started_at": str(raw.get("started_at") or "")[:80],
                    "finished_at": str(raw.get("finished_at") or "")[:80],
                    "result": _safe_text(raw.get("result"), MAX_RESULT_CHARS),
                    "error": str(raw.get("error") or "")[:80],
                }
                if row["status"] == "running":
                    # Never resume a potentially duplicate model call after a crash.
                    row["status"] = "interrupted"
                    row["error"] = "ProcessInterrupted"
                    row["finished_at"] = _now()
                    row["updated_at"] = row["finished_at"]
                    changed = True
                loaded.append(row)
            except (SubagentTaskError, TypeError, ValueError):
                changed = True
        if changed:
            self._tasks = loaded
            try:
                with self._lock:
                    self._save_locked()
            except OSError:
                pass
        return loaded

    def _save_locked(self) -> None:
        self.tasks_path.parent.mkdir(parents=True, exist_ok=True)
        if self.tasks_path.is_symlink():
            raise OSError("Refusing to replace a symbolic-link task store.")
        fd, name = tempfile.mkstemp(
            prefix=".subagent_tasks_", suffix=".tmp", dir=str(self.tasks_path.parent)
        )
        temp_path = Path(name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                json.dump({"version": 1, "tasks": self._tasks}, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.tasks_path)
            if os.name != "nt":
                try:
                    os.chmod(self.tasks_path, 0o600)
                except OSError:
                    pass
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _find_locked(self, task_id: str) -> dict[str, Any]:
        key = _task_id(task_id)
        row = next((item for item in self._tasks if item["id"] == key), None)
        if row is None:
            raise SubagentTaskError("المهمة غير موجودة.")
        return row

    def _prune_locked(self) -> None:
        while len(self._tasks) > self.max_tasks:
            index = next(
                (i for i, row in enumerate(self._tasks)
                 if row["status"] in {"completed", "failed", "interrupted", "cancelled"}),
                None,
            )
            if index is None:
                raise SubagentTaskError("قائمة المهام ممتلئة؛ لا يمكن حذف مهمة نشطة تلقائيًا.")
            self._tasks.pop(index)

    @staticmethod
    def _summary(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "role": row["role"],
            "status": row["status"],
            "attempts": row["attempts"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "error": row["error"],
        }

    def create(self, role: str, task: str, context: str = "") -> dict[str, Any]:
        from .orchestrator import AGENTS

        role = str(role or "").strip()
        if role not in AGENTS or role == "verifier":
            raise SubagentTaskError("الدور غير معروف أو غير متاح كوكيل فرعي.")
        task_text = _safe_text(task, MAX_TASK_CHARS)
        context_text = _safe_text(context, MAX_CONTEXT_CHARS)
        if not task_text:
            raise SubagentTaskError("اكتب مهمة من 1 إلى 8000 حرف.")
        if len(str(task or "").strip()) > MAX_TASK_CHARS:
            raise SubagentTaskError("المهمة أطول من الحد المسموح.")
        if len(str(context or "")) > MAX_CONTEXT_CHARS:
            raise SubagentTaskError("السياق أطول من الحد المسموح.")

        now = _now()
        row = {
            "id": "sub-" + uuid.uuid4().hex,
            "role": role,
            "task": task_text,
            "context": context_text,
            "status": "queued",
            "attempts": 0,
            "created_at": now,
            "updated_at": now,
            "started_at": "",
            "finished_at": "",
            "result": "",
            "error": "",
        }
        with self._lock:
            previous = list(self._tasks)
            self._tasks.append(row)
            try:
                self._prune_locked()
                self._save_locked()
            except Exception:
                self._tasks = previous
                raise
        return self._summary(row)

    def run(self, task_id: str) -> dict[str, Any]:
        if self.orchestrator is None:
            raise SubagentTaskError("منسق الوكلاء غير متصل.")
        with self._lock:
            row = self._find_locked(task_id)
            if row["status"] not in RUNNABLE_STATES:
                raise SubagentTaskError("المهمة ليست في حالة تسمح بالتشغيل أو الاستئناف.")
            if row["attempts"] >= self.max_attempts:
                raise SubagentTaskError("وصلت المهمة إلى الحد الأقصى من المحاولات.")
            previous = dict(row)
            row["status"] = "running"
            row["attempts"] += 1
            row["started_at"] = _now()
            row["finished_at"] = ""
            row["updated_at"] = row["started_at"]
            row["error"] = ""
            try:
                self._save_locked()
            except Exception:
                row.clear()
                row.update(previous)
                raise
            role, task, context = row["role"], row["task"], row["context"]
            key = row["id"]

        result = ""
        error = ""
        try:
            result = _safe_text(self.orchestrator.run_agent(role, task, context), MAX_RESULT_CHARS)
            if not result:
                error = "EmptyResponse"
        except Exception as exc:  # Store only the exception type; messages may contain user data.
            error = type(exc).__name__[:80]

        with self._lock:
            current = self._find_locked(key)
            previous = dict(current)
            current["result"] = result
            current["error"] = error
            current["status"] = "completed" if result and not error else "failed"
            current["finished_at"] = _now()
            current["updated_at"] = current["finished_at"]
            try:
                self._save_locked()
            except Exception:
                current.clear()
                current.update(previous)
                raise
            return self.get(key)

    def cancel(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._find_locked(task_id)
            if row["status"] != "queued":
                return {
                    "id": row["id"],
                    "cancelled": False,
                    "reason": "يمكن إلغاء المهمة قبل تشغيلها فقط؛ لا يدعم مزود النموذج إيقاف الطلب الجاري.",
                    "status": row["status"],
                }
            previous = dict(row)
            row["status"] = "cancelled"
            row["updated_at"] = _now()
            row["finished_at"] = row["updated_at"]
            try:
                self._save_locked()
            except Exception:
                row.clear()
                row.update(previous)
                raise
            return {"id": row["id"], "cancelled": True, "status": row["status"]}

    def list(self, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        with self._lock:
            rows = [self._summary(row) for row in self._tasks[-limit:]]
        return list(reversed(rows))

    def get(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            row = dict(self._find_locked(task_id))
        return row

