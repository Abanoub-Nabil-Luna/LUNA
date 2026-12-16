# -*- coding: utf-8 -*-
"""LOKY-173 — فهرس بحث دائم محلي (Local-first) لمكتبة الدراسة.

فكرة منتقاة من مشروع Study Assistant (Apache-2.0، مرجع أفكار لا نسخ كود):
فهرسة نصية دائمة بدل إعادة تقسيم كل المستندات عند كل بحث، مع تطبيع عربي
(همزات/تاء مربوطة/تشكيل) ودعم بادئات للأخطاء الإملائية، وحفظ رقم الصفحة
والاستشهاد مع كل مقطع. الفهرس كله محلي في study_data — لا يُرسل نص المستخدم
لأي خدمة خارجية.

إن لم تتوفر SQLite FTS5 في بيئة المستخدم يعيد available()False ويتولى
StudySuite خوارزميته الحالية (المسار الاحتياطي المختبر) دون أي كسر.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

_SCHEMA_VERSION = 2

# تطبيع عربي أخف من _norm الكامل: نحافظ على الكلمات لكن نوحّد الهمزات والتاء
# ونحذف التشكيل — فبحث «أحمد» يطابق «أَحْمَد» و«احمد»، و«مدرسة» تطابق «مدرسه».
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def normalize_arabic(text: str) -> str:
    value = str(text or "").casefold()
    value = _DIACRITICS.sub("", value)
    for old, new in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        value = value.replace(old, new)
    return value


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[^\W\d_]+|\w{2,}", normalize_arabic(text), flags=re.UNICODE)
    return [w for w in words if len(w) > 1]


def query_expression(query: str) -> str:
    """تعبير FTS5 آمن: كل كلمة بادئة (*) ومربوطة بـOR — بحث متسامح مع الإملاء.

    الكلمات القصيرة (حرفان مثل «في») تُستبعد: بادئتها تطابق في كل نص وتشوش
    النتائج بكلمات لا علاقة لها بالسؤال."""
    parts = [f'"{token.replace(chr(34), "")}"*' for token in _tokens(query) if len(token) >= 3][:12]
    return " OR ".join(parts) if parts else ""


class SearchIndex:
    """فهرس FTS5 دائم فوق مقاطع المصادر، بتحديث تزايدي ونسخة مخطط."""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self._lock = threading.RLock()
        self.available = False
        self.trigram_available = False
        self.last_error = ""
        try:
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            probe = self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='chunks_fts'").fetchall()
            missing = not probe
            if missing:
                self._create_schema()
            version = self._conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if version is None or int(version[0]) != _SCHEMA_VERSION:
                self.rebuild_all([])  # مخطط أقدم: إعادة بناء فارغة، النص الأصلي في sources.json
            self.available = True
        except sqlite3.Error as exc:
            self.last_error = f"sqlite: {exc}"
            self.available = False

    def _create_schema(self) -> None:
        with self._lock:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS chunks (
                    kind TEXT NOT NULL DEFAULT 'source',
                    source_id TEXT NOT NULL,
                    chunk_no INTEGER NOT NULL,
                    page INTEGER,
                    text TEXT NOT NULL,
                    PRIMARY KEY (kind, source_id, chunk_no));
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    text, kind UNINDEXED, source_id UNINDEXED, chunk_no UNINDEXED, page UNINDEXED);
            """)
            # طبقة fuzzy اختيارية: trigram يطابق أجزاء الكلمات (سوابق مثل «وال»
            # وأخطاء داخلية) التي لا تغطيها مطابقة البادئة. إن لم تتوفر في نسخة
            # SQLite القديمة يعمل الفهرس الأساسي دونها.
            try:
                self._conn.execute(
                    "CREATE VIRTUAL TABLE chunks_tri USING fts5("
                    "text, kind UNINDEXED, source_id UNINDEXED, chunk_no UNINDEXED, page UNINDEXED, "
                    "tokenize='trigram')")
                self.trigram_available = True
            except sqlite3.Error:
                self.trigram_available = False
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(_SCHEMA_VERSION),))
            self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except sqlite3.Error:
            pass

    def index_source(self, source_id: str, chunks: Iterable[dict[str, Any]],
                     content_hash: str = "", kind: str = "source") -> int:
        """فهرسة مقاطع كيان واحد (مصدر/ملاحظة/جلسة معلّم) تزايديًا بدفعة واحدة."""
        kind = str(kind or "source")
        rows = [(kind, str(source_id), int(c.get("chunk", 0)), c.get("page"),
                 normalize_arabic(str(c.get("text", ""))))
                for c in chunks if str(c.get("text", "")).strip()]
        fts_rows = [(text, kd, sid, no, page) for (kd, sid, no, page, text) in rows]
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                for table in ("chunks", "chunks_fts") + (("chunks_tri",) if self.trigram_available else ()):
                    self._conn.execute(f"DELETE FROM {table} WHERE kind=? AND source_id=?", (kind, str(source_id)))
                self._conn.executemany(
                    "INSERT INTO chunks (kind, source_id, chunk_no, page, text) VALUES (?,?,?,?,?)", rows)
                self._conn.executemany(
                    "INSERT INTO chunks_fts (text, kind, source_id, chunk_no, page) VALUES (?,?,?,?,?)", fts_rows)
                if self.trigram_available:
                    self._conn.executemany(
                        "INSERT INTO chunks_tri (text, kind, source_id, chunk_no, page) VALUES (?,?,?,?,?)", fts_rows)
                self._conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    (f"hash:{kind}:{source_id}", content_hash))
                self._conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    (f"indexed_at:{kind}:{source_id}", datetime.now(timezone.utc).isoformat(timespec="seconds")))
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise
        return len(rows)

    def remove_source(self, source_id: str, kind: str = "source") -> None:
        with self._lock:
            for table in ("chunks", "chunks_fts") + (("chunks_tri",) if self.trigram_available else ()):
                self._conn.execute(f"DELETE FROM {table} WHERE kind=? AND source_id=?", (str(kind), str(source_id)))
            self._conn.execute("DELETE FROM meta WHERE key=?", (f"hash:{kind}:{source_id}",))
            self._conn.execute("DELETE FROM meta WHERE key=?", (f"indexed_at:{kind}:{source_id}",))
            self._conn.commit()

    def content_hash(self, source_id: str, kind: str = "source") -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key=?",
                                 (f"hash:{kind}:{source_id}",)).fetchone()
        return row[0] if row else None

    def indexed_source_count(self) -> int:
        row = self._conn.execute(
            "SELECT COUNT(DISTINCT source_id) FROM chunks WHERE kind='source'").fetchone()
        return int(row[0]) if row else 0

    @staticmethod
    def _fuzzy_expression(query: str) -> str:
        """أجزاء كلمات للطبقة trigram: الكلمة القصيرة (أقل من 8 أحرف) تُستخدم
        كما هي — الـtrigram يطابق الأجزاء داخليًا أصلًا، وتقطيعها لشرائح قصيرة
        («وتن» من «نيوتن») يشوش النتائج بكلمات لا علاقة لها. الكلمات الطويلة
        (المركبة مثل «والاستطالة») فقط تُقسم لشرائح 5 أحرف تغطي بدايتها ووسطها
        ونهايتها للأخطاء الداخلية."""
        parts = []
        for token in _tokens(query)[:8]:
            if len(token) < 4:
                continue
            if len(token) < 8:
                parts.append(f'"{token}"')
                continue
            slices = {token[0:5], token[2:7], token[-5:]}
            parts.extend(f'"{s}"' for s in slices if len(s) >= 4)
        return " OR ".join(dict.fromkeys(parts))

    def search(self, query: str, limit: int = 6,
               source_ids: set[str] | None = None,
               kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        """بحث هجين محلي بدمج RRF لثلاث إشارات مرتبة:
        1) مطابقة الكلمات/البادئات (BM25) — الإشارة الأساسية.
        2) الطبقة الضبابية trigram (أجزاء الكلمات والأخطاء الداخلية).
        3) العبارة الحرفية الكاملة (اقتباس دقيق من سؤال المستخدم).

        kinds يقصّر النتائج على نوع كيان (مصدر/ملاحظة/جلسة معلّم) — بلا
        قيمة يبحث في المصادر فقط حفاظًا على سلوك البحث الحالي."""
        expression = query_expression(query)
        if not expression:
            return []
        scope = source_ids if (source_ids is not None and source_ids) else None
        if source_ids is not None and not source_ids:
            return []
        kind_list = tuple(kinds) if kinds else ("source",)
        phrase = normalize_arabic(query).strip()
        phrase = phrase if len(phrase) >= 8 else ""
        signals: list[list[dict[str, Any]]] = []
        for table, expr in (("chunks_fts", expression),
                            ("chunks_tri", self._fuzzy_expression(query) if self.trigram_available else "")):
            if not expr:
                continue
            rows = self._match(table, expr, scope, max(1, min(int(limit), 12)), kind_list)
            if rows:
                signals.append(rows)
        if phrase:
            rows = self._phrase_hits(phrase, scope, max(1, min(int(limit), 12)), kind_list)
            if rows:
                signals.append(rows)
        if not signals:
            return []
        k = 60.0
        fused: dict[tuple[str, int], dict[str, Any]] = {}
        for rows in signals:
            for rank, row in enumerate(rows):
                key = (row["source_id"], row["chunk"])
                entry = fused.setdefault(key, {**row, "score": 0.0, "signals": []})
                entry["score"] = round(entry["score"] + 1.0 / (k + rank + 1), 6)
                if row.get("fuzzy") and "fuzzy" not in entry["signals"]:
                    entry["signals"].append("fuzzy")
                if row.get("phrase") and "phrase" not in entry["signals"]:
                    entry["signals"].append("phrase")
        merged = sorted(fused.values(), key=lambda x: -x["score"])
        return merged[:max(1, min(int(limit), 12))]

    def _match(self, table: str, expression: str, scope: set[str] | None,
               limit: int, kinds: tuple[str, ...] = ("source",)) -> list[dict[str, Any]]:
        sql = (f"SELECT source_id, chunk_no, page, text, bm25({table}) AS rank "
               f"FROM {table} WHERE {table} MATCH ? AND kind IN "
               f"({','.join('?' for _ in kinds)})")
        params: list[Any] = [expression, *kinds]
        if scope is not None:
            placeholders = ",".join("?" for _ in scope)
            sql += f" AND source_id IN ({placeholders})"
            params.extend(scope)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        try:
            with self._lock:
                rows = self._conn.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            self.last_error = f"sqlite: {exc}"
            return []
        return [{"source_id": row["source_id"], "chunk": row["chunk_no"],
                 "page": row["page"], "text": row["text"],
                 "score": round(-float(row["rank"]), 4), "fuzzy": table == "chunks_tri"}
                for row in rows]

    def _phrase_hits(self, phrase: str, scope: set[str] | None,
                     limit: int, kinds: tuple[str, ...] = ("source",)) -> list[dict[str, Any]]:
        """اقتباس حرفي من النص المطبّع — إشارة دقة لا استدلال: وجود العبارة
        كما هي في المقطع يستحق ترتيبًا في الدمج."""
        sql = (f"SELECT source_id, chunk_no, page, text FROM chunks WHERE text LIKE ? "
               f"AND kind IN ({','.join('?' for _ in kinds)})")
        params: list[Any] = [f"%{phrase}%", *kinds]
        if scope is not None:
            placeholders = ",".join("?" for _ in scope)
            sql += f" AND source_id IN ({placeholders})"
            params.extend(scope)
        sql += " LIMIT ?"
        params.append(limit)
        try:
            with self._lock:
                rows = self._conn.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            self.last_error = f"sqlite: {exc}"
            return []
        return [{"source_id": row["source_id"], "chunk": row["chunk_no"],
                 "page": row["page"], "text": row["text"], "score": 1.0,
                 "fuzzy": False, "phrase": True}
                for row in rows]

    def rebuild_all(self, sources: Iterable[dict[str, Any]]) -> None:
        """إعادة بناء كامل (بعد تلف أو تغيّر المخطط) — النص الأصلي محفوظ في sources.json."""
        with self._lock:
            self._conn.executescript("DELETE FROM chunks; DELETE FROM chunks_fts;")
            if self.trigram_available:
                self._conn.execute("DELETE FROM chunks_tri")
            self._conn.execute("DELETE FROM meta WHERE key LIKE 'hash:%' OR key LIKE 'indexed_at:%'")
            self._conn.commit()


__all__ = ["SearchIndex", "normalize_arabic", "query_expression"]
