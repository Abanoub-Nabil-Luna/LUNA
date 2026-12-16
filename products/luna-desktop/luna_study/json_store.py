"""Bounded, atomic JSON storage for the local-first study workspace."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

_MAX_BYTES = 20 * 1024 * 1024
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def _safe(path: Path) -> None:
    if path.is_symlink():
        raise OSError("رفض مسار JSON لأنه رابط رمزي.")
    for parent in path.parents:
        if parent.exists() and parent.is_symlink():
            raise OSError("رفض مجلد أبوي لأنه رابط رمزي.")
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and parent.exists() and isjunction(parent):
            raise OSError("رفض مجلد أبوي لأنه Windows junction.")


def load_json(path: str | Path, default: Any = None) -> Any:
    target = Path(path).expanduser()
    _safe(target)
    if not target.exists():
        return default
    with _lock(target):
        try:
            if not target.is_file() or target.stat().st_size > _MAX_BYTES:
                raise ValueError("ملف JSON تجاوز الحد أو ليس ملفًا عاديًا.")
            return json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            try:
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                quarantine = target.with_name(target.name + ".corrupt-" + stamp)
                os.replace(target, quarantine)
            except OSError:
                pass
            return default


def save_json(path: str | Path, value: Any) -> None:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    _safe(target)
    encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    raw = encoded.encode("utf-8")
    if len(raw) > _MAX_BYTES:
        raise ValueError("بيانات JSON تجاوزت الحد الأقصى.")
    with _lock(target):
        fd, temporary = tempfile.mkstemp(prefix=".study-json-", suffix=".tmp", dir=str(target.parent))
        temp_path = Path(temporary)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            _safe(target)
            for attempt in range(4):
                try:
                    os.replace(temp_path, target)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    import time
                    time.sleep(0.05 * (attempt + 1))
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
