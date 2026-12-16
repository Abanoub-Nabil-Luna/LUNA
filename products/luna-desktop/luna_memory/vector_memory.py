# -*- coding: utf-8 -*-
"""ذاكرة متجهية محلية اختيارية — FastEmbed + sqlite-vec فوق SQLite.

القواعد:
- لا تنزيل أوزان تلقائيًا: يتطلب LOKY_VECTOR_EMBED_MODEL_PATH إلى مجلد ONNX محلي.
- اختيار صريح: الاسترجاع المعجمي الحالي يبقى هو الافتراضي حتى يُنشأ هذا الفهرس.
- بيانات المستخدم تبقى في ملف SQLite محلي واحد ولا تغادر الجهاز.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading


class VectorMemoryError(RuntimeError):
    """خطأ في فهرس الذاكرة المتجهية."""


def is_available() -> tuple[bool, str]:
    """هل حزم fastembed وsqlite-vec مثبتة؟ (بدون أي تحميل نماذج)"""
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False, 'fastembed غير مثبت (requirements-optional.txt).'
    try:
        import sqlite_vec  # noqa: F401
    except ImportError:
        return False, 'sqlite-vec غير مثبت (requirements-optional.txt).'
    return True, ''


class VectorMemoryIndex:
    """فهرس متجهي محلي بسيط فوق SQLite."""

    def __init__(self, db_path: str):
        self._db_path = str(db_path or '').strip()
        if not self._db_path:
            raise ValueError('مسار قاعدة بيانات الذاكرة المتجهية مطلوب.')
        if not os.getenv('LOKY_VECTOR_EMBED_MODEL_PATH', '').strip():
            raise VectorMemoryError(
                'الذاكرة المتجهية اختيارية ويتطلب LOKY_VECTOR_EMBED_MODEL_PATH إلى مجلد '
                'نموذج ONNX محلي. لا تنزيل تلقائي ولا معرفات Hugging Face بعيدة.'
            )
        self._model = None
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def _embedder(self):
        if self._model is None:
            ok, reason = is_available()
            if not ok:
                raise VectorMemoryError(reason)
            from fastembed import TextEmbedding

            model_dir = os.getenv('LOKY_VECTOR_EMBED_MODEL_PATH', '').strip()
            model_name = os.getenv('LOKY_VECTOR_EMBED_MODEL', 'BAAI/bge-small-en-v1.5').strip()
            try:
                self._model = TextEmbedding(model_name=model_name, specific_model_path=model_dir)
            except Exception as exc:
                raise VectorMemoryError(f'تعذر تحميل نموذج التضمين المحلي: {type(exc).__name__}') from exc
        return self._model

    def _ensure_db(self):
        if self._conn is not None:
            return self._conn
        try:
            import sqlite_vec
        except ImportError as exc:
            raise VectorMemoryError('sqlite-vec غير مثبت (requirements-optional.txt).') from exc
        conn = sqlite3.connect(self._db_path)
        try:
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
        except Exception as exc:
            conn.close()
            raise VectorMemoryError(f'تعذر تحميل امتداد sqlite-vec: {type(exc).__name__}') from exc
        conn.execute(
            'CREATE TABLE IF NOT EXISTS vector_memory ('
            ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
            ' text TEXT NOT NULL,'
            ' meta TEXT NOT NULL DEFAULT "{}",'
            ' embedding BLOB NOT NULL)'
        )
        conn.commit()
        self._conn = conn
        return conn

    def add(self, texts: list[str], metas: list[dict] | None = None) -> int:
        """تضمين وإضافة نصوص — يرجع عدد العناصر المضافة."""
        texts = [str(t or '').strip() for t in (texts or [])]
        texts = [t for t in texts if t]
        if not texts:
            return 0
        metas = list(metas or [])
        with self._lock:
            model = self._embedder()
            conn = self._ensure_db()
            vectors = list(model.embed(texts))
            rows = []
            for i, vec in enumerate(vectors):
                meta = metas[i] if i < len(metas) and isinstance(metas[i], dict) else {}
                rows.append((texts[i], json.dumps(meta, ensure_ascii=False), vec.astype('float32').tobytes()))
            conn.executemany('INSERT INTO vector_memory (text, meta, embedding) VALUES (?, ?, ?)', rows)
            conn.commit()
            return len(rows)

    def search(self, query: str, k: int = 5) -> list[dict]:
        """أقرب k نتيجة دلاليًا — بلا أي اتصال شبكة."""
        query = str(query or '').strip()
        if not query:
            return []
        with self._lock:
            model = self._embedder()
            conn = self._ensure_db()
            qvec = next(iter(model.embed([query])))
            blob = qvec.astype('float32').tobytes()
            try:
                cur = conn.execute(
                    'SELECT text, meta, distance FROM vector_memory '
                    'WHERE embedding MATCH ? AND k = ? ORDER BY distance LIMIT ?',
                    (blob, max(1, int(k)), max(1, int(k))),
                )
                rows = cur.fetchall()
            except Exception:
                cur = conn.execute(
                    'SELECT text, meta, distance FROM vector_memory '
                    'WHERE embedding MATCH ? ORDER BY distance LIMIT ?',
                    (blob, max(1, int(k))),
                )
                rows = cur.fetchall()
            out = []
            for text, meta, distance in rows:
                try:
                    meta_obj = json.loads(meta) if isinstance(meta, (str, bytes)) else {}
                except ValueError:
                    meta_obj = {}
                out.append({'text': text, 'meta': meta_obj, 'distance': float(distance)})
            return out

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None


def build_memory_backend(db_path: str = ''):
    """محرك ذاكرة موحّد: الافتراضي الفهرس المتجهي المحلي، أو mem0/graphiti عند الطلب الصريح.

    LOKY_MEMORY_BACKEND=mem0 يُفعّل طبقة mem0 الاختيارية (Apache-2.0) بإعداد محلي
    صارم بلا شبكة؛ LOKY_MEMORY_BACKEND=graphiti يُفعّل الذاكرة الزمنية الاختيارية
    (graphiti — Apache-2.0) فوق Neo4j صريح عبر LOKY_GRAPHITI_*؛ أي قيمة أخرى تعيد
    الفهرس المتجهي المحلي كما هو.
    """
    backend = os.getenv('LOKY_MEMORY_BACKEND', '').strip().lower()
    if backend == 'mem0':
        from .memory_mem0 import Mem0Memory
        return Mem0Memory()
    if backend == 'graphiti':
        from .memory_graphiti import GraphitiMemory
        return GraphitiMemory()
    path = str(db_path or '').strip() or os.getenv('LOKY_VECTOR_DB_PATH', '').strip() \
        or os.path.join(os.path.expanduser('~'), '.veio', 'vector_memory.sqlite')
    return VectorMemoryIndex(path)
