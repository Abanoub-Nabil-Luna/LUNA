# -*- coding: utf-8 -*-
"""لقطة موحدة لبيانات الدراسة في ملف SQLite واحد — مع استعادة مُتحقَّقة.

المواصفة (قسم 12): فحص إمكانية SQLite كطبقة تخزين موحدة — دون ترحيل بيانات
الاستخدام الحي. هذه الوحدة إثبات قابلية مقيسة: تُصدّر كل ملفات الدراسة JSON في
قاعدة SQLite واحدة (جدول لكل ملف + meta ببصمات sha256 وعدد الصفوف)، وتستعيدها
بالتحقق من كل بصمة قبل الكتابة — أي ملف تالف أو ناقص يُرفض ويُترك التخزين كما هو.
البيانات الحية تبقى JSON؛ SQLite هنا نسخة موحدة قابلة للاستعادة، لا استبدال.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


class SnapshotError(RuntimeError):
    """Raised when a snapshot cannot be created or restored safely."""


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def create_snapshot(json_paths: dict[str, Path], target: str | Path) -> dict[str, Any]:
    """تصدير كل ملفات الدراسة إلى قاعدة SQLite واحدة بكتابة ذرية.

    يعيد ملخصًا بعدد الملفات والصفوف والحجم والزمن. أي ملف JSON تالف يُرفض
    قبل بدء الكتابة — فلا تنشئ قاعدة ناقصة أبدًا.
    """
    started = time.perf_counter()
    target = Path(target).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    contents: dict[str, list[dict[str, Any]]] = {}
    for name, path in json_paths.items():
        if not path.exists():
            contents[name] = []
            continue
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SnapshotError(f"ملف {name} تالف — أصلحه أو استعده من النسخ الاحتياطية قبل اللقطة: {exc}") from None
        if not isinstance(rows, list):
            raise SnapshotError(f"ملف {name} ليس قائمة صفوف — رفض اللقطة صونًا للبيانات.")
        contents[name] = rows
    total_rows = sum(len(rows) for rows in contents.values())
    fd, tmp_name = tempfile.mkstemp(prefix="snapshot_", suffix=".sqlite", dir=str(target.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        conn = sqlite3.connect(tmp)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute("CREATE TABLE data (file TEXT NOT NULL, row_index INTEGER NOT NULL,"
                         " payload TEXT NOT NULL, PRIMARY KEY (file, row_index))")
            for name, rows in contents.items():
                digest = _sha256_bytes(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8"))
                conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                             (f"sha256:{name}", digest))
                conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                             (f"rows:{name}", str(len(rows))))
                conn.executemany("INSERT INTO data (file, row_index, payload) VALUES (?, ?, ?)",
                                 [(name, i, json.dumps(row, ensure_ascii=False))
                                  for i, row in enumerate(rows)])
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                         ("schema_version", str(SCHEMA_VERSION)))
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                         ("files", json.dumps(sorted(contents), ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    elapsed = round((time.perf_counter() - started) * 1000.0, 1)
    return {"path": str(target), "files": len(contents), "rows": total_rows,
            "size_bytes": target.stat().st_size, "elapsed_ms": elapsed,
            "schema_version": SCHEMA_VERSION}


def _meta_map(conn: sqlite3.Connection) -> dict[str, str]:
    return {k: v for k, v in conn.execute("SELECT key, value FROM meta")}


def restore_snapshot(snapshot_path: str | Path, json_paths: dict[str, Path]) -> dict[str, Any]:
    """استعادة كل ملفات الدراسة من لقطة موحدة — بالتحقق من كل بصمة قبل أي كتابة.

    أي اختلاف بصمة أو ملف ناقص أو إصدار مخطط مختلف يُرفض ويُترك ملفات JSON
    الحية كما هي — الاستعادة كلها أو لا شيء.
    """
    started = time.perf_counter()
    snapshot_path = Path(snapshot_path).expanduser().resolve()
    if not snapshot_path.is_file():
        raise SnapshotError("ملف اللقطة غير موجود.")
    conn = sqlite3.connect(snapshot_path)
    try:
        meta = _meta_map(conn)
        if meta.get("schema_version") != str(SCHEMA_VERSION):
            raise SnapshotError(f"إصدار مخطط اللقطة غير مدعوم: {meta.get('schema_version')}")
        snapshot_files = json.loads(meta.get("files", "[]"))
        missing = [name for name in snapshot_files if f"sha256:{name}" not in meta]
        if missing:
            raise SnapshotError(f"اللقطة ناقصة بصمات الملفات: {', '.join(missing)}")
        restored: dict[str, list[dict[str, Any]]] = {}
        for name in snapshot_files:
            rows = [json.loads(payload) for (payload,) in
                    conn.execute("SELECT payload FROM data WHERE file = ? ORDER BY row_index", (name,))]
            digest = _sha256_bytes(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            if digest != meta[f"sha256:{name}"]:
                raise SnapshotError(f"بصمة {name} لا تطابق — اللقطة تالفة، رفض الاستعادة.")
            if len(rows) != int(meta.get(f"rows:{name}", -1)):
                raise SnapshotError(f"عدد صفوف {name} لا يطابق meta — رفض الاستعادة.")
            restored[name] = rows
        for name, rows in restored.items():
            path = json_paths.get(name)
            if path is None:
                raise SnapshotError(f"اللقطة تحوي ملفًا غير معروف لهذا الإصدار: {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + f".restore-{os.getpid()}")
            tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, path)
    finally:
        conn.close()
    elapsed = round((time.perf_counter() - started) * 1000.0, 1)
    return {"restored_files": len(restored), "rows": sum(len(r) for r in restored.values()),
            "elapsed_ms": elapsed}


def verify_snapshot(snapshot_path: str | Path) -> dict[str, Any]:
    """فحص سلامة لقطة بلا استعادة: بصمات الصفوف الفعلية مقابل meta."""
    snapshot_path = Path(snapshot_path).expanduser().resolve()
    if not snapshot_path.is_file():
        raise SnapshotError("ملف اللقطة غير موجود.")
    conn = sqlite3.connect(snapshot_path)
    try:
        meta = _meta_map(conn)
        files = json.loads(meta.get("files", "[]"))
        for name in files:
            rows = [json.loads(payload) for (payload,) in
                    conn.execute("SELECT payload FROM data WHERE file = ? ORDER BY row_index", (name,))]
            digest = _sha256_bytes(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            if digest != meta.get(f"sha256:{name}"):
                return {"ok": False, "bad_file": name, "files": len(files)}
        return {"ok": True, "files": len(files),
                "rows": sum(int(meta.get(f"rows:{n}", 0)) for n in files)}
    finally:
        conn.close()
