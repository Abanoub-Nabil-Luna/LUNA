# -*- coding: utf-8 -*-
"""ذاكرة زمنية (graphiti — Apache-2.0) كخيار اختياري عبر مصنع الذاكرة الموحد.

القواعد:
- اختيار صريح: LOKY_MEMORY_BACKEND=graphiti. بدون المتغير يبقى المحرك الافتراضي كما هو.
- لا شبكة افتراضيًا: يلزم Neo4j صريح عبر LOKY_GRAPHITI_URI / LOKY_GRAPHITI_USER /
  LOKY_GRAPHITI_PASSWORD (يفضّل محلي مثل bolt://127.0.0.1:7687). لا تثبيت تلقائي
  ولا تنزيل نماذج — graphiti-core من requirements-optional.txt فقط.
- بيانات المستخدم تبقى في مخزن Neo4j الذي يحدده المستخدم بنفسه.
"""
from __future__ import annotations

import asyncio
import os
import threading
from datetime import datetime, timezone


class GraphitiMemoryError(RuntimeError):
    """خطأ في طبقة الذاكرة الزمنية graphiti."""


def is_available() -> tuple[bool, str]:
    """هل حزمة graphiti-core مثبتة؟ (بدون أي اتصال شبكة)"""
    try:
        import graphiti_core  # noqa: F401
    except ImportError:
        return False, 'graphiti-core غير مثبت (requirements-optional.txt).'
    return True, ''


class _BackgroundLoop:
    """حلقة أحداث خلفية واحدة: graphiti غير متزامن وواجهتنا متزامنة."""

    def __init__(self):
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or self._loop.is_closed():
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._loop.run_forever,
                    daemon=True,
                    name='veio-graphiti-loop',
                )
                self._thread.start()
            return self._loop

    def run(self, coro):
        loop = self._ensure()
        return asyncio.run_coroutine_threadsafe(coro, loop).result()

    def stop(self) -> None:
        with self._lock:
            if self._loop is not None and not self._loop.is_closed():
                try:
                    self._loop.call_soon_threadsafe(self._loop.stop)
                except RuntimeError:
                    pass


class GraphitiMemory:
    """واجهة بنفس شكل VectorMemoryIndex/Mem0Memory (add/search/close) فوق graphiti."""

    def __init__(self, group_id: str = 'default'):
        ok, reason = is_available()
        if not ok:
            raise GraphitiMemoryError(reason)
        self._group_id = str(group_id or 'default')
        self._client = None
        self._loop_runner = _BackgroundLoop()

    # --- تهيئة كسولة صارمة ---

    def _config(self) -> tuple[str, str, str]:
        uri = os.getenv('LOKY_GRAPHITI_URI', '').strip()
        user = os.getenv('LOKY_GRAPHITI_USER', '').strip()
        password = os.getenv('LOKY_GRAPHITI_PASSWORD', '')
        if not uri or not user or not password:
            raise GraphitiMemoryError(
                'graphiti اختياري: يلزم LOKY_GRAPHITI_URI وLOKY_GRAPHITI_USER '
                'وLOKY_GRAPHITI_PASSWORD (مثل Neo4j محلي: bolt://127.0.0.1:7687). '
                'لا شبكة افتراضيًا ولا تثبيت تلقائي.'
            )
        return uri, user, password

    def _build_client(self):
        try:
            from graphiti_core import Graphiti
        except ImportError as exc:
            raise GraphitiMemoryError('graphiti-core غير مثبت (requirements-optional.txt).') from exc
        uri, user, password = self._config()
        try:
            client = Graphiti(uri, user, password)
        except Exception as exc:
            raise GraphitiMemoryError(f'تعذر تهيئة Graphiti: {type(exc).__name__}') from exc
        self._loop_runner.run(self._prepare(client))
        return client

    async def _prepare(self, client) -> None:
        """إنشاء الفهارس والقيود مرة واحدة (عملية idempotent في graphiti)."""
        try:
            await client.build_indices_and_constraints()
        except AttributeError:
            pass

    def _graphiti(self):
        if self._client is None:
            self._client = self._build_client()
        return self._client

    # --- الواجهة الموحدة ---

    def add(self, texts: list[str], metas: list[dict] | None = None) -> int:
        """إضافة حلقات (episodes) نصية — يرجع عدد العناصر المضافة."""
        texts = [str(t or '').strip() for t in (texts or [])]
        texts = [t for t in texts if t]
        if not texts:
            return 0
        client = self._graphiti()
        metas = list(metas or [])
        added = 0
        for i, text in enumerate(texts):
            meta = metas[i] if i < len(metas) and isinstance(metas[i], dict) else {}
            name = str(meta.get('name') or f'veio-episode-{i}')
            self._loop_runner.run(self._add_episode(client, name, text))
            added += 1
        return added

    async def _add_episode(self, client, name: str, text: str) -> None:
        reference_time = datetime.now(timezone.utc)
        attempts = [
            {
                'name': name,
                'episode_body': text,
                'source_description': 'veio memory layer',
                'reference_time': reference_time,
                'group_id': self._group_id,
            },
        ]
        try:
            from graphiti_core.nodes import EpisodeType
            attempts[0]['source'] = EpisodeType.text
        except Exception:
            pass
        # تواقيع أقدم: بدون group_id/source
        attempts.append({'name': name, 'episode_body': text, 'reference_time': reference_time})
        last_exc: TypeError | None = None
        for kwargs in attempts:
            try:
                await client.add_episode(**kwargs)
                return
            except TypeError as exc:
                last_exc = exc
        raise GraphitiMemoryError(f'تعذر إضافة حلقة ذاكرة: {type(last_exc).__name__}') from last_exc

    def search(self, query: str, k: int = 5, user_id: str = '') -> list[dict]:
        query = str(query or '').strip()
        if not query:
            return []
        client = self._graphiti()
        raw = self._loop_runner.run(self._search(client, query, max(1, int(k))))
        out = []
        for item in raw:
            if isinstance(item, dict):
                out.append({
                    'text': str(item.get('fact') or item.get('memory') or item.get('text') or ''),
                    'meta': {'group_id': self._group_id, 'valid_at': item.get('valid_at')},
                    'distance': None,
                })
            else:
                out.append({
                    'text': str(getattr(item, 'fact', '') or item),
                    'meta': {'group_id': self._group_id},
                    'distance': None,
                })
        return out[:max(1, int(k))]

    async def _search(self, client, query: str, k: int):
        attempts = [
            {'query': query, 'num_results': k, 'group_id': self._group_id},
            {'query': query, 'num_results': k},
            {'query': query, 'k': k},
        ]
        last_exc: TypeError | None = None
        for kwargs in attempts:
            try:
                return list(await client.search(**kwargs) or [])
            except TypeError as exc:
                last_exc = exc
        raise GraphitiMemoryError(f'تعذر البحث في الذاكرة الزمنية: {type(last_exc).__name__}') from last_exc

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            close_call = getattr(client, 'close', None)
            if callable(close_call):
                try:
                    result = close_call()
                except TypeError:
                    result = None
                if asyncio.iscoroutine(result):
                    try:
                        self._loop_runner.run(result)
                    except Exception:
                        pass
        self._loop_runner.stop()
