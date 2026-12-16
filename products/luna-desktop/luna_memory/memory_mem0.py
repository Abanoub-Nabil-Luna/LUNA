# -*- coding: utf-8 -*-
"""طبقة ذاكرة أعلى مستوى (mem0 — Apache-2.0) كخيار اختياري فوق الذاكرة المتجهية.

القواعد:
- اختيار صريح: LOKY_MEMORY_BACKEND=mem0. بدون المتغير يبقى المحرك الافتراضي كما هو.
- لا شبكة افتراضيًا: mem0 يُبنى من ملف إعداد محلي (LOKY_MEM0_CONFIG_PATH) أو من
  إعداد محلي صارم عبر LOKY_MEM0_LLM_BASE_URL (Ollama محلي). أي مزود بعيد يقع فقط
  إذا كتب المستخدم إعداده بنفسه — ولا تنزيل أوزان تلقائي إطلاقًا.
- بيانات المستخدم تبقى في مخزن محلي واحد لا يغادر الجهاز.
"""
from __future__ import annotations

import json
import os


class Mem0MemoryError(RuntimeError):
    """خطأ في طبقة الذاكرة الاختيارية mem0."""


def is_available() -> tuple[bool, str]:
    """هل حزمة mem0ai مثبتة؟ (بدون أي تحميل نماذج أو اتصال شبكة)"""
    try:
        import mem0  # noqa: F401
    except ImportError:
        return False, 'mem0ai غير مثبت (requirements-optional.txt).'
    return True, ''


def _default_store_dir() -> str:
    base = os.getenv('LOKY_MEM0_STORE_DIR', '').strip()
    if base:
        return base
    return os.path.join(os.path.expanduser('~'), '.veio', 'mem0_store')


def _local_config() -> dict:
    """إعداد محلي صارم: LLM ومضمّن محليان عبر Ollama، ومخزن متجهي محلي.

    يرفض البدء بدون مزود محلي صريح حتى لا يحدث أي نداء شبكة عن غير قصد.
    """
    cfg_path = os.getenv('LOKY_MEM0_CONFIG_PATH', '').strip()
    if cfg_path:
        with open(cfg_path, 'r', encoding='utf-8') as fh:
            cfg = json.load(fh)
        if not isinstance(cfg, dict):
            raise Mem0MemoryError('ملف إعداد mem0 يجب أن يكون JSON object.')
        return cfg
    base_url = os.getenv('LOKY_MEM0_LLM_BASE_URL', '').strip()
    if not base_url:
        raise Mem0MemoryError(
            'mem0 اختياري: يلزم LOKY_MEM0_CONFIG_PATH إلى إعداد محلي، أو '
            'LOKY_MEM0_LLM_BASE_URL لمزود LLM محلي (مثل Ollama). لا شبكة افتراضيًا.'
        )
    llm_model = os.getenv('LOKY_MEM0_LLM_MODEL', 'llama3.1').strip()
    embed_model = os.getenv('LOKY_MEM0_EMBED_MODEL', 'nomic-embed-text').strip()
    return {
        'llm': {'provider': 'ollama', 'config': {'model': llm_model, 'ollama_base_url': base_url}},
        'embedder': {'provider': 'ollama', 'config': {'model': embed_model, 'ollama_base_url': base_url}},
        'vector_store': {
            'provider': 'faiss',
            'config': {'path': os.path.join(_default_store_dir(), 'faiss_index')},
        },
        'history_store': {'path': os.path.join(_default_store_dir(), 'history.db')},
    }


class Mem0Memory:
    """واجهة بنفس شكل VectorMemoryIndex (add/search/close) فوق mem0."""

    def __init__(self, user_id: str = 'default'):
        ok, reason = is_available()
        if not ok:
            raise Mem0MemoryError(reason)
        self._user_id = str(user_id or 'default')
        self._client = None

    def _mem0(self):
        if self._client is None:
            try:
                from mem0 import Memory
            except ImportError as exc:
                raise Mem0MemoryError('mem0ai غير مثبت (requirements-optional.txt).') from exc
            cfg = _local_config()
            try:
                self._client = Memory.from_config(cfg)
            except Exception as exc:
                raise Mem0MemoryError(f'تعذر تهيئة mem0 بالإعداد المحلي: {type(exc).__name__}') from exc
        return self._client

    def add(self, texts: list[str], metas: list[dict] | None = None) -> int:
        texts = [str(t or '').strip() for t in (texts or [])]
        texts = [t for t in texts if t]
        if not texts:
            return 0
        client = self._mem0()
        added = 0
        for i, text in enumerate(texts):
            meta = metas[i] if metas and i < len(metas) and isinstance(metas[i], dict) else {}
            uid = str(meta.get('user_id') or self._user_id)
            try:
                client.add(text, user_id=uid, metadata=meta or None)
                added += 1
            except TypeError:
                client.add(text, user_id=uid)
                added += 1
        return added

    def search(self, query: str, k: int = 5, user_id: str = '') -> list[dict]:
        query = str(query or '').strip()
        if not query:
            return []
        client = self._mem0()
        uid = str(user_id or self._user_id)
        try:
            raw = client.search(query, user_id=uid, limit=max(1, int(k)))
        except TypeError:
            raw = client.search(query, user_id=uid)
        out = []
        for item in raw if isinstance(raw, list) else raw.get('results', []):
            if isinstance(item, dict):
                out.append({
                    'text': str(item.get('memory') or item.get('text') or ''),
                    'meta': {'user_id': uid, 'score': item.get('score')},
                    'distance': None,
                })
            else:
                out.append({'text': str(item), 'meta': {'user_id': uid}, 'distance': None})
        return out[:max(1, int(k))]

    def close(self) -> None:
        self._client = None
